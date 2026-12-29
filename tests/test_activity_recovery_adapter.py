import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.activity_recovery_evidence import (
    ActivityRecoveryError, evaluate_activity, inspect_activity_recovery, read_arrivals, recover_activity,
)
from scripts.inspect_single_run import ACTIVITY


RUN = "abcdef123456"
SCHEMA = "test_mobile_" + RUN
OWNER = "11111111-1111-1111-1111-111111111111"
ACTIVITY_ID = "22222222-2222-2222-2222-222222222222"
DEVICE = "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"
BUILD = "a" * 64


def write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = value if isinstance(value, bytes) else value.encode() if isinstance(value, str) else json.dumps(value).encode()
    path.write_bytes(raw)
    path.chmod(0o600)


def manifest(status="passed"):
    return {
        "manifest_version": 1, "request_id": "33333333-3333-3333-3333-333333333333",
        "run_id": RUN, "task": ACTIVITY, "platform": "ios", "flow_revision": "working-tree",
        "owner": "fixed_cli", "app_id": "host.exp.Exponent", "api_origin": "http://127.0.0.1:18080",
        "product_commit": "b" * 40, "autotest_commit": "c" * 40, "build_id": BUILD,
        "build_source": "local:expo-go", "status": status,
        "fixture": {"run_id": RUN, "schema": SCHEMA, "database": "tennis_mobile_e2e_test",
                    "accounts": {"A": OWNER, "B": "44444444-4444-4444-4444-444444444444"}},
        "devices": {"A": {"device": DEVICE, "alias": "Test", "app_id": "host.exp.Exponent"}},
        "activity_recovery": {
            "version": 1, "replay_allowed": False, "expected_business_writes": 2,
            "title": f"AutoTest private practice {RUN}", "owner_user_id": OWNER,
            "arrivals": "activity-arrivals.jsonl",
            "actions": {"save": {"intent": "save-intent.json", "operation": "create"},
                        "delete": {"intent": "delete-intent.json", "operation": "delete"}},
        },
        "creation": {"activity_id": ACTIVITY_ID, "owner_user_id": OWNER},
    }


def arrival_events(delete_count=1, delete_response=True, *, activity_id=ACTIVITY_ID):
    create_id = "arrival-create"
    events = [
        {"run_id": RUN, "stage": "activity_arrival", "kind": "activity_arrival",
         "operation": "create", "method": "POST", "endpoint": "/api/v1/tennis-activities",
         "arrival_id": create_id, "request_id": "save-request", "activity_id": None},
        {"run_id": RUN, "stage": "activity_response", "kind": "activity_response",
         "operation": "create", "method": "POST", "endpoint": "/api/v1/tennis-activities",
         "arrival_id": create_id, "http_status": 201, "activity_id": activity_id},
    ]
    for index in range(delete_count):
        arrival_id = f"arrival-delete-{index}"
        events.append({"run_id": RUN, "stage": "activity_arrival", "kind": "activity_arrival",
                       "operation": "delete", "method": "DELETE",
                       "endpoint": f"/api/v1/tennis-activities/{activity_id}", "arrival_id": arrival_id,
                       "request_id": f"delete-request-{index}", "activity_id": activity_id})
        if delete_response or index:
            events.append({"run_id": RUN, "stage": "activity_response", "kind": "activity_response",
                           "operation": "delete", "method": "DELETE",
                           "endpoint": f"/api/v1/tennis-activities/{activity_id}", "arrival_id": arrival_id,
                           "http_status": 200, "activity_id": activity_id})
    return events


class ActivityRecoveryEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.tmp).resolve()
        write(self.root / "manifest.json", manifest())
        title = f"AutoTest private practice {RUN}"
        common = {"run_id": RUN, "schema": SCHEMA, "owner_user_id": OWNER,
                  "request_id": "save-request", "device_id": DEVICE, "app_id": "host.exp.Exponent",
                  "bundle_sha256": BUILD, "replay_allowed": False, "outcome": "unknown"}
        write(self.root / "save-intent.json", {**common, "action": "create", "activity_id": None, "title": title})
        save_raw = (self.root / "save-intent.json").read_bytes()
        write(self.root / "save-binding.json", {"run_id": RUN, "schema": SCHEMA, "owner_user_id": OWNER,
                                                "activity_id": ACTIVITY_ID, "request_id": "save-request",
                                                "intent_sha256": hashlib.sha256(save_raw).hexdigest(),
                                                "database_read_only": True, "status": "activity_exists_private"})
        write(self.root / "delete-intent.json", {**common, "action": "delete", "activity_id": ACTIVITY_ID,
                                                  "request_id": "delete-request"})
        write(self.root / "activity-arrivals.jsonl",
              "".join(json.dumps(item) + "\n" for item in arrival_events()))
        raw = (self.root / "activity-arrivals.jsonl").read_bytes()
        write(self.root / "cleanup.json", {"run_id": RUN, "schema": SCHEMA, "schema_absent": True,
                                            "fixture_files_absent": True, "activity_create_count": 1,
                                            "activity_delete_count": 1,
                                            "activity_arrivals_sha256": hashlib.sha256(raw).hexdigest()})

    def inspect_stub(self):
        return {"status": "passed", "ui": "passed", "api": "passed", "database": "passed", "cleanup": "passed"}

    def test_complete_contract_requires_two_unique_arrivals_and_is_passed(self):
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["write_count"], 2)
        self.assertFalse(result["replay_allowed"])
        self.assertEqual(read_arrivals(self.root, result["identity"])["delete_count"], 1)

    def test_historical_database_read_only_receipt_is_valid_lookup(self):
        lookup = {
            "run_id": RUN, "schema": SCHEMA, "owner_user_id": OWNER,
            "activity_id": ACTIVITY_ID, "database_read_only": True,
            "status": "activity_soft_deleted", "count": 1,
            "deleted_at": "2026-12-28T00:00:00Z", "video_count": 0,
        }
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root, lookup=lookup)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["lookup"], {"read_only": True, "status": "activity_soft_deleted"})

    def test_duplicate_delete_fails_even_when_every_response_is_200(self):
        write(self.root / "activity-arrivals.jsonl",
              "".join(json.dumps(item) + "\n" for item in arrival_events(delete_count=2)))
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root)
        self.assertEqual(result["status"], "failed")
        self.assertIn("duplicate Activity business arrival", result["errors"])

    def test_successful_ui_cannot_mask_mismatched_arrivals(self):
        for index, changes in ((1, {"activity_id": None}), (2, {"activity_id": "another-object"}),
                               (2, {"endpoint": "/api/v1/tennis-activities/another-object"}),
                               (3, {"operation": "create"}), (3, {"method": "POST"})):
            with self.subTest(index=index, changes=changes):
                events = arrival_events()
                events[index].update(changes)
                raw = "".join(json.dumps(item) + "\n" for item in events).encode()
                write(self.root / "activity-arrivals.jsonl", raw)
                cleanup = json.loads((self.root / "cleanup.json").read_text())
                cleanup["activity_arrivals_sha256"] = hashlib.sha256(raw).hexdigest()
                write(self.root / "cleanup.json", cleanup)
                with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
                    self.assertNotEqual(evaluate_activity(self.root)["status"], "passed")

    def test_missing_save_binding_blocks_success(self):
        (self.root / "save-binding.json").unlink()
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root)
        self.assertEqual(result["status"], "evidence_incomplete")
        self.assertIn("save-binding.json", result["missing"])

    def test_save_binding_cannot_borrow_another_request(self):
        path = self.root / "save-binding.json"
        write(path, {**json.loads(path.read_text()), "request_id": "foreign"})
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root)
        self.assertEqual(result["status"], "failed")
        self.assertIn("save binding mismatch", result["errors"])

    def test_altered_earlier_receipt_blocks_inspection_and_append(self):
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            recover_activity(self.root)
            recover_activity(self.root)
            first = self.root / ".activity-recovery/000001.json"
            write(first, {**json.loads(first.read_text()), "write_count": 3})
            for operation in (inspect_activity_recovery, recover_activity):
                with self.assertRaisesRegex(ActivityRecoveryError, "chain"):
                    operation(self.root)
            self.assertFalse((self.root / ".activity-recovery/000003.json").exists())

    def test_response_lost_after_delete_arrival_stays_incomplete_and_recovery_never_replays(self):
        write(self.root / "manifest.json", manifest("running"))
        write(self.root / "activity-arrivals.jsonl",
              "".join(json.dumps(item) + "\n" for item in arrival_events(delete_response=False)))
        raw = (self.root / "activity-arrivals.jsonl").read_bytes()
        write(self.root / "cleanup.json", {"run_id": RUN, "schema": SCHEMA, "schema_absent": True,
                                            "fixture_files_absent": True, "activity_create_count": 1,
                                            "activity_delete_count": 1,
                                            "activity_arrivals_sha256": hashlib.sha256(raw).hexdigest()})
        lookup = {"read_only": True, "run_id": RUN, "schema": SCHEMA, "owner_user_id": OWNER,
                  "activity_id": ACTIVITY_ID, "database_transaction": "read_only",
                  "status": "activity_soft_deleted", "detail_status": 404,
                  "training_matches": 0, "deleted_at": "2026-12-28T00:00:00Z"}
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value={
            "status": "incomplete", "ui": "passed", "api": "unknown", "database": "unknown", "cleanup": "passed"}):
            first = recover_activity(self.root, lookup=lookup)
            second = inspect_activity_recovery(self.root, lookup=lookup)
        self.assertEqual(first["status"], "evidence_incomplete")
        self.assertEqual(second["status"], "evidence_incomplete")
        self.assertFalse(first["replay_allowed"])
        self.assertFalse((self.root / "activity-delete.json").exists())

    def test_wrong_owner_and_activity_id_are_rejected(self):
        write(self.root / "delete-intent.json", {"run_id": RUN, "schema": SCHEMA, "owner_user_id": "bad",
                                                  "request_id": "delete-request", "device_id": DEVICE,
                                                  "app_id": "host.exp.Exponent", "bundle_sha256": BUILD,
                                                  "replay_allowed": False, "outcome": "unknown", "action": "delete",
                                                  "activity_id": ACTIVITY_ID})
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root)
        self.assertEqual(result["status"], "failed")
        self.assertIn("delete intent owner mismatch", result["errors"])

    def test_v1_intent_binds_manifest_request_and_attempt_separately(self):
        value = json.loads((self.root / "save-intent.json").read_text())
        value.update(contract_version=1, attempt_id="44444444-4444-4444-4444-444444444444")
        write(self.root / "save-intent.json", value)
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root)
        self.assertEqual(result["status"], "failed")
        self.assertIn("save intent request ID mismatch", result["errors"])

    def test_legacy_manifest_owner_object_is_read_only_compatible(self):
        value = manifest()
        value["activity_recovery"]["owner_user_id"] = {"user_id": OWNER, "phone": "redacted"}
        write(self.root / "manifest.json", value)
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            result = evaluate_activity(self.root)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["identity"]["owner_user_id"], OWNER)

    def test_recovery_receipts_are_sequential_and_original_manifest_is_unchanged(self):
        with patch("scripts.activity_recovery_evidence.inspect_run", return_value=self.inspect_stub()):
            first = recover_activity(self.root)
            second = recover_activity(self.root)
        self.assertEqual((first["status"], second["status"]), ("passed", "passed"))
        self.assertEqual((first["recovery_count"], second["recovery_count"]), (1, 2))
        self.assertEqual(len(list((self.root / ".activity-recovery").glob("*.json"))), 2)
