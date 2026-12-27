"""Interrupt an Activity delete worker at the post-confirmation barrier.

The worker owns the UI and the DELETE request. This process only waits for the
durable barrier, sends SIGKILL to that worker, performs GET/DB-only recovery,
and tears down the fixture it was explicitly given. It never retries a write.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "adapters/tennis_backend"))

from adapters.tennis_backend.mobile_message_fixture import (
    FixtureError, check_cleanup, local_database,
)
from adapters.tennis_backend.probe_activity_api import (
    ProbeFailure, verify_fixture_state, verify_profile_activity, request,
)
from scripts.activity_recovery_evidence import ActivityRecoveryError, recover_activity
from scripts.artifact_index import canonical, local_root, parse_json, read_local, write_exclusive
from scripts.run_single_experiment import RunRecorder
from scripts.send_foreground_fixture_message import read_fixture, validate_fixture


class SupervisorError(RuntimeError):
    """The interruption or read-only recovery could not be proven."""


def _require(condition, message):
    if not condition:
        raise SupervisorError(message)


def _private_directory(path: Path) -> Path:
    path = path.expanduser().absolute()
    _require(path.absolute() == path and path.is_dir(), "private directory missing")
    _require(path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o077 == 0,
             "private directory required")
    return path


def _read_private(path: Path) -> dict:
    path = path.expanduser().absolute()
    _require(path.absolute() == path and path.is_file() and not path.is_symlink(),
             "private receipt missing")
    info = path.stat()
    _require(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0,
             "private receipt permissions invalid")
    value = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(value, dict), "private receipt must be an object")
    return value


def _write_run(root: Path, name: str, value: dict) -> Path:
    _private_directory(root)
    write_exclusive(root, name, value)
    return root / name


def wait_for_barrier(path: Path, *, run_id: str, activity_id: str, timeout: float) -> dict:
    """Wait for an exact worker barrier and reject stale or foreign receipts."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            value = _read_private(path)
            _require(value.get("run_id") == run_id and value.get("activity_id") == activity_id,
                     "Activity barrier identity mismatch")
            _require(value.get("stage") == "after_confirm_before_verify"
                     and value.get("replay_allowed") is False,
                     "Activity barrier stage mismatch")
            return value
        time.sleep(0.05)
    raise SupervisorError("activity_recovery_barrier_timeout")


def kill_at_barrier(process: subprocess.Popen, barrier: Path, *, run_id: str, activity_id: str,
                    timeout: float) -> tuple[dict, int]:
    barrier_value = wait_for_barrier(barrier, run_id=run_id, activity_id=activity_id, timeout=timeout)
    _require(process.poll() is None, "worker exited before barrier termination")
    process.kill()
    try:
        exit_code = process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        raise SupervisorError("worker_sigkill_wait_timeout") from None
    _require(exit_code == -signal.SIGKILL, f"worker was not SIGKILLed: {exit_code}")
    return barrier_value, exit_code


def stop_fixture(pid: int, timeout: float = 20) -> dict:
    """Stop only the explicitly owned fixture process and record the result."""
    _require(pid > 0 and pid != os.getpid(), "invalid fixture pid")
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return {"pid": pid, "signal": "SIGTERM", "stopped": True, "already_exited": True}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return {"pid": pid, "signal": "SIGTERM", "stopped": True}
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return {"pid": pid, "signal": "SIGTERM", "stopped": True}
    return {"pid": pid, "signal": "SIGKILL", "stopped": False, "timeout_seconds": timeout}


def _read_only_recovery(fixture: dict, activity_id: str, token: str) -> tuple[dict, dict, dict]:
    dsn, database = local_database()
    title = f"AutoTest private practice {fixture['run_id']}"
    db = verify_fixture_state(dsn, database, fixture, title, "activity_soft_deleted")
    port = urlsplit(fixture["api_origin"]).port
    api = verify_profile_activity(port, token, db)
    lookup = {
        "run_id": fixture["run_id"], "schema": fixture["schema"],
        "owner_user_id": db["owner_user_id"], "activity_id": activity_id,
        "read_only": True, "database_transaction": "read_only",
        "status": "activity_soft_deleted", "detail_status": api["detail_status"],
        "profile_status": api["profile_status"],
        "training_matches": api["training_matches"],
        "deleted_at": str(db.get("deleted_at") or ""),
        "video_count": db["video_count"],
    }
    return db, api, lookup


def supervise_delete(*, app_repo: Path, fixture_path: Path, manifest: Path, device: str,
                     save_dir: Path, activity_id: str, fixture_pid: int, barrier_timeout: float = 300) -> dict:
    fixture = read_fixture(fixture_path)
    validate_fixture(fixture)
    manifest = manifest.expanduser().absolute()
    run_dir = manifest.parent
    _private_directory(run_dir)
    original = parse_json(read_local(run_dir, manifest.name))
    _require(original.get("task") == "activity.profile.review" and original.get("status") == "running",
             "Activity run is not an open running archive")
    _require(original.get("run_id") == fixture["run_id"], "fixture and manifest run mismatch")
    creation = original.get("creation")
    _require(isinstance(creation, dict) and creation.get("activity_id") == activity_id,
             "Activity ID is not bound to this run")
    _require(save_dir.is_dir() and save_dir.resolve() == save_dir, "save directory missing")

    parent = _private_directory(run_dir.parent)
    barrier = parent / f".{fixture['run_id']}.activity-recovery-barrier.json"
    token_path = parent / f".{fixture['run_id']}.activity-recovery-token.json"
    worker_stdout = parent / f".{fixture['run_id']}.activity-worker.stdout"
    worker_stderr = parent / f".{fixture['run_id']}.activity-worker.stderr"
    for path in (barrier, token_path, worker_stdout, worker_stderr):
        _require(not path.exists() and not path.is_symlink(), "supervisor receipt already exists")

    command = [sys.executable, str(ROOT / "scripts/run_ios_expo_go_fixture_flow.py"),
               "--app-repo", str(app_repo), "--fixture", str(fixture_path),
               "--device", device, "--stage", "activity-delete",
               "--save-dir", str(save_dir), "--activity-id", activity_id,
               "--artifacts", str(run_dir)]
    environment = dict(os.environ, ACTIVITY_RECOVERY_BARRIER=str(barrier),
                       ACTIVITY_RECOVERY_BARRIER_TIMEOUT=str(max(1, int(barrier_timeout))),
                       ACTIVITY_RECOVERY_TOKEN_PATH=str(token_path))
    _write_run(run_dir, "activity-supervisor-start.json", {
        "run_id": fixture["run_id"], "activity_id": activity_id,
        "device_id": device, "worker_command": command,
        "barrier": barrier.name, "replay_allowed": False,
    })
    with worker_stdout.open("xb") as stdout, worker_stderr.open("xb") as stderr:
        process = subprocess.Popen(command, cwd=ROOT, env=environment, stdout=stdout, stderr=stderr)
        try:
            barrier_value, worker_exit = kill_at_barrier(
                process, barrier, run_id=fixture["run_id"], activity_id=activity_id, timeout=barrier_timeout)
        except Exception:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)
            raise
    _write_run(run_dir, "activity-supervisor-exit.json", {
        "run_id": fixture["run_id"], "activity_id": activity_id,
        "worker_exit_code": worker_exit, "signal": "SIGKILL",
        "barrier": barrier_value, "business_replay_count": 0,
    })

    recorder = RunRecorder(manifest)
    recorder.collect()
    token_receipt = _read_private(token_path)
    _require(token_receipt.get("run_id") == fixture["run_id"]
             and token_receipt.get("activity_id") == activity_id,
             "recovery token identity mismatch")
    db, api, lookup = _read_only_recovery(fixture, activity_id, token_receipt["access_token"])
    _write_run(run_dir, "activity-recovery-db.json", db)
    _write_run(run_dir, "activity-recovery-api.json", api)
    _write_run(run_dir, "activity-recovery-lookup.json", lookup)

    fixture_stop = stop_fixture(fixture_pid)
    dsn, database = local_database()
    cleanup = check_cleanup(dsn, database, fixture["run_id"], fixture_path.parent.parent)
    cleanup.update(independent=True, processes_stopped=fixture_stop["stopped"],
                   fixture_exit="unknown", device_lock_released="not_checked",
                   write_count=cleanup["activity_create_count"] + cleanup["activity_delete_count"])
    _write_run(run_dir, "cleanup.json", cleanup)
    recorder.collect()
    recovery = recover_activity(run_dir, lookup=lookup, cleanup_observation="cleanup.json")
    report = {
        "status": recovery["status"], "run_id": fixture["run_id"],
        "activity_id": activity_id, "worker_exit_code": worker_exit,
        "business_replay_count": 0, "barrier": barrier_value,
        "db": db, "api": api, "cleanup": cleanup,
        "recovery": recovery, "worker_stdout": str(worker_stdout),
        "worker_stderr": str(worker_stderr),
    }
    _write_run(run_dir, "activity-supervisor-result.json", report)
    for path in (barrier, token_path):
        path.unlink(missing_ok=True)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--device", required=True)
    parser.add_argument("--save-dir", required=True, type=Path)
    parser.add_argument("--activity-id", required=True)
    parser.add_argument("--fixture-pid", required=True, type=int)
    parser.add_argument("--barrier-timeout", type=float, default=300)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        report = supervise_delete(app_repo=args.app_repo.expanduser().resolve(),
                                  fixture_path=args.fixture.expanduser().resolve(),
                                  manifest=args.manifest.expanduser().resolve(), device=args.device,
                                  save_dir=args.save_dir.expanduser().resolve(), activity_id=args.activity_id,
                                  fixture_pid=args.fixture_pid, barrier_timeout=args.barrier_timeout)
    except (SupervisorError, ActivityRecoveryError, FixtureError, ProbeFailure, OSError,
            ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "failed", "replay_allowed": False,
                          "errors": [f"{type(error).__name__}: {error}"]}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
