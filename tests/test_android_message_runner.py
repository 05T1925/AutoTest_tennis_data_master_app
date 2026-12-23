"""Regression checks for external checkout paths and serial message orchestration."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("message_runner", ROOT / "scripts/mobile_message_runner.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

sys.path.insert(0, str(ROOT / "adapters/tennis_backend"))
PROBE_SPEC = importlib.util.spec_from_file_location(
    "message_api_probe", ROOT / "adapters/tennis_backend/probe_message_api.py"
)
probe = importlib.util.module_from_spec(PROBE_SPEC)
PROBE_SPEC.loader.exec_module(probe)


class MessageRunnerTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.app = self.root / "product checkout"
        (self.app / "app").mkdir(parents=True)
        (self.app / "config").mkdir()
        self.network = self.root / "network.json"
        self.network.write_text("{}")
        self.fixture = {
            "run_id": "012345abcdef", "schema": "test_mobile_012345abcdef",
            "database": "tennis_mobile_e2e_test",
            "platform": "android", "api_origin": "http://10.0.2.2:18080",
            "fixture_log": str(self.root / "autotest/artifacts/backend/fixture-lifecycle/012345abcdef/fixture.log"),
            "code": "000000", "conversation_id": "test-conversation",
            "accounts": {
                "A": {"phone": "12025550100", "nickname": "Mobile A 012345abcdef", "user_id": "user-a"},
                "B": {"phone": "12025550101", "nickname": "Mobile B 012345abcdef", "user_id": "user-b"},
            },
        }
        self.fixture_path = self.root / "tennis-mobile-012345abcdef-test" / "fixture.json"
        self.fixture_path.parent.mkdir()
        self.fixture_path.write_text(json.dumps(self.fixture))
        self.fixture_path.chmod(0o600)
        fixture_log = Path(self.fixture["fixture_log"])
        fixture_log.parent.mkdir(parents=True, mode=0o700)
        fixture_log.write_text('{"run_id":"012345abcdef","stage":"seeded"}\n')
        fixture_log.chmod(0o600)
        self.args = SimpleNamespace(app_repo=self.app, fixture=self.fixture_path,
                                    a="emulator-5554", b="emulator-5556", foreground_evidence=None,
                                    build_apk=self.root / "confirmed.apk",
                                    build_source="synthetic:product-build")

    def test_fixture_private_file(self):
        self.assertEqual(runner.read_fixture(self.fixture_path), self.fixture)
        self.fixture_path.chmod(0o644)
        with self.assertRaises(runner.RunError):
            runner.read_fixture(self.fixture_path)

    def test_fixture_symlink_rejected(self):
        link = self.root / "link.json"
        link.symlink_to(self.fixture_path)
        with self.assertRaises(OSError):
            runner.read_fixture(link)

    def test_expo_uses_explicit_checkout(self):
        network = {"backend": {"host": "127.0.0.1", "port": 18080},
                   "public": {"apiBaseUrl": "http://10.0.2.2:18080"}}
        (self.app / "config/network.json").write_text(json.dumps(network))
        self.network.write_text(json.dumps(network))
        expo = {"android": {"package": "example.tennis"},
                "extra": {"network": {"public": network["public"]}}}
        with patch.object(runner, "capture", return_value=json.dumps(expo)) as capture:
            with patch.object(runner.http.client, "HTTPConnection") as connection:
                response = connection.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = b'{"status":"ok","environment":"development","database":"ok"}'
                env = {"TENNIS_APP_NETWORK_CONFIG": str(self.network)}
                self.assertEqual(runner.resolve_app(env, self.app, "android"), ("example.tennis", "http://10.0.2.2:18080"))
                self.assertEqual(capture.call_args.kwargs["cwd"], self.app / "app")
                connection.assert_called_once_with("127.0.0.1", 18080, timeout=5)

    def test_missing_package_stops_before_health_or_devices(self):
        with patch.object(runner, "capture", return_value='{"android":{}}'):
            with patch.object(runner.http.client, "HTTPConnection") as connection:
                with self.assertRaises(runner.RunError):
                    runner.resolve_app({"TENNIS_APP_NETWORK_CONFIG": str(self.network)}, self.app, "android")
                connection.assert_not_called()

    def test_verifier_is_owned_by_autotest(self):
        empty = subprocess.CompletedProcess([], 1, "", "Expected one persisted run message; found 0.")
        with patch.object(runner.subprocess, "run", return_value=empty) as execute:
            runner.require_empty_fixture(self.args, {})
            command = execute.call_args.args[0]
            self.assertEqual(command[1], str(ROOT / "adapters/tennis_backend/mobile_message_fixture.py"))
            self.assertEqual(command[2:5], ["--app-repo", str(self.app), "verify"])

    def simulate_run(self, *, failing_stage=None):
        self.stages = []

        def flow(artifacts, stage, serial, env):
            self.stages.append((stage, serial))
            if stage == failing_stage:
                raise runner.RunError("Simulated UI assertion failure")

        def verify(command, **kwargs):
            receipt = {"client_message_id": "app-user-a-test-conversation-test", "message_id": "message-test"}
            json.dump(receipt, kwargs["stdout"])
            kwargs["stdout"].flush()
            return subprocess.CompletedProcess(command, 0)

        build = {"android": "15", "apk_sha256": {"base.apk": "a" * 64}}
        self.args.build_apk.write_bytes(b"trusted fixture apk")
        def captured(args, **kwargs):
            return "a" * 40 if args and args[0] == "git" else "2.14.0"
        with (
            patch.object(runner, "ROOT", self.root / "autotest"),
            patch.object(runner, "resolve_app", return_value=("example.tennis", "http://10.0.2.2:18080")),
            patch.object(runner, "require_empty_fixture"),
            patch.object(runner, "capture", side_effect=captured),
            patch.object(runner, "device_build", return_value=build),
            patch.object(runner, "android_artifact_manifest", return_value={"artifact_sha256": "a" * 64}),
            patch.object(runner, "run_flow", side_effect=flow),
            patch.object(runner.subprocess, "run", side_effect=verify),
        ):
            runner.run(self.args, False)

    def test_flow_paths_and_junit_required(self):
        artifacts = self.root / "run"
        artifacts.mkdir()
        with patch.object(runner.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as execute:
            with self.assertRaises(runner.RunError):
                runner.run_flow(artifacts, "b-ready", self.args.b, {})
            command = execute.call_args.args[0]
            self.assertIn(str(ROOT / "maestro/message/b-ready.yaml"), command)
            self.assertEqual(command[command.index("--device") + 1], self.args.b)
            self.assertEqual(command[command.index("--output") + 1], str(artifacts / "b-ready/junit.xml"))

    def test_background_flow_preserves_launch_setting(self):
        flow = (ROOT / "maestro/message/b-restore.yaml").read_text()
        self.assertIn("stopApp: false", flow)
        self.assertNotIn("clearState: true", flow)

    def test_api_probe_send_uses_one_http_attempt(self):
        with patch.object(probe.http.client, "HTTPConnection") as factory:
            response = factory.return_value.getresponse.return_value
            response.status = 201
            response.read.return_value = b'{"ok":true}'
            result = probe.request(
                18080,
                "POST",
                "/send",
                201,
                payload={"id": "run-once"},
                token="private",
            )
            self.assertEqual(result, {"ok": True})
            factory.assert_called_once_with("127.0.0.1", 18080, timeout=5)
            factory.return_value.request.assert_called_once()
            self.assertEqual(factory.return_value.request.call_args.args[0:2], ("POST", "/send"))
            self.assertIn("Bearer private", factory.return_value.request.call_args.args[3].values())
            factory.return_value.close.assert_called_once()

    def test_api_probe_rejects_mismatched_or_remote_network_config(self):
        app_repo = self.root / "probe-product"
        config_dir = app_repo / "config"
        config_dir.mkdir(parents=True)
        backend_config = {
            "backend": {"host": "127.0.0.1", "port": 18080},
            "public": {"apiBaseUrl": "http://10.0.2.2:18080"},
        }
        (config_dir / "network.json").write_text(json.dumps(backend_config))
        with patch.dict("os.environ", {"TENNIS_APP_NETWORK_CONFIG": str(self.network)}):
            self.network.write_text(json.dumps(backend_config))
            self.assertEqual(probe.resolve_network(app_repo, "android"), (18080, "http://10.0.2.2:18080"))
            for invalid in [
                {
                    "backend": {"host": "0.0.0.0", "port": 18080},
                    "public": {"apiBaseUrl": "http://10.0.2.2:18080"},
                },
                {
                    "backend": {"host": "127.0.0.1", "port": 18081},
                    "public": {"apiBaseUrl": "http://10.0.2.2:18081"},
                },
                {
                    "backend": {"host": "127.0.0.1", "port": 18080},
                    "public": {"apiBaseUrl": "https://api.example.invalid"},
                },
            ]:
                self.network.write_text(json.dumps(invalid))
                with self.assertRaises(probe.FixtureError):
                    probe.resolve_network(app_repo, "android")

    def test_stages_serial_and_artifacts_owned_by_autotest(self):
        self.simulate_run()
        self.assertEqual(self.stages, [("b-ready", self.args.b), ("a-send", self.args.a), ("b-receive", self.args.b)])
        result = self.root / "autotest/artifacts/maestro/android-message-012345abcdef/result.json"
        self.assertTrue(json.loads(result.read_text())["verified"])
        record = json.loads((result.parent / "manifest.json").read_text())
        self.assertEqual(record["status"], "verified")
        self.assertRegex(record["request_id"], r"^[0-9a-f-]{36}$")
        self.assertEqual(record["evidence"]["verify"], "verify.log")
        self.assertEqual(record["evidence"]["fixture_log"], "fixture.log")
        self.assertIn('"stage":"seeded"', (result.parent / "fixture.log").read_text())
        self.assertEqual(len(record["evidence"]["junit"]), 3)
        self.assertFalse((self.app / "artifacts").exists())

    def test_failed_send_preserves_attempt_without_resend(self):
        with self.assertRaises(runner.RunError):
            self.simulate_run(failing_stage="a-send")
        self.assertEqual(self.stages, [("b-ready", self.args.b), ("a-send", self.args.a)])
        attempt = self.root / "autotest/artifacts/maestro/android-message-012345abcdef"
        self.assertTrue((attempt / "run.json").is_file())
        failed = json.loads((attempt / "manifest.json").read_text())
        self.assertEqual(failed["manifest_version"], 1)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["fixture"]["run_id"], "012345abcdef")
        self.assertFalse((attempt / "result.json").exists())
        with self.assertRaises(runner.RunError):
            self.simulate_run()
        self.assertEqual(self.stages, [])

    def test_same_device_rejected_before_tools(self):
        self.args.b = self.args.a
        with patch.object(runner, "resolve_app") as resolve:
            with self.assertRaises(runner.RunError):
                runner.run(self.args, False)
            resolve.assert_not_called()

    def test_background_requires_different_successful_foreground_run(self):
        evidence = self.root / "foreground"
        evidence.mkdir()
        record = {"verified": True, "gate": "foreground", "run_id": self.fixture["run_id"]}
        (evidence / "result.json").write_text(json.dumps(record))
        (evidence / "manifest.json").write_text(json.dumps({"status": "passed",
            "fixture": {"run_id": self.fixture["run_id"]}}))
        with self.assertRaises(runner.RunError):
            runner.foreground_gate(evidence, self.fixture["run_id"])
        record["run_id"] = "abcdef012345"
        (evidence / "result.json").write_text(json.dumps(record))
        (evidence / "manifest.json").write_text(json.dumps({"status": "passed",
            "fixture": {"run_id": "abcdef012345"}}))
        runner.foreground_gate(evidence, self.fixture["run_id"])

    def test_android_both_installs_must_match_trusted_apk(self):
        args = SimpleNamespace(build_apk=self.root / "confirmed.apk")
        builds = {"A": {"android": "15", "apk_sha256": {"base.apk": "a" * 64}},
                  "B": {"android": "15", "apk_sha256": {"base.apk": "a" * 64}}}
        with patch.object(runner, "android_artifact_manifest", return_value={"artifact_sha256": "a" * 64}):
            with patch.object(runner, "device_build", side_effect=[builds["A"], builds["B"]]):
                build_id, matched = runner.matched_builds(args, "android", {"A": "emulator-1", "B": "emulator-2"},
                                                          "example.tennis")
        self.assertEqual(build_id, "a" * 64)
        self.assertEqual(matched["A"]["device_id"], "emulator-1")
        with patch.object(runner, "android_artifact_manifest", return_value={"artifact_sha256": "b" * 64}):
            with patch.object(runner, "device_build", side_effect=[builds["A"], builds["B"]]):
                with self.assertRaisesRegex(runner.RunError, "trusted APK SHA-256"):
                    runner.matched_builds(args, "android", {"A": "emulator-1", "B": "emulator-2"},
                                          "example.tennis")


if __name__ == "__main__":
    unittest.main()
