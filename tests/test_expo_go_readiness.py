import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.activity_delete import FlowError
from scripts import expo_go_readiness as readiness


class ExpoGoReadinessTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.app = self.root / "app"
        self.app.mkdir()
        self.env = {"IOS_METRO_PORT": "18089"}

    def tearDown(self):
        self.temp.cleanup()

    def test_listener_requires_one_pid_and_expected_project_root(self):
        outputs = iter([
            "p123\ncnode\ntIPv4\nn127.0.0.1:18089\ntIPv6\nn[*]:18089\n",
            "fcwd\nn" + str(self.app.resolve()) + "\n",
            "node expo start --port 18089",
        ])
        def fake(*args, **kwargs):
            return type("R", (), {"returncode": 0, "stdout": next(outputs), "stderr": ""})()
        with patch.object(readiness.subprocess, "run", side_effect=fake):
            value = readiness.listener_snapshot(18089, self.app, self.env)
        self.assertEqual(value["pid"], 123)
        self.assertEqual(value["endpoints"], ["127.0.0.1:18089", "[*]:18089"])
        self.assertEqual(value["cwd"], str(self.app.resolve()))

    def test_listener_rejects_pid_multiplexing(self):
        result = type("R", (), {"returncode": 0, "stdout": "p1\ncnode\nn*:18089\np2\ncnode\nn*:18089\n", "stderr": ""})()
        with patch.object(readiness.subprocess, "run", return_value=result), self.assertRaisesRegex(
                FlowError, "multiple_pids"):
            readiness.listener_snapshot(18089, self.app, self.env)

    def test_receipt_is_immutable_and_expiry_is_enforced(self):
        path = self.root / "guest-readiness.json"
        value = {"schema": readiness.SCHEMA, "status": "passed", "receipt_id": "r",
                 "expires_at": 0, "source_hashes": readiness._source_hashes(), "metro": {},
                 "device_id": "12345678-1234-1234-1234-123456789ABC"}
        path.write_text(json.dumps(value)); path.chmod(0o600)
        with self.assertRaisesRegex(FlowError, "expired"):
            readiness._validate_receipt(value, path)
        with self.assertRaisesRegex(FlowError, "output_exists"):
            readiness.create_guest_handoff(self.app, value["device_id"], path.parent, self.env)

    def test_receipt_source_change_is_rejected_before_device_calls(self):
        path = self.root / "guest-readiness.json"
        value = {"schema": readiness.SCHEMA, "status": "passed", "receipt_id": "r",
                 "expires_at": 9999999999, "source_hashes": {"wrong": "hash"}, "metro": {},
                 "device_id": "12345678-1234-1234-1234-123456789ABC"}
        path.write_text(json.dumps(value)); path.chmod(0o600)
        with patch.object(readiness, "simulator_identity") as sim, self.assertRaisesRegex(
                FlowError, "source_changed"):
            readiness.verify_guest_handoff(path, self.app, value["device_id"], self.env, reobserve=False)
        sim.assert_not_called()

    def test_manifest_digest_can_change_while_bundle_identity_stays_stable(self):
        before = {"sdk_version": "54.0.0", "project_root": "/app", "bundle_sha256": "b",
                  "bundle_bytes": 10, "manifest_sha256": "old"}
        after = dict(before, manifest_sha256="new")
        readiness._same_metro(before, after)
        with self.assertRaisesRegex(FlowError, "metro_changed"):
            readiness._same_metro(before, dict(after, bundle_sha256="other"))

    def test_activity_runner_rejects_handoff_for_non_prepare_stage(self):
        from scripts import run_ios_expo_go_fixture_flow as runner
        with self.assertRaisesRegex(FlowError, "only_for_activity_prepare"):
            runner.run(self.app, self.root / "fixture.json", "12345678-1234-1234-1234-123456789ABC",
                       "activity-save-detail", self.root / "run", guest_receipt=self.root / "r.json")

    def test_bootstrap_flow_handles_only_semantic_system_prompts(self):
        flow = (readiness.ROOT / "maestro/ios-expo-go-readiness-bootstrap.yaml").read_text()
        self.assertIn("在“Expo Go”中打开", flow)
        self.assertIn("不允许", flow)
        self.assertNotIn("point:", flow)
        self.assertIn("^推荐$", flow)

    def test_profile_navigation_is_semantic_and_does_not_login(self):
        flow = (readiness.ROOT / "maestro/ios-expo-go-readiness-profile.yaml").read_text()
        self.assertIn("我的, tab, 5 of 5", flow)
        self.assertIn("登录后使用我的页", flow)
        self.assertNotIn("inputText", flow)


if __name__ == "__main__":
    unittest.main()
