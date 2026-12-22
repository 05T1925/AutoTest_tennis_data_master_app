"""Run Android message flows from AutoTest against an explicit product checkout."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FLOWS = ROOT / "maestro" / "message"
FIXTURE = ROOT / "adapters" / "tennis_backend" / "mobile_message_fixture.py"


class RunError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise RunError(message)


def read_fixture(path):
    # Only consume the private regular file emitted by the existing fixture entry point.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 4096,
                "Expected a private, current-user fixture.json (mode 0600).")
        data = json.load(stream)
    run_id = data["run_id"]
    require(re.fullmatch(r"[0-9a-f]{12}", run_id) and data["schema"] == f"test_mobile_{run_id}",
            "The fixture run and schema do not match.")
    require(re.fullmatch(r"[0-9]{6}", data["code"]), "Invalid fixture login code.")
    for role in ("A", "B"):
        account = data["accounts"][role]
        require(re.fullmatch(r"120255501[0-9]{2}", account["phone"])
                and account["nickname"] == f"Mobile {role} {run_id}",
                "Expected synthetic A/B accounts from this fixture run.")
    require(data["accounts"]["A"]["phone"] != data["accounts"]["B"]["phone"],
            "The fixture accounts must be distinct.")
    return data


def capture(args, *, cwd=ROOT, timeout=30, env=None):
    # Raw output can contain private configuration or device details.
    return subprocess.run(args, cwd=cwd, env=env, check=True, capture_output=True,
                          text=True, timeout=timeout).stdout.strip()


def resolve_app(env, app_repo):
    path = Path(env.get("TENNIS_APP_NETWORK_CONFIG", ""))
    require(path.is_absolute() and path.is_file(),
            "Set TENNIS_APP_NETWORK_CONFIG to the absolute file used by Metro and the build.")
    config = json.loads(capture(["./node_modules/.bin/expo", "config", "--type", "public", "--json"],
                                cwd=app_repo / "app", env=env))
    app_id = config["android"].get("package", "")
    require(re.fullmatch(r"([A-Za-z][A-Za-z0-9_]*\.)+[A-Za-z][A-Za-z0-9_]*", app_id),
            "Expo must resolve android.package from a confirmed build configuration.")
    backend = json.loads((app_repo / "config/network.json").read_text(encoding="utf-8-sig"))
    port = backend["backend"]["port"]
    require(type(port) is int and 1 <= port <= 65535, "The fixture API port is invalid.")
    origin = f"http://10.0.2.2:{port}"
    require(backend["backend"]["host"] == "127.0.0.1" and backend["public"]["apiBaseUrl"] == origin
            and config["extra"]["network"]["public"]["apiBaseUrl"] == origin,
            "Expo and the fixture must agree on the local Android API origin.")
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        require(response.status == 200 and json.loads(response.read(4096)) ==
                {"status": "ok", "environment": "development", "database": "ok"},
                "Start the local development fixture and wait for /health to show database=ok.")
    finally:
        connection.close()
    return app_id


def device_build(serial, app_id):
    adb = ["adb", "-s", serial]
    require(capture([*adb, "get-state"], timeout=10) == "device" and
            capture([*adb, "shell", "getprop", "sys.boot_completed"], timeout=10) == "1",
            "Both dedicated Android emulators must be booted.")
    paths = capture([*adb, "shell", "pm", "path", app_id], timeout=10).splitlines()
    require(paths and all(re.fullmatch(r"package:/[A-Za-z0-9._~/=+-]+\.apk", line) for line in paths),
            "Install the confirmed build on both emulators.")
    hashes = {}
    for line in paths:
        path = line.removeprefix("package:")
        checksum = capture([*adb, "shell", "sha256sum", path], timeout=30).split(maxsplit=1)
        require(checksum and re.fullmatch(r"[0-9a-f]{64}", checksum[0]), "Could not identify the installed APK.")
        hashes[Path(path).name] = checksum[0]
    android = capture([*adb, "shell", "getprop", "ro.build.version.release"], timeout=10)
    package = capture([*adb, "shell", "dumpsys", "package", app_id], timeout=10)
    version_name = re.search(r"^\s*versionName=(\S+)", package, re.MULTILINE)
    version_code = re.search(r"^\s*versionCode=(\d+)", package, re.MULTILINE)
    require(version_name and version_code, "The installed package did not report a build version.")
    return {"android": android, "version_name": version_name[1],
            "version_code": version_code[1], "apk_sha256": dict(sorted(hashes.items()))}


def run_flow(artifacts, stage, serial, env):
    output = artifacts / stage
    output.mkdir(mode=0o700)
    print(f"Running {stage}", flush=True)
    with (output / "maestro.log").open("wb") as log:
        result = subprocess.run([
            "maestro", "test", "--device", serial, "--debug-output", str(output / "debug"),
            "--flatten-debug-output", "--test-output-dir", str(output / "screenshots"),
            "--format", "junit", "--output", str(output / "junit.xml"), str(FLOWS / f"{stage}.yaml"),
        ], env=env, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    require(result.returncode == 0 and (output / "junit.xml").is_file(),
            f"{stage} did not pass with a JUnit report. See its private artifacts.")


def require_empty_fixture(args, env):
    result = subprocess.run(
        [sys.executable, str(FIXTURE), "--app-repo", str(args.app_repo), "verify", str(args.fixture)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    require(result.returncode == 1 and not result.stdout and "Expected one persisted run message; found 0." in result.stderr,
            "The private DSN and empty run schema must pass the read-only fixture preflight.")


def foreground_gate(path, run_id):
    with (path / "result.json").open(encoding="utf-8") as stream:
        result = json.load(stream)
    require(result.get("gate") == "foreground" and result.get("passed") is True
            and re.fullmatch(r"[0-9a-f]{12}", result.get("run_id", ""))
            and result["run_id"] != run_id,
            "The background gate requires a successful, separate foreground fixture run.")


def run(args, background):
    serials = {"A": args.a, "B": args.b}
    require(all(re.fullmatch(r"emulator-[0-9]+", serial) for serial in serials.values()) and args.a != args.b,
            "Provide two distinct dedicated Android emulator serials.")
    fixture = read_fixture(args.fixture)
    run_id = fixture["run_id"]
    env = dict(os.environ, EXPO_NO_TELEMETRY="1", MAESTRO_CLI_NO_ANALYTICS="1")
    app_id = resolve_app(env, args.app_repo)
    require_empty_fixture(args, env)
    if background:
        foreground_gate(args.foreground_evidence, run_id)
    require("2.14.0" in capture(["maestro", "--version"], env=env).splitlines(),
            "Use Maestro 2.14.0 with JDK 17.")
    builds = {role: {"serial_alias": role, **device_build(serial, app_id)}
              for role, serial in serials.items()}
    require(builds["A"]["apk_sha256"] == builds["B"]["apk_sha256"],
            "A and B must have byte-identical installed APKs.")
    build_id = hashlib.sha256(json.dumps(builds["A"]["apk_sha256"], sort_keys=True).encode()).hexdigest()
    if background:
        with (args.foreground_evidence / "run.json").open(encoding="utf-8") as stream:
            prior_run = json.load(stream)
        require(prior_run.get("app_id") == app_id and prior_run.get("build_id") == build_id,
                "The background run must reuse the foreground run's confirmed app build.")

    # Claim the run before touching either device; a failed send never triggers an implicit resend.
    artifacts = ROOT / "artifacts" / "maestro" / f"android-message-{run_id}"
    artifacts.parent.mkdir(parents=True, exist_ok=True)
    require(not artifacts.exists(), "This fixture run was already attempted. Start a fresh fixture.")
    artifacts.mkdir(mode=0o700)
    (artifacts / "run.json").write_text(json.dumps({
        "run_id": run_id, "schema": fixture["schema"], "app_id": app_id,
        "build_id": build_id, "devices": builds,
    }, indent=2) + "\n", encoding="utf-8")
    print(f"Private artifacts: {artifacts}", flush=True)
    stages = [("B", "b-ready", "A")]
    if background:
        stages.append(("B", "b-background", "A"))
    stages.append(("A", "a-send", "B"))
    stages.append(("B", "b-restore" if background else "b-receive", "A"))
    for role, stage, peer in stages:
        needs_login = stage in {"b-ready", "a-send"}
        run_flow(artifacts, stage, serials[role], dict(
            env, MAESTRO_APP_ID=app_id, MAESTRO_FIXTURE_PEER=fixture["accounts"][peer]["nickname"],
            MAESTRO_FIXTURE_PHONE=fixture["accounts"][role]["phone"] if needs_login else "",
            MAESTRO_FIXTURE_CODE=fixture["code"] if needs_login else "",
            MAESTRO_FIXTURE_MESSAGE=f"mobile-e2e-{run_id}",
        ))

    print("Running read-only database verification", flush=True)
    with (artifacts / "verify.log").open("w+", encoding="utf-8") as verify_log:
        result = subprocess.run([sys.executable, str(FIXTURE), "--app-repo", str(args.app_repo),
                                 "verify", str(args.fixture)], cwd=ROOT, env=env, stdout=verify_log,
                                stderr=subprocess.STDOUT, timeout=30)
        require(result.returncode == 0, "Read-only verification failed. See verify.log.")
        verify_log.seek(0)
        receipt = json.load(verify_log)
    prefix = f"app-{fixture['accounts']['A']['user_id']}-{fixture['conversation_id']}-"
    require(receipt["client_message_id"].startswith(prefix),
            "The client message ID does not match the current App convention. Inspect UI evidence separately.")
    gate = "background" if background else "foreground"
    (artifacts / "result.json").write_text(json.dumps({
        "run_id": run_id, "gate": gate, "passed": True,
        "message_id": receipt["message_id"],
    }) + "\n", encoding="utf-8")
    print(f"{gate.title()} UI stages and read-only verification passed. Stop the fixture and confirm teardown.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path, help="Product checkout with app/ and backend/")
    parser.add_argument("fixture", type=Path, help="Private fixture.json path printed by serve")
    parser.add_argument("--a", required=True, help="Sender emulator serial")
    parser.add_argument("--b", required=True, help="Recipient emulator serial")
    parser.add_argument("--background", action="store_true", help="Run the separate B background/resume gate")
    parser.add_argument("--foreground-evidence", type=Path,
                        help="Successful foreground run directory, required with --background")
    try:
        os.umask(0o077)
        args = parser.parse_args()
        args.app_repo = args.app_repo.expanduser().resolve()
        require((args.app_repo / "app/app.config.ts").is_file()
                and (args.app_repo / "backend/tests/postgres_test_support.py").is_file(),
                "--app-repo must point to the tennis product checkout.")
        if args.background:
            require(args.foreground_evidence is not None,
                    "Pass --foreground-evidence from a successful separate run.")
        elif args.foreground_evidence is not None:
            raise RunError("--foreground-evidence requires --background.")
        run(args, args.background)
        return 0
    except KeyboardInterrupt:
        return 130
    except RunError as error:
        print(f"Android message: {error}", file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, http.client.HTTPException) as error:
        # Avoid rendering exception arguments, which may include paths or subprocess output.
        print(f"Android message stopped ({type(error).__name__}); inspect the local fixture, toolchain and artifacts.",
              file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
