"""Controlled Expo Go startup and immutable guest handoff evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
import time
from uuid import uuid4

from adapters.tennis_backend.local_network import matching_network
from scripts.activity_delete import FlowError
from scripts.activity_guest import check_guest
from scripts.artifact_hash import sha256_path
from scripts.device_lock import claim_devices, device_fds, lock_root
from scripts.run_ios_expo_go_fixture_flow import ROOT, metro_identity, run_maestro, simulator_identity, write_private

SCHEMA = "expo_go_guest_handoff_v1"
REQUIRED_SOURCES = (
    "scripts/expo_go_readiness.py", "scripts/activity_guest.py",
    "maestro/ios-expo-go-readiness-bootstrap.yaml", "maestro/ios-expo-go-readiness-profile.yaml",
    "maestro/ios-expo-go-readiness-home.yaml",
    "scripts/ios-target.cjs",
)


def _simctl(env, *args):
    result = subprocess.run(["xcrun", "simctl", *args], env=env, capture_output=True,
                            text=True, timeout=60, pass_fds=device_fds())
    if result.returncode:
        raise FlowError("simctl_failed:" + (result.stderr.strip() or str(result.returncode))[-240:])
    return result.stdout.strip()


def listener_snapshot(port: int, app_root: Path, env=None) -> dict:
    """Return the owning process and every listener endpoint for a Metro port."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise FlowError("metro_port_invalid")
    env = dict(os.environ if env is None else env)
    result = subprocess.run(["lsof", "-nP", "-a", "-iTCP:" + str(port), "-sTCP:LISTEN", "-Fpctn"],
                            env=env, capture_output=True, text=True, timeout=15)
    if result.returncode not in (0, 1):
        raise FlowError("listener_probe_failed")
    records = []
    current = {}
    for line in result.stdout.splitlines():
        if not line:
            continue
        key, value = line[0], line[1:]
        if key == "p" and current:
            records.append(current)
            current = {}
        if key == "p":
            current["pid"] = value
        elif key == "c":
            current["command"] = value
        elif key == "t":
            current["type"] = value
        elif key == "n":
            current.setdefault("endpoints", []).append(value)
    if current:
        records.append(current)
    if not records:
        raise FlowError("metro_listener_missing")
    pids = sorted({item.get("pid") for item in records})
    if len(pids) != 1:
        raise FlowError("metro_listener_multiple_pids")
    pid = pids[0]
    cwd_result = subprocess.run(["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"],
                                env=env, capture_output=True, text=True, timeout=10)
    cwd = next((line[1:] for line in cwd_result.stdout.splitlines() if line.startswith("n")), "")
    command_result = subprocess.run(["ps", "-p", pid, "-o", "command="], env=env,
                                    capture_output=True, text=True, timeout=10)
    command = command_result.stdout.strip()
    expected = str(app_root.resolve())
    if cwd != expected:
        raise FlowError("metro_listener_project_root_mismatch")
    if not command or ("expo" not in command.lower() and "metro" not in command.lower()):
        raise FlowError("metro_listener_process_mismatch")
    endpoints = sorted({endpoint for item in records for endpoint in item.get("endpoints", [])})
    return {
        "pid": int(pid), "port": port, "cwd": cwd, "command": command,
        "endpoints": endpoints, "listener_count": len(endpoints),
        "observed_at": time.time(),
    }


def _same_listener(before: dict, after: dict) -> None:
    for key in ("pid", "port", "cwd", "endpoints"):
        if before.get(key) != after.get(key):
            raise FlowError("metro_listener_changed")


def _same_metro(before: dict, after: dict) -> None:
    for key in ("sdk_version", "project_root", "bundle_sha256", "bundle_bytes"):
        if before.get(key) != after.get(key):
            raise FlowError("guest_handoff_metro_changed")


def _receipt_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_hashes() -> dict:
    return {path: sha256_path(ROOT / path) for path in REQUIRED_SOURCES}


def _validate_receipt(receipt: dict, path: Path) -> None:
    if receipt.get("schema") != SCHEMA or receipt.get("status") != "passed":
        raise FlowError("guest_handoff_not_passed")
    required = (
        "schema", "status", "receipt_id", "device_id", "installed",
        "metro", "api_origin", "listener", "source_hashes", "expires_at",
    )
    if any(key not in receipt or receipt[key] in (None, "", {}) for key in required):
        raise FlowError("guest_handoff_identity_missing")
    if receipt.get("expires_at", 0) < time.time():
        raise FlowError("guest_handoff_expired")
    if receipt.get("source_hashes") != _source_hashes():
        raise FlowError("guest_handoff_source_changed")
    if path.is_symlink() or (path.stat().st_mode & 0o077):
        raise FlowError("guest_handoff_permissions")


def _handoff_registry() -> Path:
    configured = os.environ.get("AUTOTEST_GUEST_HANDOFF_REGISTRY")
    root = Path(configured).expanduser().absolute() if configured else lock_root() / "guest-handoff-v1"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if root.is_symlink() or not root.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise FlowError("guest_handoff_registry_permissions")
    return root


def _handoff_marker(receipt_id: str) -> Path:
    return _handoff_registry() / (hashlib.sha256(receipt_id.encode()).hexdigest() + ".json")


def _read_marker(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        raise FlowError("guest_handoff_state_unknown") from None
    if not isinstance(value, dict) or value.get("state") not in {"registered", "dispatched", "confirmed"}:
        raise FlowError("guest_handoff_state_unknown")
    return value


def register_guest_handoff(receipt_path: Path, handoff: dict, *, run_id: str, stage: str,
                           request_id: str, attempt_id: str) -> dict:
    """Reserve one receipt globally before the first formal preparation action."""
    """Atomically reserve the immutable receipt directory for one formal consumer."""
    receipt_path = receipt_path.expanduser().resolve()
    receipt_id = handoff.get("receipt_id")
    if (not isinstance(receipt_id, str) or not receipt_id or not isinstance(run_id, str)
            or not isinstance(request_id, str) or not isinstance(attempt_id, str)):
        raise FlowError("guest_handoff_identity_missing")
    marker = _handoff_marker(receipt_id)
    sibling_marker = receipt_path.parent / "guest-readiness-consumed.json"
    payload = {
        **handoff, "state": "registered", "run_id": run_id, "stage": stage,
        "request_id": request_id, "attempt_id": attempt_id,
        "receipt_path": str(receipt_path), "registered_at": time.time(),
    }
    encoded = (json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n").encode()
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        _read_marker(marker)
        raise FlowError("guest_handoff_already_consumed") from None
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        sibling_fd = os.open(sibling_marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(sibling_fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        raise FlowError("guest_handoff_state_unknown") from None
    except Exception:
        raise FlowError("guest_handoff_state_unknown") from None
    return payload


def update_guest_handoff_state(receipt_path: Path, receipt_id: str, *, state: str,
                               extra: dict | None = None) -> dict:
    if state not in {"dispatched", "confirmed"}:
        raise FlowError("guest_handoff_state_invalid")
    marker = _handoff_marker(receipt_id)
    current = _read_marker(marker)
    if state == "dispatched" and current["state"] != "registered":
        raise FlowError("guest_handoff_state_unknown")
    if state == "confirmed" and current["state"] != "dispatched":
        raise FlowError("guest_handoff_state_unknown")
    payload = {**current, **(extra or {}), "state": state, state + "_at": time.time()}
    encoded = (json.dumps(payload, ensure_ascii=True, sort_keys=True) + chr(10)).encode()
    temporary = marker.with_name(marker.name + ".tmp-" + str(os.getpid()))
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, marker)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise FlowError("guest_handoff_state_unknown") from None
    sibling = receipt_path.expanduser().resolve().parent / "guest-readiness-consumed.json"
    if not sibling.is_file() or sibling.is_symlink():
        raise FlowError("guest_handoff_state_unknown")
    sibling.write_bytes(encoded)
    os.chmod(sibling, 0o600)
    return payload


def consume_guest_handoff(receipt_path: Path, handoff: dict, *, run_id: str, stage: str,
                          request_id: str, attempt_id: str = "compatibility-attempt") -> dict:
    """Compatibility wrapper for callers that only need the registration boundary."""
    return register_guest_handoff(receipt_path, handoff, run_id=run_id, stage=stage,
                                  request_id=request_id, attempt_id=attempt_id)


def verify_guest_handoff(receipt_path: Path, app_repo: Path, device: str, env: dict,
                         output_dir: Path | None = None, *, reobserve=True) -> dict:
    receipt_path = receipt_path.expanduser()
    if receipt_path.is_symlink() or not receipt_path.is_file():
        raise FlowError("guest_handoff_missing")
    receipt_path = receipt_path.resolve()
    try:
        receipt = json.loads(receipt_path.read_text())
    except (OSError, ValueError):
        raise FlowError("guest_handoff_invalid_json") from None
    _validate_receipt(receipt, receipt_path)
    evidence_dir = receipt_path.parent / "evidence"
    for name, digest in receipt.get("evidence", {}).items():
        evidence_file = evidence_dir / name
        if (not evidence_file.is_file() or evidence_file.is_symlink()
                or _receipt_hash(evidence_file) != digest):
            raise FlowError("guest_handoff_evidence_changed")
    if receipt["device_id"].upper() != device.upper():
        raise FlowError("guest_handoff_device_mismatch")
    origin = receipt["api_origin"]
    installed = simulator_identity(device, env)
    if installed != receipt["installed"]:
        raise FlowError("guest_handoff_simulator_changed")
    metro = metro_identity(app_repo, int(env["IOS_METRO_PORT"]), origin, env)
    _same_metro(receipt["metro"], metro)
    listener = listener_snapshot(int(env["IOS_METRO_PORT"]), app_repo / "app", env)
    _same_listener(receipt["listener"], listener)
    evidence = {}
    if reobserve:
        if output_dir is None:
            raise FlowError("guest_handoff_reobserve_output_missing")
        output_dir.mkdir(mode=0o700, parents=False)
        check_guest(device, output_dir, env)
        evidence = {path.name: _receipt_hash(path) for path in output_dir.iterdir() if path.is_file()}
    return {"receipt_sha256": _receipt_hash(receipt_path), "receipt_id": receipt["receipt_id"],
            "device_id": device, "installed": installed, "metro": metro,
            "listener": listener, "evidence": evidence, "verified_at": time.time()}


def create_guest_handoff(app_repo: Path, device: str, output: Path, env: dict) -> dict:
    app_repo = app_repo.expanduser().resolve()
    output = output.expanduser().absolute()
    if output.exists():
        raise FlowError("guest_handoff_output_exists")
    _, origin = matching_network(app_repo, env["TENNIS_APP_NETWORK_CONFIG"], "ios")
    port = int(env["IOS_METRO_PORT"])
    output.mkdir(mode=0o700, parents=False)
    evidence = output / "evidence"
    evidence.mkdir(mode=0o700)
    with claim_devices("ios", [device], request_id="expo-go-readiness"):
        installed = simulator_identity(device, env)
        metro = metro_identity(app_repo, port, origin, env)
        listener = listener_snapshot(port, app_repo / "app", env)
        _simctl(env, "launch", device, "host.exp.Exponent", "-EXHomeIsNuxFinishedDefaultsKey", "YES")
        time.sleep(2)
        _simctl(env, "openurl", device, f"exp://127.0.0.1:{port}")
        bootstrap = run_maestro(ROOT / "maestro/ios-expo-go-readiness-bootstrap.yaml",
                                evidence / "bootstrap", env, device,
                                "expo-go-readiness-bootstrap")
        if bootstrap["status"] != "passed":
            raise FlowError("expo_go_bootstrap_failed")
        profile = run_maestro(ROOT / "maestro/ios-expo-go-readiness-profile.yaml",
                              evidence / "profile-navigation", env, device,
                              "expo-go-readiness-profile")
        if profile["status"] != "passed":
            raise FlowError("expo_go_profile_navigation_failed")
        check_guest(device, evidence, env)
        after = listener_snapshot(port, app_repo / "app", env)
        _same_listener(listener, after)
        after_metro = metro_identity(app_repo, port, origin, env)
        _same_metro(metro, after_metro)
        if simulator_identity(device, env) != installed:
            raise FlowError("guest_handoff_simulator_changed")
        receipt = {
            "schema": SCHEMA, "status": "passed", "receipt_id": str(uuid4()),
            "created_at": time.time(), "expires_at": time.time() + 900,
            "device_id": device, "installed": installed, "app_id": "host.exp.Exponent",
            "api_origin": origin, "metro": metro, "listener": listener,
            "evidence": {path.name: _receipt_hash(path) for path in evidence.iterdir() if path.is_file()},
            "source_hashes": _source_hashes(), "autotest_commit": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=5).strip(),
        }
        write_private(output / "guest-readiness.json", receipt)
        return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path)
    parser.add_argument("--device", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    env = dict(os.environ)
    try:
        receipt = create_guest_handoff(args.app_repo, args.device, args.output, env)
        print(json.dumps({"status": receipt["status"], "receipt_id": receipt["receipt_id"],
                          "output": str(args.output.resolve())}))
        return 0
    except (FlowError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Expo Go readiness stopped ({type(error).__name__}: {error})", file=os.sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
