"""Run one allow-listed Expo Go fixture flow with private fixture inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from typing import Optional
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.device_lock import DeviceBusy, claim_devices, device_fds, validate as validate_device
from scripts.send_foreground_fixture_message import SendError, validate_fixture

FLOWS = {
    "activity-prepare": (ROOT / "maestro/ios-activity-prepare.yaml", "A", None),
    "activity-save-detail": (ROOT / "maestro/ios-activity-save-detail.yaml", None, None),
    "activity-open-profile": (ROOT / "maestro/ios-activity-open-profile.yaml", None, None),
    "activity-open-training": (ROOT / "maestro/ios-activity-open-training.yaml", None, None),
    "activity-delete": (ROOT / "maestro/ios-activity-delete.yaml", None, None),
    "message-b-ready": (ROOT / "maestro/message/b-ready.yaml", "B", "A"),
    "message-b-receive": (ROOT / "maestro/message/b-receive.yaml", None, "A"),
}


class FlowError(RuntimeError):
    pass


def read_fixture(path: Path) -> dict:
    original = path.expanduser()
    if original.is_symlink():
        raise FlowError("fixture_symlink_rejected")
    with original.resolve().open(encoding="utf-8") as stream:
        if os.fstat(stream.fileno()).st_mode & 0o077:
            raise FlowError("fixture_permissions_must_be_0600")
        value = json.load(stream)
    if not isinstance(value, dict):
        raise FlowError("fixture_json_invalid")
    try:
        validate_fixture(value)
    except SendError as error:
        raise FlowError(str(error)) from None
    return value


def flow_environment(fixture: dict, stage: str, base: dict[str, str]) -> dict[str, str]:
    if stage not in FLOWS:
        raise FlowError("flow_not_allowlisted")
    _, login_role, peer_role = FLOWS[stage]
    env = dict(base)
    env.update({
        "MAESTRO_APP_ID": "host.exp.Exponent",
        "MAESTRO_IOS_APP_ID": "host.exp.Exponent",
        "MAESTRO_RUN_ID": fixture["run_id"],
        "MAESTRO_FIXTURE_PHONE": fixture["accounts"][login_role]["phone"] if login_role else "",
        "MAESTRO_FIXTURE_CODE": fixture["code"] if login_role else "",
        "MAESTRO_FIXTURE_PEER": fixture["accounts"][peer_role]["nickname"] if peer_role else "",
        "MAESTRO_FIXTURE_MESSAGE": f"ios-foreground-{fixture['run_id']}",
    })
    return env


def metro_identity(app_repo: Path, port: int, api_origin: str, env: dict[str, str]) -> dict:
    app_root = (app_repo / "app").resolve()
    endpoint = f"http://127.0.0.1:{port}/"
    request = Request(endpoint, headers={
        "expo-platform": "ios", "accept": "application/expo+json",
    })
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            manifest_bytes = response.read(1024 * 1024)
        manifest = json.loads(manifest_bytes)
    except Exception:
        raise FlowError("metro_manifest_unavailable_or_invalid") from None
    extra = manifest.get("extra", {})
    sdk = extra.get("expoClient", {}).get("sdkVersion") if isinstance(extra, dict) else None
    project_root = extra.get("expoGo", {}).get("developer", {}).get("projectRoot") if isinstance(extra, dict) else None
    asset_url = manifest.get("launchAsset", {}).get("url")
    parsed = urlsplit(asset_url) if isinstance(asset_url, str) else None
    if (project_root != str(app_root) or not isinstance(sdk, str) or not sdk.startswith("54.")
            or extra.get("expoClient", {}).get("extra", {}).get("network", {}).get("public", {}).get("apiBaseUrl") != api_origin
            or parsed is None or parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
            or parsed.port != port or parsed.query == ""):
        raise FlowError("metro_project_sdk_or_api_mismatch")
    if parsed.query and "platform=ios" not in parsed.query.split("&"):
        raise FlowError("metro_platform_mismatch")
    if parsed.query and "dev=false" not in parsed.query.split("&"):
        raise FlowError("metro_dev_bundle_required")
    digest = hashlib.sha256()
    total = 0
    try:
        with opener.open(Request(asset_url), timeout=30) as response:
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 100 * 1024 * 1024:
                    raise FlowError("metro_bundle_too_large")
                digest.update(chunk)
    except FlowError:
        raise
    except Exception:
        raise FlowError("metro_bundle_unavailable") from None
    return {"sdk_version": sdk, "project_root": project_root,
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "bundle_sha256": digest.hexdigest(), "bundle_bytes": total}


def junit_summary(path: Path, exit_code: int) -> dict:
    if not path.is_file():
        return {"status": "failed", "reason": "junit_missing", "exit_code": exit_code}
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return {"status": "failed", "reason": "junit_invalid", "exit_code": exit_code}
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    cases = list(root.iter("testcase"))
    try:
        counts = {
            name: sum(int(suite.attrib.get(name, "0")) for suite in suites)
            for name in ("tests", "failures", "errors", "skipped")
        }
    except (TypeError, ValueError):
        return {"status": "failed", "reason": "junit_malformed_counts", "exit_code": exit_code}
    if any(value < 0 for value in counts.values()):
        return {"status": "failed", "reason": "junit_malformed_counts", "exit_code": exit_code}
    tests = counts["tests"]
    failures = counts["failures"]
    errors = counts["errors"]
    skipped = counts["skipped"]
    passed = exit_code == 0 and tests == 1 and len(cases) == 1 and failures == 0 and errors == 0 and skipped == 0
    return {"status": "passed" if passed else "failed", "tests": tests,
            "failures": failures, "errors": errors, "skipped": skipped, "exit_code": exit_code}


def artifact_reference(path: Path) -> str:
    """Keep receipts readable for in-repo and explicitly external artifacts."""
    resolved = path.expanduser().resolve()
    try:
        return str(resolved.relative_to(ROOT))
    except ValueError:
        return str(resolved)


def write_private(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(temporary, path, follow_symlinks=False)
    except FileExistsError:
        temporary.unlink(missing_ok=True)
        raise FlowError("receipt_already_exists") from None
    temporary.unlink()


def run(app_repo: Path, fixture_path: Path, device: str, stage: str, artifacts_root: Path,
        *, fixture: Optional[dict] = None) -> tuple[int, Path]:
    if stage not in FLOWS:
        raise FlowError("flow_not_allowlisted")
    device = validate_device("ios", device)
    if fixture is None:
        fixture = read_fixture(fixture_path)
    else:
        try:
            validate_fixture(fixture)
        except SendError as error:
            raise FlowError(str(error)) from None
    env = dict(os.environ)
    network_path = env.get("TENNIS_APP_NETWORK_CONFIG", "")
    if not Path(network_path).is_absolute() or not Path(network_path).is_file():
        raise FlowError("network_config_missing")
    from adapters.tennis_backend.local_network import matching_network
    try:
        _, origin = matching_network(app_repo, network_path, "ios")
    except Exception:
        raise FlowError("network_config_mismatch") from None
    if origin != fixture.get("api_origin"):
        raise FlowError("fixture_api_origin_mismatch")
    raw_metro_port = env.get("IOS_METRO_PORT", "8003")
    if not isinstance(raw_metro_port, str) or not raw_metro_port.isdecimal() or not 1 <= int(raw_metro_port) <= 65535:
        raise FlowError("metro_port_invalid")
    metro_port = int(raw_metro_port)
    app_repo = app_repo.expanduser().resolve()
    target = subprocess.run(["node", str(ROOT / "scripts/ios-target.cjs"), str(app_repo), "expo-go", str(metro_port)],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=20)
    if target.returncode:
        detail = (target.stderr.strip().splitlines() or ["no details"])[-1][:240]
        raise FlowError(f"metro_preflight_failed_exit_{target.returncode}:{detail}")
    if target.stdout.strip() != "host.exp.Exponent":
        raise FlowError("metro_app_id_mismatch")
    flow, _, _ = FLOWS[stage]
    artifacts_root = artifacts_root.expanduser().resolve()
    artifacts_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(artifacts_root, 0o700)
    run_dir = Path(tempfile.mkdtemp(prefix=f"{fixture['run_id']}-{stage}.", dir=artifacts_root))
    os.chmod(run_dir, 0o700)
    junit = run_dir / "junit.xml"
    result_path = run_dir / "maestro.log"
    maestro = env.get("MAESTRO_BIN")
    if not maestro or not Path(maestro).is_file():
        raise FlowError("maestro_bin_missing")
    version = subprocess.run([maestro, "--version"], env=env, capture_output=True, text=True, timeout=20)
    if version.returncode or version.stdout.strip() != "2.14.0":
        raise FlowError("maestro_2_14_0_required")
    flow_env = flow_environment(fixture, stage, env)
    try:
        with claim_devices("ios", [device], request_id=f"{fixture['run_id']}:{stage}"):
            from scripts.agent_cli_step import require_single_booted_simulator
            require_single_booted_simulator(device, flow_env)
            identity = metro_identity(app_repo, metro_port, origin, flow_env)
            command = [maestro, "test", "--device", device,
                       "--debug-output", str(run_dir / "debug"), "--flatten-debug-output",
                       "--test-output-dir", str(run_dir / "screenshots"),
                       "--format", "junit", "--output", str(junit), str(flow)]
            started = time.monotonic()
            try:
                result = subprocess.run(command, cwd=ROOT, env=flow_env, capture_output=True,
                                        timeout=420, pass_fds=device_fds())
                output = result.stdout + result.stderr
                exit_code = result.returncode
            except subprocess.TimeoutExpired as error:
                output = (error.stdout or b"") + (error.stderr or b"")
                exit_code = 124
            result_path.write_bytes(output[-131072:])
            os.chmod(result_path, 0o600)
            summary = junit_summary(junit, exit_code)
            receipt = {
                "run_id": fixture["run_id"], "schema": fixture["schema"], "stage": stage,
                "status": summary["status"], "duration_ms": round((time.monotonic() - started) * 1000),
                "device_alias": env.get("IOS_DEVICE_ALIAS", "dedicated-ios-simulator"),
                "device_id": device, "app_id": "host.exp.Exponent", "metro": identity,
                "api_origin": origin, "product_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=app_repo, text=True, timeout=5).strip(),
                "autotest_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=5).strip(),
                "junit": artifact_reference(junit), "maestro_log": artifact_reference(result_path),
                "junit_summary": summary,
            }
            write_private(run_dir / "receipt.json", receipt)
    except DeviceBusy:
        raise FlowError("device_busy") from None
    return (0 if summary["status"] == "passed" else 1), run_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--device", required=True)
    parser.add_argument("--stage", required=True, choices=tuple(FLOWS))
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts/ios-run/expo-go-fixture")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        fixture = read_fixture(args.fixture)
        code, path = run(args.app_repo, args.fixture, args.device, args.stage, args.artifacts, fixture=fixture)
    except (FlowError, SendError, OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"Expo Go fixture flow stopped ({type(error).__name__}: {error}).", file=sys.stderr)
        return 1
    print(json.dumps({"stage": args.stage, "run_id": fixture["run_id"],
                      "artifact": str(path), "status": "passed" if code == 0 else "failed"}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
