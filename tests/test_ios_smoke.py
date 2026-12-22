"""Static checks for the iOS smoke flow and Simulator runner."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class IosSmokeTest(unittest.TestCase):
    def setUp(self):
        self.flow = (ROOT / "maestro/ios-guest-smoke.yaml").read_text()
        self.runner = (ROOT / "scripts/run-ios-smoke.sh").read_text()

    def test_flow_is_ios_scoped_and_read_only(self):
        self.assertIn("\${MAESTRO_IOS_APP_ID}", self.flow)
        self.assertIn("ios-guest-login", self.flow)
        self.assertIn("clearState: true", self.flow)
        self.assertNotIn("inputText", self.flow)
        self.assertNotIn("发送", self.flow)

    def test_runner_requires_bundle_id_and_booted_simulator(self):
        self.assertIn("ios.bundleIdentifier", self.runner)
        self.assertIn("IOS_DEVICE_ID", self.runner)
        self.assertIn("(Booted)", self.runner)
        self.assertIn("xcrun simctl get_app_container", self.runner)
        self.assertIn("MAESTRO_IOS_APP_ID", self.runner)
        self.assertIn("junit.xml", self.runner)

    def test_runner_rejects_remote_or_android_api_origin(self):
        self.assertIn("127\\.0\\.0\\.1|localhost", self.runner)
        self.assertNotIn("10\\.0\\.2\\.2", self.runner)
