import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import activity_recovery_supervisor as supervisor
from adapters.tennis_backend import probe_activity_api as probe
from scripts.activity_recovery_supervisor import (
    SupervisorError, kill_at_barrier, wait_for_barrier,
)


class ActivityRecoverySupervisorTest(unittest.TestCase):
    def test_fixture_pid_and_listener_must_both_match_before_stopping(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        pid = os.getpid() + 1000
        log = root / "fixture.log"
        log.write_text(json.dumps({"fixture_pid": pid, "port": 18765}))
        log.chmod(0o600)
        with patch.object(supervisor, "fixture_lifecycle_directory", return_value=root), \
                patch.object(subprocess, "run") as lsof, patch.object(os, "kill") as kill:
            with self.assertRaisesRegex(SupervisorError, "pid mismatch"):
                supervisor.stop_fixture({}, pid + 1)
            lsof.assert_not_called()
            lsof.return_value = subprocess.CompletedProcess([], 0, f"p{pid+1}\n")
            with self.assertRaisesRegex(SupervisorError, "unverified fixture listener"):
                supervisor.stop_fixture({}, pid)
            self.assertIn("-iTCP@127.0.0.1:18765", lsof.call_args.args[0])
            kill.assert_not_called()

    def test_timeout_and_child_exit_record_the_actual_worker_status(self):
        for code, reason, status in (("import time; time.sleep(30)", "barrier_timeout", -15),
                                     ("raise SystemExit(7)", "exited before barrier", 7)):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                with self.assertRaisesRegex(SupervisorError, reason):
                    supervisor._interrupt_worker([sys.executable, "-c", code], root,
                                                 {"run_id": "abcdef123456"}, "activity-1", 1)
                failure = json.loads((root / "activity-supervisor-failure.json").read_text())
                self.assertEqual(failure["worker_exit_code"], status)
                self.assertFalse(failure["replay_allowed"])
                self.assertFalse((root / "activity-supervisor-exit.json").exists())

    def test_recovery_failure_and_cleanup_failure_are_both_retained(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        fixture = {"run_id": "abcdef123456"}
        recorder = Mock(run_dir=root)
        with patch.object(supervisor, "stop_fixture") as stop, \
                patch.object(supervisor, "check_cleanup", side_effect=OSError("private detail")), \
                self.assertRaisesRegex(SupervisorError, "readback"):
            with supervisor._cleanup_on_exit(recorder, fixture, root / "fixture.json", 1234, "sim", "dsn", "db"):
                raise SupervisorError("readback")
        stop.assert_called_once_with(fixture, 1234)
        self.assertFalse((root / "cleanup.json").exists())
        self.assertTrue((root / "activity-supervisor-failure.json").exists())
        failure = json.loads((root / "activity-cleanup-failure.json").read_text())
        self.assertEqual(failure["stage"], "check_cleanup")
        self.assertNotIn("private detail", str(failure))

    def test_deleted_timestamp_and_id_come_from_the_verified_row(self):
        fixture = {"run_id": "abcdef123456", "schema": "test_mobile_abcdef123456", "database": "test",
                   "api_origin": "http://127.0.0.1:18084", "accounts": {"A": {"user_id": "owner"}}}
        row = ("activity-1", "owner", "casual_hit", "private", "AutoTest private practice abcdef123456",
               "2026-12-28T01:02:03Z")
        replies = [{"detail": {"code": "TENNIS_ACTIVITY_NOT_FOUND"}}, {"training": []}]
        with patch.object(supervisor, "local_database", return_value=("dsn", "test")), \
                patch.object(probe, "read_activity_state", return_value=([row], 0)), \
                patch.object(probe, "request", side_effect=replies) as http:
            db, api, lookup = supervisor._read_only_recovery(fixture, "activity-1", "synthetic")
            self.assertEqual(lookup["deleted_at"], row[5])
            self.assertEqual(db["activity_id"], api["activity_id"])
            with self.assertRaisesRegex(SupervisorError, "object mismatch"):
                supervisor._read_only_recovery(fixture, "activity-2", "synthetic")
            self.assertEqual([call.args[1] for call in http.call_args_list], ["GET", "GET"])

    def test_worker_early_exit_never_reaches_fault_barrier(self):
        with tempfile.TemporaryDirectory() as directory:
            process = subprocess.Popen([sys.executable, "-c", "raise SystemExit(1)"])
            self.assertEqual(process.wait(timeout=5), 1)
            with self.assertRaisesRegex(SupervisorError, "exited before barrier"):
                kill_at_barrier(process, Path(directory) / "barrier", run_id="abcdef123456",
                                activity_id="activity-1", timeout=0.1)

    def test_barrier_requires_current_run_and_activity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            barrier = root / "barrier.json"
            barrier.write_text(json.dumps({
                "run_id": "000000000000", "activity_id": "wrong",
                "stage": "after_confirm_before_verify", "replay_allowed": False,
            }))
            barrier.chmod(0o600)
            with self.assertRaisesRegex(SupervisorError, "identity mismatch"):
                wait_for_barrier(barrier, run_id="111111111111", activity_id="right", timeout=0.1)

    def test_worker_is_sigkilled_at_barrier_without_release_or_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            barrier = root / "barrier.json"
            replay = root / "replay"
            code = (
                "import json,time,pathlib; "
                f"p=pathlib.Path({str(barrier)!r}); "
                f"p.write_text(json.dumps({{'run_id':'abcdef123456','activity_id':'activity-1',"
                "'stage':'after_confirm_before_verify','replay_allowed':False})); "
                "p.chmod(0o600); time.sleep(30); "
                f"pathlib.Path({str(replay)!r}).write_text('replayed')"
            )
            process = subprocess.Popen([sys.executable, "-c", code])
            barrier_value, exit_code = kill_at_barrier(
                process, barrier, run_id="abcdef123456", activity_id="activity-1", timeout=3)
            self.assertEqual(exit_code, -9)
            self.assertFalse(replay.exists())
            self.assertFalse(barrier_value["replay_allowed"])
