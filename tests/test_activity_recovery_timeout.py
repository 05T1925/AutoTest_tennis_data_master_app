import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.run_ios_expo_go_fixture_flow import run_maestro


class ActivityRecoveryTimeoutTest(unittest.TestCase):
    def test_timeout_writes_bounded_stage_diagnostic(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            env = {"MAESTRO_BIN": "/tmp/maestro"}
            timeout = __import__("subprocess").TimeoutExpired(["maestro"], 240, output=b"partial")
            with patch("scripts.run_ios_expo_go_fixture_flow.subprocess.run", side_effect=timeout), \
                    patch("scripts.run_ios_expo_go_fixture_flow.device_fds", return_value=()):
                result = run_maestro(Path("maestro/ios-activity-delete.yaml").resolve(), output, env, "sim",
                                     "activity-delete-prompt")
            self.assertTrue(result["timed_out"])
            self.assertEqual(result["budget_seconds"], 240)
            diagnostic = output / "timeout-diagnostic.json"
            self.assertTrue(diagnostic.is_file())
            self.assertEqual(diagnostic.stat().st_mode & 0o777, 0o600)
