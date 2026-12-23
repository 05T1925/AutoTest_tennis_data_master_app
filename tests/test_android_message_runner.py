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

    def simulate_run(self, *, failing_stage=None, verifier="unique", platform="android",
                     background=False, cleanup="absent"):
        self.cleanup_calls = 0
        self.stages = []
        self.verification_calls = 0

        def flow(artifacts, stage, serial, env):
            self.stages.append((stage, serial))
            if stage == failing_stage:
                stage_dir = artifacts / stage
                stage_dir.mkdir(mode=0o700)
                role = "A" if serial == self.args.a else "B"
                record = {"stage": stage, "device_alias": role, "status": "failed",
                          "failure_code": "junit_not_successful", "exit_code": 0,
                          "duration_ms": 12, "junit": f"{stage}/junit.xml"}
                (stage_dir / "stage-result.json").write_text(json.dumps(record))
                raise runner.StageFailure(stage, record, "Simulated UI assertion failure")
            return {"stage": stage, "device_alias": "A" if serial == self.args.a else "B",
                    "status": "passed", "failure_code": None, "exit_code": 0,
                    "duration_ms": 10, "junit": f"{stage}/junit.xml"}

        def verify(command, **kwargs):
            if "check-cleanup" in command:
                self.assertEqual(self.stages, [])
                self.cleanup_calls += 1
                if cleanup == "residue":
                    return subprocess.CompletedProcess(command, 1, "", "fixture residue")
                prior_id = command[command.index("check-cleanup") + 1]
                runner.atomic_json(Path(command[command.index("--output") + 1]), {
                    "run_id": prior_id, "schema": f"test_mobile_{prior_id}",
                    "schema_absent": True, "fixture_files_absent": True,
                })
                return subprocess.CompletedProcess(command, 0, "", "")
            self.verification_calls += 1
            if verifier == "timeout":
                raise subprocess.TimeoutExpired(command, timeout=20)
            if verifier == "zero":
                return subprocess.CompletedProcess(command, 1, "", "Expected one persisted run message; found 0.")
            if verifier == "duplicate":
                return subprocess.CompletedProcess(command, 1, "", "Expected one persisted run message; found at least 2.")
            if verifier == "ownership":
                return subprocess.CompletedProcess(command, 1, "", "Active conversation members do not match A/B.")
            if verifier == "invalid":
                return subprocess.CompletedProcess(command, 0, "[]", "")
            receipt = {"run_id": self.fixture["run_id"], "count": 1,
                       "client_message_id": "app-user-a-test-conversation-test", "message_id": "message-test"}
            return subprocess.CompletedProcess(command, 0, json.dumps(receipt), "")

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
            if platform == "ios":
                with patch.object(runner, "matched_builds", return_value=("a" * 64, {"A": {}, "B": {}})):
                    runner.run_locked(self.args, {}, self.fixture, self.fixture_path.parent,
                                      {"A": self.args.a, "B": self.args.b}, "example.tennis",
                                      "http://127.0.0.1:18080", platform, background)
            else:
                runner.run(self.args, background)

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

    @staticmethod
    def success_junit(stage):
        return (f'<testsuites><testsuite name="Test Suite" tests="1" failures="0" errors="0" skipped="0">'
                f'<testcase id="{stage}" name="{stage}" file="maestro/message/{stage}.yaml" status="SUCCESS"/>'
                f'</testsuite></testsuites>')

    def test_successful_flow_accepts_one_matching_success_case(self):
        artifacts = self.root / "run-valid"
        artifacts.mkdir()

        def invoke(command, **kwargs):
            Path(command[command.index("--output") + 1]).write_text(self.success_junit("b-ready"))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(runner.subprocess, "run", side_effect=invoke):
            record = runner.run_flow(artifacts, "b-ready", self.args.b, {})
        self.assertEqual(record["status"], "passed")
        self.assertEqual(record["junit_summary"]["tests"], 1)

    def test_flow_rejects_suite_count_mismatch(self):
        artifacts = self.root / "run-count-mismatch"
        artifacts.mkdir()

        def invoke(command, **kwargs):
            Path(command[command.index("--output") + 1]).write_text(
                self.success_junit("b-ready").replace('tests="1"', 'tests="2"', 1)
            )
            return subprocess.CompletedProcess(command, 0)

        with patch.object(runner.subprocess, "run", side_effect=invoke):
            with self.assertRaises(runner.RunError):
                runner.run_flow(artifacts, "b-ready", self.args.b, {})
        record = json.loads((artifacts / "b-ready/stage-result.json").read_text())
        self.assertEqual(record["failure_code"], "junit_count_mismatch")

    def test_b_ready_failure_prevents_a_send_and_skips_remaining_stages(self):
        with self.assertRaises(runner.RunError):
            self.simulate_run(failing_stage="b-ready", verifier="unique")
        self.assertEqual(self.stages, [("b-ready", self.args.b)])
        self.assertEqual(self.verification_calls, 0)
        manifest = json.loads((self.root /
            "autotest/artifacts/maestro/android-message-012345abcdef/manifest.json").read_text())
        self.assertEqual([item["status"] for item in manifest["stage_results"]], ["failed", "skipped", "skipped"])

    def prepare_foreground_evidence(self, platform):
        prior_id = "abcdef012345"
        prior = self.root / "autotest/artifacts/maestro" / f"{platform}-message-{prior_id}"
        prior.mkdir(parents=True)
        origin = "http://127.0.0.1:18080" if platform == "ios" else "http://10.0.2.2:18080"
        fixture = {"run_id": prior_id, "schema": f"test_mobile_{prior_id}",
                   "database": self.fixture["database"],
                   "fixture_dir": str(self.root / f"tennis-mobile-{prior_id}-private")}
        record = runner.create_run_manifest(
            request_id="12345678-1234-5678-1234-567812345678", run_id=prior_id,
            platform=platform, task="two-account-message-foreground", app_id="example.tennis",
            api_origin=origin, product_commit="a" * 40, autotest_commit="b" * 40,
            build_id="a" * 64, build_source="synthetic:build", fixture=fixture,
            devices={}, flow_revision="b" * 40, owner="test-owner",
        )
        record["status"] = "passed"
        runner.write_manifest(prior / "manifest.json", record)
        runner.write_manifest(prior / "run.json", record)
        runner.atomic_json(prior / "result.json", {**fixture, "gate": "foreground", "verified": True,
            "platform": platform, "app_id": "example.tennis", "build_id": "a" * 64})
        self.args.foreground_evidence = prior
        return prior

    def test_both_platforms_recheck_prior_cleanup_before_background_ui(self):
        for platform in ("android", "ios"):
            with self.subTest(platform=platform):
                prior = self.prepare_foreground_evidence(platform)
                original = (prior / "result.json").read_bytes()
                self.simulate_run(platform=platform, background=True)
                self.assertEqual(self.cleanup_calls, 1)
                self.assertEqual(self.verification_calls, 1)
                self.assertEqual([stage for stage, _ in self.stages],
                                 ["b-ready", "b-background", "a-send", "b-restore"])
                self.assertEqual((prior / "result.json").read_bytes(), original)
                current = prior.with_name(f"{platform}-message-{self.fixture['run_id']}")
                result = json.loads((current / "result.json").read_text())
                self.assertEqual(result["gate"], "background")
                self.assertTrue((current / "prior-cleanup-recheck.json").is_file())

    def test_android_background_blocks_on_cleanup_residue_before_ui(self):
        prior = self.prepare_foreground_evidence("android")
        with self.assertRaisesRegex(runner.RunError, "cleanup is still present"):
            self.simulate_run(background=True, cleanup="residue")
        self.assertEqual(self.cleanup_calls, 1)
        self.assertEqual(self.verification_calls, 0)
        self.assertEqual(self.stages, [])
        manifest = json.loads((prior.with_name(f"android-message-{self.fixture['run_id']}") / "manifest.json").read_text())
        self.assertEqual(manifest["failure"]["stage"], "foreground_cleanup")
        self.assertEqual(manifest["send_outcome"], "not_attempted")

    def test_background_with_mismatched_prior_run_receipt_does_not_dispatch(self):
        prior = self.prepare_foreground_evidence("android")
        record = json.loads((prior / "run.json").read_text())
        record["run_id"] = self.fixture["run_id"]
        runner.write_manifest(prior / "run.json", record)
        with self.assertRaises(runner.RunError):
            self.simulate_run(background=True)
        self.assertEqual((self.stages, self.cleanup_calls, self.verification_calls), ([], 0, 0))

    def test_claimed_run_id_does_not_send_a_second_time(self):
        self.simulate_run()
        original = self.root / "autotest/artifacts/maestro/android-message-012345abcdef/result.json"
        initial = original.read_bytes()
        with self.assertRaisesRegex(runner.RunError, "already attempted"):
            self.simulate_run()
        self.assertEqual((self.stages, self.verification_calls), ([], 0))
        self.assertEqual(original.read_bytes(), initial)

    def test_background_restore_failure_keeps_one_send_and_one_business_status(self):
        prior = self.prepare_foreground_evidence("ios")
        with self.assertRaises(runner.StageFailure):
            self.simulate_run(platform="ios", background=True, failing_stage="b-restore", verifier="ownership")
        self.assertEqual([stage for stage, _ in self.stages].count("a-send"), 1)
        self.assertEqual(self.verification_calls, 1)
        current = prior.with_name(f"ios-message-{self.fixture['run_id']}")
        manifest = json.loads((current / "manifest.json").read_text())
        self.assertEqual(manifest["failure"]["stage"], "b-restore")
        self.assertEqual(manifest["diagnostics"]["business_verify"]["classification"], "ownership_mismatch")
        self.assertFalse((current / "result.json").exists())

    def test_invalid_verifier_payload_does_not_hide_send_failure(self):
        with self.assertRaises(runner.StageFailure):
            self.simulate_run(failing_stage="a-send", verifier="invalid")
        self.assertEqual([stage for stage, _ in self.stages].count("a-send"), 1)
        self.assertEqual(self.verification_calls, 1)
        artifacts = self.root / "autotest/artifacts/maestro/android-message-012345abcdef"
        manifest = json.loads((artifacts / "manifest.json").read_text())
        self.assertEqual(manifest["failure"]["stage"], "a-send")
        self.assertEqual(manifest["send_outcome"], "unknown")
        self.assertEqual(manifest["diagnostics"]["business_verify"]["classification"], "unavailable")

    def test_flow_accepts_maestro_2140_real_absolute_junit_path(self):
        artifacts = self.root / "run-absolute-junit"
        artifacts.mkdir()
        path = str((ROOT / "maestro/message/b-ready.yaml").resolve())
        xml = (f'<testsuites tests="1" failures="0" errors="0" skipped="0">'
               f'<testsuite tests="1" failures="0" errors="0" skipped="0">'
               f'<testcase file="{path}" status="SUCCESS"/>'
               f'</testsuite></testsuites>')

        def invoke(command, **kwargs):
            Path(command[command.index("--output") + 1]).write_text(xml)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(runner.subprocess, "run", side_effect=invoke):
            result = runner.run_flow(artifacts, "b-ready", self.args.b, {})
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["junit_summary"]["tests"], 1)
        self.assertEqual(result["maestro_log"], "b-ready/maestro.log")

    def test_flow_rejects_wrong_aggregate_count_when_maestro_exits_zero(self):
        artifacts = self.root / "run-aggregate-count"
        artifacts.mkdir()
        xml = ('<testsuites tests="2" failures="0" errors="0" skipped="0">'
               '<testsuite tests="1" failures="0" errors="0" skipped="0">'
               '<testcase file="maestro/message/b-ready.yaml" status="SUCCESS"/>'
               '</testsuite></testsuites>')

        def invoke(command, **kwargs):
            Path(command[command.index("--output") + 1]).write_text(xml)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(runner.subprocess, "run", side_effect=invoke):
            with self.assertRaises(runner.StageFailure):
                runner.run_flow(artifacts, "b-ready", self.args.b, {})
        stage = json.loads((artifacts / "b-ready/stage-result.json").read_text())
        self.assertEqual(stage["failure_code"], "junit_count_mismatch")

    def test_timed_out_maestro_stage_preserves_stage_failure_receipt(self):
        artifacts = self.root / "run-maestro-timeout"
        artifacts.mkdir()
        with patch.object(runner.subprocess, "run", side_effect=subprocess.TimeoutExpired("maestro", 180)):
            with self.assertRaises(runner.StageFailure):
                runner.run_flow(artifacts, "b-ready", self.args.b, {})
        stage = json.loads((artifacts / "b-ready/stage-result.json").read_text())
        self.assertEqual(stage["status"], "failed")
        self.assertEqual(stage["failure_code"], "maestro_timeout")
        self.assertEqual(stage["maestro_log"], "b-ready/maestro.log")

    def test_maestro_stage_budget_keeps_driver_startup_in_milliseconds(self):
        self.assertEqual(runner.maestro_stage_timeout_seconds({}), 420)
        self.assertEqual(runner.maestro_stage_timeout_seconds({
            "MAESTRO_DRIVER_STARTUP_TIMEOUT": "240000",
            "AUTOTEST_MAESTRO_STAGE_TIMEOUT_SECONDS": "300",
        }), 300)
        with self.assertRaises(runner.RunError):
            runner.maestro_stage_timeout_seconds({"MAESTRO_DRIVER_STARTUP_TIMEOUT": "240000",
                                                  "AUTOTEST_MAESTRO_STAGE_TIMEOUT_SECONDS": "260"})
        with self.assertRaises(runner.RunError):
            runner.maestro_stage_timeout_seconds({"AUTOTEST_MAESTRO_STAGE_TIMEOUT_SECONDS": "oops"})

    def test_flow_rejects_zero_case_junit_when_maestro_exits_zero(self):
        artifacts = self.root / "run-zero"
        artifacts.mkdir()
        xml = '''<testsuites><testsuite name="Test Suite" tests="0" failures="0" errors="0" skipped="0"/></testsuites>'''

        def invoke(command, **kwargs):
            report = Path(command[command.index("--output") + 1])
            report.write_text(xml)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(runner.subprocess, "run", side_effect=invoke):
            with self.assertRaises(runner.RunError):
                runner.run_flow(artifacts, "b-ready", self.args.b, {})
        record = json.loads((artifacts / "b-ready/stage-result.json").read_text())
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["failure_code"], "junit_zero_tests")

    def test_flow_rejects_missing_corrupt_wrong_flow_skipped_and_failed_junit(self):
        reports = [
            (None, "junit_missing"),
            ("<testsuites><broken></testsuites>", "junit_invalid_xml"),
            ('''<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0"><testcase file="maestro/message/a-send.yaml" status="SUCCESS"/></testsuite></testsuites>''', "junit_wrong_flow"),
            ('''<testsuites><testsuite tests="1" failures="0" errors="0" skipped="1"><testcase file="maestro/message/b-ready.yaml" status="SKIPPED"><skipped/></testcase></testsuite></testsuites>''', "junit_not_successful"),
            ('''<testsuites><testsuite tests="1" failures="1" errors="0" skipped="0"><testcase file="maestro/message/b-ready.yaml" status="FAILURE"><failure/></testcase></testsuite></testsuites>''', "junit_not_successful"),
        ]
        for index, (xml, reason) in enumerate(reports):
            with self.subTest(reason=reason):
                artifacts = self.root / f"run-invalid-{index}"
                artifacts.mkdir()

                def invoke(command, **kwargs):
                    if xml is not None:
                        Path(command[command.index("--output") + 1]).write_text(xml)
                    return subprocess.CompletedProcess(command, 0)

                with patch.object(runner.subprocess, "run", side_effect=invoke):
                    with self.assertRaises(runner.RunError):
                        runner.run_flow(artifacts, "b-ready", self.args.b, {})
                record = json.loads((artifacts / "b-ready/stage-result.json").read_text())
                self.assertEqual(record["failure_code"], reason)

    def test_nonzero_maestro_exit_is_failed_even_with_success_report(self):
        artifacts = self.root / "run-nonzero"
        artifacts.mkdir()
        xml = '''<testsuites><testsuite name="Test Suite" tests="1" failures="0" errors="0" skipped="0"><testcase name="B opens the empty conversation" file="maestro/message/b-ready.yaml" status="SUCCESS"/></testsuite></testsuites>'''

        def invoke(command, **kwargs):
            Path(command[command.index("--output") + 1]).write_text(xml)
            return subprocess.CompletedProcess(command, 7)

        with patch.object(runner.subprocess, "run", side_effect=invoke):
            with self.assertRaises(runner.RunError):
                runner.run_flow(artifacts, "b-ready", self.args.b, {})
        record = json.loads((artifacts / "b-ready/stage-result.json").read_text())
        self.assertEqual(record["exit_code"], 7)
        self.assertEqual(record["failure_code"], "maestro_nonzero_exit")

    def test_failed_a_send_still_runs_one_read_only_verification(self):
        with self.assertRaises(runner.RunError):
            self.simulate_run(failing_stage="a-send", verifier="unique")
        self.assertEqual(self.stages, [("b-ready", self.args.b), ("a-send", self.args.a)])
        self.assertEqual(self.verification_calls, 1)
        artifacts = self.root / "autotest/artifacts/maestro/android-message-012345abcdef"
        manifest = json.loads((artifacts / "manifest.json").read_text())
        self.assertEqual(manifest["failure"]["stage"], "a-send")
        self.assertEqual(manifest["diagnostics"]["business_verify"]["classification"], "unique_message")
        self.assertFalse((artifacts / "result.json").exists())

    def test_b_receive_timeout_verifies_zero_and_keeps_ui_failure(self):
        with self.assertRaises(runner.RunError):
            self.simulate_run(failing_stage="b-receive", verifier="zero")
        self.assertEqual(self.verification_calls, 1)
        artifacts = self.root / "autotest/artifacts/maestro/android-message-012345abcdef"
        manifest = json.loads((artifacts / "manifest.json").read_text())
        self.assertEqual(manifest["failure"]["stage"], "b-receive")
        self.assertEqual(manifest["diagnostics"]["business_verify"]["classification"], "zero_messages")
        self.assertFalse((artifacts / "result.json").exists())

    def test_duplicate_verifier_is_recorded_without_retry(self):
        with self.assertRaises(runner.RunError):
            self.simulate_run(failing_stage="a-send", verifier="duplicate")
        self.assertEqual(self.verification_calls, 1)
        artifacts = self.root / "autotest/artifacts/maestro/android-message-012345abcdef"
        manifest = json.loads((artifacts / "manifest.json").read_text())
        self.assertEqual(manifest["diagnostics"]["business_verify"]["classification"], "duplicate_messages")

    def test_timed_out_verifier_is_recorded_without_retry(self):
        with self.assertRaises(runner.RunError):
            self.simulate_run(failing_stage="a-send", verifier="timeout")
        self.assertEqual(self.verification_calls, 1)
        artifacts = self.root / "autotest/artifacts/maestro/android-message-012345abcdef"
        manifest = json.loads((artifacts / "manifest.json").read_text())
        self.assertEqual(manifest["diagnostics"]["business_verify"]["classification"], "unavailable")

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
        runner.atomic_json(evidence / "result.json", record)
        runner.atomic_json(evidence / "manifest.json", {"status": "passed",
            "fixture": {"run_id": self.fixture["run_id"]}})
        with self.assertRaises(runner.RunError):
            runner.foreground_gate(evidence, self.fixture["run_id"])
        record["run_id"] = "abcdef012345"
        runner.atomic_json(evidence / "result.json", record)
        runner.atomic_json(evidence / "manifest.json", {"status": "passed",
            "fixture": {"run_id": "abcdef012345"}})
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
