"""Read-only planning with local inventory and archive substitutes."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import single_plan as planner


DEVICE = "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"
OTHER = "BBBBBBBB-BBBB-BBBB-BBBB-BBBBBBBBBBBB"
RUN = "abcdef123456"


class SinglePlanTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.inventory = self.root / "inventory.json"
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("tool execution")))
        self.enterContext(patch("socket.socket", side_effect=AssertionError("network")))

    def inventory_for(self, *devices):
        entries = [{"udid": device, "state": "Booted"} for device in devices]
        self.inventory.write_text(json.dumps({"devices": {"iOS": entries}}))
        return self.inventory

    def test_feature_map_exposes_checks_and_evidence_for_every_case(self):
        for task, entry in planner.FEATURES.items():
            for key in ("sources", "preconditions", "expected", "required", "supporting"):
                self.assertTrue(entry[key], (task, key))

    def test_sender_and_fixture_recall_backend_even_with_no_simulator(self):
        for path in ("scripts/send_foreground_fixture_message.py", "adapters/tennis_backend/mobile_message_fixture.py"):
            result = planner.plan([path, "unmapped.ts"])
            self.assertIn(planner.DISPATCH, result["direct"])
            self.assertEqual(result["unmapped"], ["unmapped.ts"])
            self.assertNotIn("inventory", str(result["blocked"].get(planner.DISPATCH)))
            self.assertEqual(result["execution"], "not_run")

    def test_message_recovery_changes_select_offline_backend_and_device_checks(self):
        paths = ["scripts/artifact_index.py", "scripts/process_recovery.py", "scripts/recovery_message_adapter.py",
                 "scripts/recovery_message_evidence.py", "scripts/run_recovery_message.py"]
        with patch.dict(os.environ, {}, clear=True):
            result = planner.plan(paths)
        self.assertFalse(result["unmapped"])
        self.assertEqual(set(result["direct"]), {"message.recovery", planner.DISPATCH, planner.FOREGROUND})
        for selection in result["direct"].values():
            self.assertEqual(selection["changed"], sorted(paths))
        self.assertEqual(set(result["blocked"]), {planner.DISPATCH, planner.FOREGROUND})
        self.assertEqual(result["blocked"][planner.DISPATCH], ["dedicated test DSN"])
        self.assertIn("inventory:unobserved", result["blocked"][planner.FOREGROUND])
        self.assertEqual(result["execution"], "not_run")

    def test_recovery_test_changes_alone_only_request_offline_checks(self):
        paths = ["tests/test_recovery_message_adapter.py", "tests/test_process_recovery.py",
                 "tests/test_artifact_index.py", "tests/recovery_message/run_suite.py",
                 "tests/recovery_message/check_experiments.py", "tests/recovery/worker.py"]
        result = planner.plan(paths + ["tests/other.py"])
        self.assertEqual(result["unmapped"], ["tests/other.py"])
        self.assertEqual(set(result["direct"]), {"message.recovery"})
        self.assertEqual(result["direct"]["message.recovery"]["changed"], sorted(paths))
        self.assertFalse(result["blocked"])

    def test_read_state_requires_list_start_separate_from_open_chat(self):
        result = planner.plan(["app/app/(tabs)/messages.tsx", "app/app/chat/[id].tsx"])
        self.assertIn(planner.UNREAD, result["direct"])
        self.assertNotEqual(result["prerequisites"][planner.UNREAD], result["prerequisites"][planner.FOREGROUND])
        self.assertIn(planner.UNREAD, result["blocked"])
        self.assertNotIn(planner.ACTIVITY, result["direct"])
        self.assertIn(planner.ACTIVITY, planner.plan(["app/app/(tabs)/profile.tsx"])["direct"])
        self.assertIn(planner.ACTIVITY, planner.plan(["maestro/ios-activity-confirm-delete.yaml"])["direct"])

    def test_shared_login_and_collector_cover_different_targets(self):
        selection = planner.plan(["maestro/ios-message-list-ready.yaml", "scripts/run_single_experiment.py"])
        self.assertEqual(set(selection["direct"]), {planner.FOREGROUND, planner.UNREAD, "archive.inspect"})
        self.assertNotIn("archive.inspect", selection["blocked"])
        self.assertFalse(selection["unmapped"])

    def test_doctor_only_reads_saved_inventory_and_never_prints_configuration(self):
        with patch.dict(os.environ, {"TENNIS_MOBILE_TEST_DSN": "private-value"}):
            result = planner.doctor(inventory=self.inventory_for(DEVICE), device=DEVICE.lower())
        self.assertEqual(result["inventory"], "snapshot_match")
        self.assertNotIn("private-value", json.dumps(result))
        self.assertEqual(planner.doctor()["inventory"], "unobserved")
        for devices in ((), (OTHER,), (DEVICE, OTHER), (DEVICE, DEVICE), ("malformed",)):
            with self.subTest(devices=devices):
                result = planner.doctor(inventory=self.inventory_for(*devices), device=DEVICE)
                self.assertNotEqual(result["inventory"], "snapshot_match")
        self.inventory.write_text("{")
        self.assertEqual(planner.doctor(inventory=self.inventory, device=DEVICE)["inventory"], "invalid")

    def report(self, hashes):
        path = self.root / "manifest.json"
        path.write_text(json.dumps({"run_id": RUN, **hashes}))
        path.chmod(0o600)
        return {"status": "passed", "run_id": RUN, "device": DEVICE, "build_id": "a" * 64,
                "manifest_path": str(path), "cleanup": "passed", "next_action": "archive_only",
                "last_confirmed_stage": "message-b-receive", "attempts": [{"status": "failed"}],
                "files": {"manifest.json": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}}

    def test_resume_rechecks_legacy_and_attempt_sources_device_and_build(self):
        source = planner.ROOT / "scripts/run_manifest.py"
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        report = self.report({"source_hashes": {source.name: digest},
                              "confirmation_source_hashes": {source.name: "a" * 64},
                              "stages": [{"source_hashes": {"scripts/run_manifest.py": "b" * 64}}]})
        with patch.object(planner, "inspect_run", return_value=report) as inspect:
            result = planner.resume(RUN, root=self.root, inventory=self.inventory_for(OTHER), build_id="c" * 64)
        inspect.assert_called_once_with(RUN, root=self.root, manifest_path=None)
        self.assertEqual(result["archive_status"], "passed")
        self.assertEqual(result["sources"]["checked"], 3)
        self.assertEqual(len(result["sources"]["changed"]), 2)
        self.assertEqual(result["device"], "changed")
        self.assertEqual(result["build"], "changed")
        self.assertFalse(result["replay_allowed"])
        self.assertEqual(result["next_action"], "archive_only")
        self.assertEqual(result["attempts"], report["attempts"])

    def test_resume_manifest_substitution_and_untrusted_paths_not_verified(self):
        report = self.report({"source_hashes": {"../outside.py": "c" * 64}})
        with patch.object(planner, "inspect_run", return_value=report):
            self.assertEqual(planner.resume(RUN)["sources"]["status"], "unverified")
            Path(report["manifest_path"]).write_text("{}")
            result = planner.resume(RUN)
            self.assertEqual(result["sources"]["status"], "unverified")
            self.assertEqual(result["build"], "unobserved")
            self.assertFalse(result["replay_allowed"])

    def test_missing_real_archive_degrades_to_read_only_recovery(self):
        result = planner.resume(RUN, root=self.root)
        self.assertEqual(result["archive_status"], "incomplete")
        self.assertEqual(result["next_action"], "read_only_recovery")
        self.assertFalse(result["replay_allowed"])
        self.assertTrue(result["unknown_side_effects"])
        self.assertEqual(list(self.root.iterdir()), [])
