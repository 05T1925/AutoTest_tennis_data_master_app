"""Interrupt an Activity delete worker at the post-confirmation barrier.

The worker owns the UI and the DELETE request. This process only waits for the
durable barrier, sends SIGKILL to that worker, performs GET/DB-only recovery,
and tears down the fixture it was explicitly given. It never retries a write.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import http.client
import json
from multiprocessing import Pipe
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "adapters/tennis_backend"))

from adapters.tennis_backend.mobile_message_fixture import (
    FixtureError, check_cleanup, local_database,
)
from adapters.tennis_backend.probe_activity_api import (
    ProbeFailure, verify_fixture_state, verify_profile_activity,
)
from scripts.activity_delete import FlowError, require_activity_row
from scripts.activity_recovery_evidence import (
    identity_for_activity, read_arrivals, recover_activity, validate_confirmation, validate_intent, validate_save_binding,
)
from scripts.agent_cli_step import AgentStepError, hierarchy_timeout_seconds
from scripts.artifact_index import local_root, parse_json, read_local, write_exclusive
from scripts.device_lock import lock_path, validate
from scripts.inspect_single_run import Archive, Checks
from scripts.run_ios_expo_go_fixture_flow import MAESTRO_TIMEOUTS
from scripts.run_single_experiment import RunRecorder
from scripts.send_foreground_fixture_message import SendError, fixture_lifecycle_directory, read_fixture, validate_fixture


class SupervisorError(RuntimeError):
    """The interruption or read-only recovery could not be proven."""


def _require(condition, message):
    if not condition:
        raise SupervisorError(message)


def barrier_budget(env):
    # Both row and dialog need their own hierarchy and screenshot. Allow time for startup and API checks.
    return (MAESTRO_TIMEOUTS["activity-delete-prompt"] + MAESTRO_TIMEOUTS["activity-delete-confirm"]
            + 2 * (hierarchy_timeout_seconds(env) + 60) + 240)


def wait_for_barrier(path: Path, *, run_id: str, activity_id: str, timeout: float, process=None) -> dict:
    """Wait for an exact worker barrier and reject stale or foreign receipts."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise SupervisorError(f"worker exited before barrier: {process.returncode}")
        # Atomic publication links a temporary file, then drops the old name.
        if path.exists() and path.lstat().st_nlink == 1:
            value = parse_json(read_local(path.parent.resolve(), path.name))
            _require(isinstance(value, dict), "invalid barrier receipt")
            _require(value.get("run_id") == run_id and value.get("activity_id") == activity_id,
                     "Activity barrier identity mismatch")
            _require(value.get("stage") == "after_confirm_before_verify"
                     and value.get("replay_allowed") is False,
                     "Activity barrier stage mismatch")
            return value
        time.sleep(0.05)
    raise SupervisorError("activity_recovery_barrier_timeout")


def kill_at_barrier(process: subprocess.Popen, barrier: Path, *, run_id: str, activity_id: str,
                    timeout: float, identity=None) -> tuple[dict, int]:
    barrier_value = wait_for_barrier(barrier, run_id=run_id, activity_id=activity_id, timeout=timeout,
                                     process=process)
    if identity is not None:
        validate_confirmation(barrier.parent, identity, barrier_value, process.pid)
    _require(process.poll() is None, "worker exited before barrier termination")
    process.kill()
    try:
        exit_code = process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        raise SupervisorError("worker_sigkill_wait_timeout") from None
    _require(exit_code == -signal.SIGKILL, f"worker was not SIGKILLed: {exit_code}")
    return barrier_value, exit_code


def check_fixture_owner(fixture, pid):
    lifecycle = fixture_lifecycle_directory(fixture)
    serving = parse_json(read_local(lifecycle, "fixture.log").splitlines()[-1])
    _require(pid > 1 and pid != os.getpid() and serving.get("fixture_pid") == pid, "fixture pid mismatch")
    # The fixture is usually a sibling process. Check that this PID still owns the exact loopback listener.
    result = subprocess.run(["lsof", "-nP", "-a", "-p", str(pid), "-iTCP@127.0.0.1:" + str(serving["port"]),
                             "-sTCP:LISTEN", "-Fp"], capture_output=True, text=True, timeout=5)
    _require(result.returncode == 0 and f"p{pid}" in result.stdout.splitlines(), "unverified fixture listener")
    return lifecycle


def stop_fixture(fixture, pid, timeout=30):
    lifecycle = check_fixture_owner(fixture, pid)
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        raise SupervisorError("fixture stop timeout")
    fixture_lifecycle_directory(fixture, allow_ended=True)
    last = parse_json(read_local(lifecycle, "fixture.log").splitlines()[-1])
    _require(last["stage"] == "teardown_verified", "fixture teardown unconfirmed")


def device_released(device):
    try:
        fd = os.open(lock_path("ios", device), os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (FileNotFoundError, BlockingIOError):
        return False
    return True


def _read_only_recovery(fixture: dict, activity_id: str, token: str) -> tuple[dict, dict, dict]:
    dsn, database = local_database()
    title = f"AutoTest private practice {fixture['run_id']}"
    db = verify_fixture_state(dsn, database, fixture, title, "activity_soft_deleted")
    _require(db["activity_id"] == activity_id, "Activity recovery object mismatch")
    port = urlsplit(fixture["api_origin"]).port
    api = verify_profile_activity(port, token, db)
    lookup = {
        "run_id": fixture["run_id"], "schema": fixture["schema"],
        "owner_user_id": db["owner_user_id"], "activity_id": activity_id,
        "read_only": True, "database_transaction": "read_only",
        "status": "activity_soft_deleted", "detail_status": api["detail_status"],
        "profile_status": api["profile_status"],
        "training_matches": api["training_matches"],
        "deleted_at": db["deleted_at"], "count": db["count"], "detail_error_code": api["detail_error_code"],
        "video_count": db["video_count"],
    }
    return db, api, lookup


def _interrupt_worker(command, run_dir, identity, activity_id, timeout):
    barrier = run_dir / "activity-barrier.json"
    receiver, sender = Pipe(duplex=False)
    with receiver, sender, (run_dir / "activity-worker.stdout").open("xb") as stdout, \
            (run_dir / "activity-worker.stderr").open("xb") as stderr:
        environment = dict(os.environ, ACTIVITY_RECOVERY_BARRIER=str(barrier),
                           ACTIVITY_RECOVERY_BARRIER_TIMEOUT=str(max(1, int(timeout))),
                           ACTIVITY_RECOVERY_TOKEN_FD=str(sender.fileno()))
        process = subprocess.Popen(command, cwd=ROOT, env=environment, stdout=stdout, stderr=stderr,
                                   pass_fds=(sender.fileno(),))
        sender.close()
        try:
            checkpoint, exit_code = kill_at_barrier(process, barrier, run_id=identity["run_id"],
                                                    activity_id=activity_id, timeout=timeout, identity=identity)
        except BaseException as error:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
            write_exclusive(run_dir, "activity-supervisor-failure.json", {
                "run_id": identity["run_id"], "worker_pid": process.pid, "worker_exit_code": process.returncode,
                "timeout_seconds": timeout, "error": str(error) if isinstance(error, SupervisorError) else type(error).__name__,
                "replay_allowed": False,
            })
            raise
        write_exclusive(run_dir, "activity-supervisor-exit.json", {
            "run_id": identity["run_id"], "activity_id": activity_id, "worker_pid": process.pid,
            "worker_exit_code": exit_code, "signal": "SIGKILL", "barrier": checkpoint,
        })
        _require(receiver.poll(2), "recovery session unavailable")
        try:
            token = receiver.recv_bytes(4096).decode("utf-8")
        except (OSError, EOFError, UnicodeError):
            raise SupervisorError("invalid or missing recovery session") from None
        _require(token.strip(), "empty recovery session")
    return checkpoint, exit_code, token


def _verify_before_delete(recorder, identity, save_dir, activity_id):
    root = recorder.run_dir
    log = {"files": {}, "warnings": [], "attempts": []}
    archive = Archive(recorder.path, root.parent, identity["run_id"], log)
    _require(archive.manifest == recorder.manifest and archive.manifest["status"] == "running",
             "expected the same open Activity run")
    checks = Checks(archive, log)
    checks.identity_checks()
    checks.fixture_log()
    stages = archive.manifest["stages"]
    completed = checks.verify_attempts()
    _require(completed[:2] == ["activity-prepare", "activity-save-detail"]
             and completed[2:-1] in (["activity-open-profile"], ["activity-profile-login"],
                                     ["activity-open-profile", "activity-profile-login"])
             and stages[-1]["stage"] == "activity-open-training" and stages[-1]["status"] == "passed"
             and not any(entry["stage"] == "activity-delete" for entry in stages),
             "expected verified training list before delete")
    _require(local_root(save_dir) == checks.folders["activity-save-detail"], "wrong Activity save directory")
    require_activity_row(archive.tree(checks.folders["activity-open-training"] / "training.json"), identity["run_id"])
    archive.verify_files()
    intent = archive.read_json("save-intent.json")
    validate_intent(intent, identity, "save", activity_id, stages=stages)
    _require(intent == parse_json(read_local(recorder.lifecycle, "activity-save-intent.json")),
             "inconsistent Activity save intent")
    validate_save_binding(root, identity, activity_id)
    for name in ("activity-barrier.json", "activity-barrier.json.release", "delete-intent.json", "cleanup.json",
                 "verified-by-id.json", "activity-worker.stdout", "activity-worker.stderr"):
        _require(not os.path.lexists(root / name), "prior Activity evidence: " + name)
    _require(not os.path.lexists(recorder.lifecycle / "activity-delete-intent.json"), "prior Activity delete intent")


@contextmanager
def _cleanup_on_exit(recorder, fixture, fixture_path, fixture_pid, device, dsn, database):
    root = recorder.run_dir
    run_id = fixture["run_id"]
    cleanup = {}
    try:
        yield cleanup
    except BaseException as error:
        if not (root / "activity-supervisor-failure.json").exists():
            write_exclusive(root, "activity-supervisor-failure.json", {
                "run_id": run_id, "error": type(error).__name__, "replay_allowed": False,
            })
        raise
    finally:
        original_error = sys.exc_info()[1]
        phase = "stop_fixture"
        try:
            stop_fixture(fixture, fixture_pid)
            phase = "check_cleanup"
            cleanup.update(check_cleanup(dsn, database, run_id, fixture_path.parent.parent))
            cleanup.update(independent=True, processes_stopped=True, fixture_pid=fixture_pid,
                           fixture_exit="pid_absent_after_teardown", device_lock_released=device_released(device),
                           write_count=cleanup["activity_create_count"] + cleanup["activity_delete_count"])
            phase = "collect"
            write_exclusive(root, "cleanup.json", cleanup)
            recorder.collect()
        except Exception as error:
            write_exclusive(root, "activity-cleanup-failure.json", {
                "run_id": run_id, "fixture_pid": fixture_pid, "stage": phase,
                "error": type(error).__name__, "replay_allowed": False,
            })
            if original_error is None:
                raise


def supervise_delete(*, app_repo: Path, fixture_path: Path, manifest: Path, device: str,
                     save_dir: Path, activity_id: str, fixture_pid: int, barrier_timeout=None) -> dict:
    fixture = read_fixture(fixture_path)
    _, run_id, _, owner = validate_fixture(fixture)
    device = validate("ios", device)
    timeout = barrier_budget(os.environ) if barrier_timeout is None else barrier_timeout
    _require(0 < timeout <= 3600, "invalid barrier timeout")
    recorder = RunRecorder(manifest)
    run_dir = local_root(recorder.run_dir)
    original = recorder.manifest
    identity = identity_for_activity(original)
    lifecycle = check_fixture_owner(fixture, fixture_pid)
    dsn, database = local_database()
    _require(lifecycle == recorder.lifecycle == ROOT / "artifacts/backend/fixture-lifecycle" / run_id
             and identity["database"] == database == fixture["database"]
             and identity["run_id"] == run_id and identity["owner_user_id"] == owner
             and identity["device_id"] == device, "fixture or device identity mismatch")
    creation = original.get("creation", {})
    _require(creation.get("activity_id") == activity_id and creation.get("owner_user_id") == owner,
             "Activity ID is not bound to this run")
    _verify_before_delete(recorder, identity, save_dir, activity_id)
    initial = read_arrivals(lifecycle, identity)
    _require(initial["create_count"] == 1 and initial["delete_count"] == 0 and not initial["unpaired"]
             and initial["create_responses"][0].get("activity_id") == activity_id
             and initial["create_responses"][0]["http_status"] == 201, "expected a single confirmed create")
    command = [sys.executable, str(ROOT / "scripts/run_ios_expo_go_fixture_flow.py"),
               "--app-repo", str(app_repo), "--fixture", str(fixture_path),
               "--device", device, "--stage", "activity-delete",
               "--save-dir", str(save_dir), "--activity-id", activity_id,
               "--artifacts", str(run_dir)]
    write_exclusive(run_dir, "activity-supervisor-start.json", {
        "run_id": run_id, "activity_id": activity_id, "device_id": device, "request_id": identity["request_id"],
        "fixture_pid": fixture_pid, "timeout_seconds": timeout, "replay_allowed": False,
    })
    with _cleanup_on_exit(recorder, fixture, fixture_path, fixture_pid, device, dsn, database) as cleanup:
        checkpoint, worker_exit, token = _interrupt_worker(command, run_dir, identity, activity_id, timeout)
        before = read_arrivals(lifecycle, identity)
        write_exclusive(run_dir, "activity-before-recovery.json", {
            "run_id": run_id, "activity_id": activity_id, "sha256": before["raw_sha256"],
            "create_count": before["create_count"], "delete_count": before["delete_count"],
        })
        check_fixture_owner(fixture, fixture_pid)
        db, api, lookup = _read_only_recovery(fixture, activity_id, token)
        write_exclusive(run_dir, "activity-recovery-db.json", db)
        write_exclusive(run_dir, "activity-recovery-api.json", api)
        write_exclusive(run_dir, "activity-recovery-lookup.json", lookup)
    replay_count = cleanup["write_count"] - len(before["arrivals"])
    recovery = recover_activity(run_dir, lookup_receipt="activity-recovery-lookup.json",
                                cleanup_observation="cleanup.json")
    report = {
        "status": recovery["status"], "run_id": run_id, "activity_id": activity_id,
        "worker_exit_code": worker_exit, "business_replay_count": replay_count, "barrier": checkpoint,
        "db": db, "api": api, "cleanup": cleanup, "recovery": recovery,
        "worker_stdout": str(run_dir / "activity-worker.stdout"), "worker_stderr": str(run_dir / "activity-worker.stderr"),
    }
    write_exclusive(run_dir, "activity-supervisor-result.json", report)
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
    parser.add_argument("--barrier-timeout", type=float, help="Seconds (default covers both flows and observations)")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        report = supervise_delete(app_repo=args.app_repo.expanduser().resolve(),
                                  fixture_path=args.fixture.expanduser().resolve(),
                                  manifest=args.manifest.expanduser().resolve(), device=args.device,
                                  save_dir=args.save_dir.expanduser().resolve(), activity_id=args.activity_id,
                                  fixture_pid=args.fixture_pid, barrier_timeout=args.barrier_timeout)
    except (psycopg.Error, http.client.HTTPException) as error:
        print(json.dumps({"status": "failed", "replay_allowed": False, "errors": [type(error).__name__]}))
        return 1
    except (SupervisorError, SendError, AgentStepError, FlowError, FixtureError, ProbeFailure, OSError, EOFError,
            ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "failed", "replay_allowed": False,
                          "errors": [f"{type(error).__name__}: {error}"]}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
