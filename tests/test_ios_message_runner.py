"""Regression checks for iOS network and two-Simulator message gates."""

import importlib.util
import json
from pathlib import Path
import tempfile
import plistlib
import unittest
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ios_message_runner", ROOT / "scripts/mobile_message_runner.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

NETWORK_SPEC = importlib.util.spec_from_file_location(
    "local_network", ROOT / "adapters/tennis_backend/local_network.py"
)
network = importlib.util.module_from_spec(NETWORK_SPEC)
NETWORK_SPEC.loader.exec_module(network)


class IosMessageRunnerTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.fixture = {
            "run_id": "012345abcdef", "schema": "test_mobile_012345abcdef",
            "database": "tennis_mobile_e2e_test", "code": "000000",
            "conversation_id": "test-conversation", "platform": "ios",
            "api_origin": "http://127.0.0.1:18080",
            "fixture_log": str(self.root / "tennis-mobile-012345abcdef-private/fixture.log"),
            "accounts": {
                "A": {"phone": "12025550100", "nickname": "Mobile A 012345abcdef", "user_id": "user-a"},
                "B": {"phone": "12025550101", "nickname": "Mobile B 012345abcdef", "user_id": "user-b"},
            },
        }
        self.fixture_path = self.root / "fixture.json"
        self.fixture_path.write_text(json.dumps(self.fixture))
        self.fixture_path.chmod(0o600)

    def test_local_origins_are_explicit(self):
        self.assertEqual(network.local_origin("ios", "127.0.0.1", 18080), "http://127.0.0.1:18080")
        self.assertEqual(network.local_origin("android", "127.0.0.1", 18080), "http://10.0.2.2:18080")

    def test_remote_or_non_loopback_network_is_rejected(self):
        app = self.root / "product"
        (app / "config").mkdir(parents=True)
        override = self.root / "network.json"
        config = {"backend": {"host": "127.0.0.1", "port": 18080},
                  "public": {"apiBaseUrl": "http://127.0.0.1:18080"}}
        (app / "config/network.json").write_text(json.dumps(config))
        override.write_text(json.dumps(config))
        self.assertEqual(network.matching_network(app, str(override), "ios"), (18080, "http://127.0.0.1:18080"))
        for invalid in (
            {"backend": {"host": "0.0.0.0", "port": 18080},
             "public": {"apiBaseUrl": "http://127.0.0.1:18080"}},
            {"backend": {"host": "127.0.0.1", "port": 18080},
             "public": {"apiBaseUrl": "https://api.example.invalid"}},
        ):
            override.write_text(json.dumps(invalid))
            with self.assertRaises(network.NetworkError):
                network.matching_network(app, str(override), "ios")

    def test_fixture_must_match_resolved_origin(self):
        args = SimpleNamespace(a="B224D854-8A07-4FE0-9983-5A28D1B6BFA0",
                               b="D6C96BFE-4090-4572-A968-4C1BB7901B2E", fixture=self.fixture_path,
                               app_repo=self.root, foreground_evidence=None)
        with patch.object(runner, "resolve_app", return_value=("example.tennis.app", "http://127.0.0.1:18081")), \
             patch.object(runner, "claim_devices") as claim:
            with self.assertRaisesRegex(runner.RunError, "matching platform and API origin"):
                runner.run(args, False, "ios")
            claim.assert_not_called()

    def test_same_udid_rejected_before_product_or_simulator_tools(self):
        args = SimpleNamespace(a="B224D854-8A07-4FE0-9983-5A28D1B6BFA0",
                               b="b224d854-8a07-4fe0-9983-5a28d1b6bfa0", fixture=self.fixture_path,
                               app_repo=self.root, foreground_evidence=None)
        with patch.object(runner, "resolve_app") as resolve, self.assertRaises(runner.RunError):
            runner.run(args, False, "ios")
        resolve.assert_not_called()

    def test_missing_bundle_id_stops_before_health_or_device_control(self):
        app = self.root / "product"
        (app / "app").mkdir(parents=True)
        (app / "config").mkdir()
        config_file = self.root / "network.json"
        config_file.write_text(json.dumps({}))
        with patch.object(runner, "capture", return_value=json.dumps({"ios": {}})):
            with patch.object(runner.http.client, "HTTPConnection") as connection:
                with self.assertRaisesRegex(runner.RunError, "ios.bundleIdentifier"):
                    runner.resolve_app({"TENNIS_APP_NETWORK_CONFIG": str(config_file)}, app, "ios")
                connection.assert_not_called()

    def test_unbooted_simulator_rejected(self):
        with self.assertRaises(runner.RunError):
            runner.ios_device_build(
                "B224D854-8A07-4FE0-9983-5A28D1B6BFA0", "example.tennis.app",
                {"B224D854-8A07-4FE0-9983-5A28D1B6BFA0":
                 {"isAvailable": True, "state": "Shutdown", "runtime": "iOS-27-0"}},
            )

    def test_installed_apps_must_match_reference_and_each_other(self):
        app_id = "example.tennis.app"
        app = self.root / "Tennis.app"
        app.mkdir()
        (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": app_id,
                                                        "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
                                                        "CFBundleShortVersionString": "1.0",
                                                        "CFBundleVersion": "1"}))
        (app / "main.jsbundle").write_bytes(b"first build")
        reference = runner.bundle_build(app, app_id)
        ready = {"runtime": "iOS-27-0", **reference}
        with patch.object(runner, "simulator_devices"), patch.object(runner, "ios_device_build") as installed:
            args = SimpleNamespace(build_app=app)
            ids = {"A": "A-udid", "B": "B-udid"}
            installed.side_effect = [ready, ready]
            self.assertEqual(runner.matched_builds(args, "ios", ids, app_id)[0], reference["app_sha256"])
            (app / "main.jsbundle").write_bytes(b"different build")
            installed.side_effect = [ready, ready]
            with self.assertRaisesRegex(runner.RunError, "match the supplied"):
                runner.matched_builds(args, "ios", ids, app_id)

    def test_cleanup_checks_only_the_requested_run(self):
        from mobile_message_fixture import FixtureError, check_cleanup, write_private_json

        (self.root / "tennis-mobile-aaaaaaaaaaaa-private").mkdir()
        with patch("mobile_message_fixture.check_namespace") as check:
            receipt = check_cleanup("private", "local", self.fixture["run_id"], self.root)
            self.assertTrue(receipt["fixture_files_absent"])
            check.assert_called_once_with("private", "local", self.fixture["schema"])
            (self.root / f"tennis-mobile-{self.fixture['run_id']}-private").mkdir()
            with self.assertRaisesRegex(FixtureError, "temporary directory"):
                check_cleanup("private", "local", self.fixture["run_id"], self.root)

    def test_cleanup_receipt_binds_scope_and_arrival_digest(self):
        import mobile_message_fixture as fixture_module
        from mobile_message_fixture import check_cleanup

        module_file = self.root / "AutoTest/adapters/tennis_backend/mobile_message_fixture.py"
        module_file.parent.mkdir(parents=True)
        module_file.touch()
        lifecycle = self.root / "AutoTest/artifacts/backend/fixture-lifecycle" / self.fixture["run_id"]
        lifecycle.mkdir(parents=True)
        scope = fixture_module.cleanup_scope_sha256(self.fixture["run_id"], self.fixture["schema"],
                                                    self.fixture["database"])
        log = lifecycle / "fixture.log"
        log.write_text(json.dumps({
            "run_id": self.fixture["run_id"], "schema": self.fixture["schema"],
            "database": self.fixture["database"], "stage": "prepared",
            "cleanup_scope_sha256": scope,
        }) + "\n")
        log.chmod(0o600)
        arrivals = lifecycle / "message-posts.jsonl"
        arrivals.write_text(json.dumps({"run_id": self.fixture["run_id"], "stage": "message_post"}) + "\n")
        arrivals.chmod(0o600)
        with patch.object(fixture_module, "__file__", str(module_file)), \
             patch.object(fixture_module, "check_namespace"):
            receipt = check_cleanup("private", self.fixture["database"], self.fixture["run_id"], self.root)
        self.assertEqual(receipt["cleanup_scope_sha256"], scope)
        self.assertEqual(receipt["message_post_count"], 1)
        self.assertEqual(receipt["message_posts_sha256"],
                         __import__("hashlib").sha256(arrivals.read_bytes()).hexdigest())

    def test_cleanup_receipt_writer_uses_private_mode_and_refuses_symlinks(self):
        from mobile_message_fixture import FixtureError, write_private_json

        target = self.root / "cleanup.json"
        write_private_json(target, {"run_id": self.fixture["run_id"], "schema_absent": True})
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        preserved = self.root / "preserved.json"
        preserved.write_text("keep")
        link = self.root / "receipt-link.json"
        link.symlink_to(preserved)
        with self.assertRaisesRegex(FixtureError, "symlinked"):
            write_private_json(link, {"run_id": self.fixture["run_id"]})
        self.assertEqual(preserved.read_text(), "keep")

    def test_foreground_evidence_must_be_separate(self):
        evidence = self.root / "foreground"
        evidence.mkdir()
        (evidence / "result.json").write_text(json.dumps({"gate": "foreground", "passed": True,
                                                                "run_id": self.fixture["run_id"]}))
        (evidence / "manifest.json").write_text(json.dumps({"status": "failed",
            "fixture": {"run_id": self.fixture["run_id"]}}))
        with self.assertRaises(runner.RunError):
            runner.foreground_gate(evidence, self.fixture["run_id"])

    def test_failed_flow_keeps_attempt_without_result(self):
        artifacts = self.root / "run"
        artifacts.mkdir()
        with patch.object(runner.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            with self.assertRaises(runner.RunError):
                runner.run_flow(artifacts, "b-ready", "B224D854-8A07-4FE0-9983-5A28D1B6BFA0", {})
        self.assertFalse((artifacts / "result.json").exists())


if __name__ == "__main__":
    unittest.main()
