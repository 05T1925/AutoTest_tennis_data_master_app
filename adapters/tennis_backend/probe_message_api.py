"""Exercise a platform-specific AutoTest fixture over host loopback HTTP."""

import argparse
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import UUID

from local_network import PLATFORMS, NetworkError, matching_network
from mobile_message_fixture import FixtureError, check_cleanup, local_database


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).with_name("mobile_message_fixture.py")
HEALTH = {"status": "ok", "environment": "development", "database": "ok"}


def resolve_network(app_repo, platform):
    try:
        return matching_network(
            app_repo, os.environ.get("TENNIS_APP_NETWORK_CONFIG", ""), platform
        )
    except NetworkError as error:
        raise FixtureError(str(error)) from None


def require(condition, message):
    if not condition:
        raise FixtureError(message)


def request(port, method, path, expected, *, payload=None, token=None):
    # Direct connection: no HTTP proxy, redirects, write retries or credential logging.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        connection.request(method, path, json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        require(response.status == expected, f"{method} expected HTTP {expected}; received {response.status}.")
        return json.loads(response.read(65536))
    finally:
        connection.close()


def await_fixture(process, log, artifacts, port):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and process.poll() is None:
        # The child emits Seeded only after it has bound the port and closed fixture.json.
        seeded = re.search(r"^Seeded run_id=([0-9a-f]{12});", log.read_text(), re.MULTILINE)
        if seeded:
            files = list(artifacts.glob(f"tennis-mobile-{seeded[1]}-*/fixture.json"))
            require(len(files) == 1 and files[0].stat().st_mode & 0o777 == 0o600,
                    "Expected one private credential file created by this fixture process.")
            try:
                require(request(port, "GET", "/health", 200) == HEALTH,
                        "Expected healthy development API with a connected database.")
            except (OSError, http.client.RemoteDisconnected):
                pass  # The listening socket is already bound; Uvicorn may still be starting.
            else:
                return files[0], seeded[1]
        time.sleep(0.2)
    raise FixtureError("Fixture did not become ready; inspect fixture.log.")


def exercise(command, env, port, fixture_file, run_id, report):
    fixture = json.loads(fixture_file.read_text())
    verify = [*command, "verify", str(fixture_file)]
    empty = subprocess.run(verify, env=env, capture_output=True, text=True, timeout=20)
    require(empty.returncode == 1 and not empty.stdout
            and "Expected one persisted run message; found 0." in empty.stderr,
            "The read-only verifier did not identify an empty fixture.")
    report["empty_verify"] = "rejected_zero_messages"

    conversation = str(UUID(fixture["conversation_id"]))
    endpoint = f"/api/v1/messages/conversations/{conversation}/messages"
    request(port, "GET", endpoint, 401)
    report["anonymous_read_http"] = 401
    tokens = {}
    for role in ("A", "B"):
        login = request(port, "POST", "/api/v1/auth/phone-login", 200, payload={
            "phone": fixture["accounts"][role]["phone"], "code": fixture["code"],
        })
        require(login["user"]["user_id"] == fixture["accounts"][role]["user_id"],
                f"The login did not resolve to fixture account {role}.")
        tokens[role] = login["access_token"]

    text = f"mobile-e2e-{run_id}"
    client_id = f"backend-probe-{run_id}"
    sent = request(port, "POST", endpoint, 201, token=tokens["A"], payload={
        "message_type": "text", "text_content": text, "client_message_id": client_id,
    })["message"]
    message_id = str(UUID(sent["message_id"]))
    report["a_send_http"] = 201
    received = request(port, "GET", endpoint, 200, token=tokens["B"])["items"]
    require(len(received) == 1 and received[0]["message_id"] == message_id
            and received[0]["conversation_id"] == conversation
            and received[0]["sender_user_id"] == fixture["accounts"]["A"]["user_id"]
            and received[0]["text_content"] == text,
            "B's authenticated history does not contain exactly A's run message.")
    report["b_history_http"] = 200

    verified = subprocess.run(verify, env=env, check=True, capture_output=True, text=True, timeout=20)
    receipt = json.loads(verified.stdout)
    require(receipt == {"run_id": run_id, "schema": f"test_mobile_{run_id}", "count": 1,
                        "message_id": message_id, "client_message_id": client_id},
            "The read-only verifier receipt does not match the HTTP message.")
    report["read_only_verify"] = receipt


def probe(app_repo, platform):
    require(os.environ.get("TENNIS_API_ENV") == "development", "Set TENNIS_API_ENV=development explicitly.")
    require((app_repo / "backend/tests/postgres_test_support.py").is_file(), "Provide the product checkout via --app-repo.")
    dsn, database = local_database()
    port, origin = resolve_network(app_repo, platform)
    parent = ROOT / "artifacts/backend"
    parent.mkdir(parents=True, exist_ok=True)
    artifacts = Path(tempfile.mkdtemp(prefix="message-probe-", dir=parent))
    print(f"Private artifacts: {artifacts}", flush=True)
    log = artifacts / "fixture.log"
    env = dict(os.environ, TMPDIR=str(artifacts))
    command = [sys.executable, str(FIXTURE), "--app-repo", str(app_repo)]
    report = {"kind": "backend_api", "platform": platform, "api_origin": origin,
              "api_passed": False, "cleanup_passed": False}
    try:
        report["commits"] = {
            label: subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True, timeout=5).strip()
            for label, repo in (("autotest_head", ROOT), ("product_head", app_repo))
        }
        with log.open("wb") as output:
            process = subprocess.Popen([*command, "serve", "--platform", platform], env=env,
                                       stdout=output, stderr=subprocess.STDOUT)
            try:
                fixture_file, run_id = await_fixture(process, log, artifacts, port)
                report["run_id"] = run_id
                report["health"] = HEALTH
                exercise(command, env, port, fixture_file, run_id, report)
                report["api_passed"] = True
            finally:
                if process.poll() is None:
                    process.terminate()
                    report["stop_signal"] = "SIGTERM"
                try:
                    report["fixture_exit"] = process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    raise FixtureError("Fixture did not exit after SIGTERM; cleanup is unconfirmed.") from None

                stages = log.read_text()
                prepared = re.search(r"^Preparing run_id=([0-9a-f]{12}) schema=(test_mobile_\1)$", stages, re.MULTILINE)
                if prepared:
                    report["run_id"], report["schema"] = prepared.groups()
                    report.update(check_cleanup(dsn, database, report["run_id"], artifacts))
                    report["fixture_log"] = str(
                        ROOT / "artifacts/backend/fixture-lifecycle" / report["run_id"] / "fixture.log"
                    )
                    report["fixture_log_present"] = Path(report["fixture_log"]).is_file()
                    # The fixture maps KeyboardInterrupt to 130 after Uvicorn propagates SIGTERM.
                    report["cleanup_passed"] = (
                        report.get("stop_signal") == "SIGTERM" and report["fixture_exit"] in (0, 130)
                        and report["fixture_log_present"]
                        and f"Teardown verified: run_id={report['run_id']} schema={report['schema']} absent" in stages
                    )
        require(report["api_passed"] and report["cleanup_passed"], "Probe or teardown did not pass; inspect result.json.")
    finally:
        (artifacts / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print("Backend API probe and independent fixture cleanup verification passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path, help="Product checkout with the isolated network config")
    parser.add_argument("--platform", choices=PLATFORMS, default="android")
    args = parser.parse_args()
    os.umask(0o077)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        probe(args.app_repo.expanduser().resolve(), args.platform)
    except KeyboardInterrupt:
        return 130
    except (FixtureError, NetworkError) as error:
        print(f"Backend probe: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Backend probe stopped ({type(error).__name__}); inspect private artifacts.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
