import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.activity_recovery_supervisor import (
    SupervisorError, kill_at_barrier, wait_for_barrier,
)


class ActivityRecoverySupervisorTest(unittest.TestCase):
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
