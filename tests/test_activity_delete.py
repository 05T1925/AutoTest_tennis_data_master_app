from contextlib import ExitStack
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import run_ios_expo_go_fixture_flow as runner
from scripts.activity_delete import require_activity_dialog, require_activity_row, FlowError
from scripts.verify_activity_state import ProbeFailure, require_same_activity


RUN = "012345abcdef"
TITLE = f"AutoTest private practice {RUN}"
ROW = f"\uf30e, {TITLE}, 12/25 12:43 · 0 个视频 · 无视频 · 未分析, 对打, 删除日记"
DELETE_ID = "profile.activity.delete"


def node(label, *children, identifier="", enabled="true", selected="false"):
    return {"attributes": {"accessibilityText": label, "resource-id": identifier,
                           "enabled": enabled, "selected": selected}, "children": list(children)}


def profile(*rows, run_id=RUN, selected="true"):
    return node("Expo Go", node("编辑资料"), node(f"Mobile A {run_id}"), node("\uf30e, 训练"),
                node("我的, tab, 5 of 5", selected=selected), *rows)


class DeleteGuardTest(unittest.TestCase):
    def setUp(self):
        self.button = node("删除日记", identifier=DELETE_ID)
        self.row = node(ROW, self.button)

    def test_write_steps_disable_tap_retries_and_match_literal_identifiers(self):
        save = runner.FLOWS["activity-save-detail"][0].read_text()
        confirm = (runner.ROOT / "maestro/ios-activity-confirm-delete.yaml").read_text()
        self.assertIn("id: '^activity[.]save$'", save)
        for flow in (save, confirm):
            self.assertIn("retryTapIfNoChange: false", flow)
            self.assertNotIn("retryTapIfNoChange: true", flow)

    def test_only_one_enabled_descendant_inside_the_run_row_is_eligible(self):
        require_activity_row(profile(self.row), RUN)
        for tree in (
            profile(node(ROW)), profile(node(ROW, identifier=DELETE_ID)),
            profile(node(ROW), node("different row", self.button)),
            profile(self.row, self.button), profile(self.row, node(ROW)),
            profile(node(ROW, node("删除日记", identifier="profileXactivityXdelete"))),
            profile(node(ROW, node("删除日记", identifier=DELETE_ID, enabled="false"))),
            profile(node(ROW.replace(RUN, RUN + "1"), self.button)),
            profile(self.row, run_id="000000000000"), profile(self.row, selected="false"),
            profile(self.row, node("Bottom Sheet")), profile(self.row, node("取消")),
        ):
            with self.subTest(tree=tree), self.assertRaises(FlowError):
                require_activity_row(tree, RUN)

    def test_alert_must_have_the_exact_text_and_unique_enabled_confirmation(self):
        title, body = node("删除日记"), node("删除后将无法恢复，确定要删除吗？")
        cancel, confirm = node("取消"), node("删除")
        alert = node("删除日记", title, body, cancel, confirm)
        require_activity_dialog(profile(self.row, alert), RUN)
        for tree in (profile(self.row, alert, confirm), profile(self.row, alert, alert),
                     profile(self.row, node("删除日记", title, body), cancel, confirm),
                     profile(self.row, alert, run_id="000000000000"), profile(alert)):
            with self.subTest(tree=tree), self.assertRaises(FlowError):
                require_activity_dialog(tree, RUN)
        for children in [(node("删除动态"), body, cancel, confirm), (title, cancel, confirm),
                         (title, body, confirm), (title, body, cancel, confirm, confirm),
                         (title, body, cancel, node("删除", enabled="false"))]:
            with self.subTest(children=children), self.assertRaises(FlowError):
                require_activity_dialog(profile(self.row, node("删除日记", *children)), RUN)

    def test_soft_delete_verifier_requires_previously_observed_id(self):
        with self.assertRaises(ProbeFailure):
            require_same_activity({"activity_id": "id", "status": "activity_soft_deleted"}, None)

    def test_save_proof_binds_ui_device_bundle_and_database(self):
        metadata = {"run_id": RUN, "schema": f"test_mobile_{RUN}", "device_id": "sim",
                    "app_id": "host.exp.Exponent", "product_commit": "commit", "api_origin": "origin",
                    "metro": {"bundle_sha256": "a" * 64, "project_root": "/app", "sdk_version": "54.0.0"}}
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "junit.xml").write_text('<testsuite tests="1" device="Alias - iOS - sim">'
                                              '<testcase file="maestro/ios-activity-save-detail.yaml" '
                                              'status="SUCCESS"/></testsuite>')
            receipt = {**metadata, "stage": "activity-save-detail", "status": "passed",
                       "junit": runner.artifact_reference(folder / "junit.xml"), "junit_summary": {"exit_code": 0}}
            (folder / "receipt.json").write_text(json.dumps(receipt))
            created = {"activity_id": "one", "run_id": RUN, "owner_user_id": "A"}
            (folder / "create-receipt.json").write_text(json.dumps(created))
            runner.check_save_proof(folder, metadata, created)
            for mismatch in [{"device_id": "sim2"}, {"metro": {**metadata["metro"], "bundle_sha256": "b" * 64}},
                             {"product_commit": "other"}, {"run_id": "other"}]:
                with self.assertRaises(runner.FlowError):
                    runner.check_save_proof(folder, {**metadata, **mismatch}, created)
            with self.assertRaises(runner.FlowError):
                runner.check_save_proof(folder, metadata, {**created, "activity_id": "two"})
            (folder / "junit.xml").unlink()
            with self.assertRaises(runner.FlowError):
                runner.check_save_proof(folder, metadata, created)

    def test_log_name_and_permissions_alone_do_not_admit_a_write(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory).resolve() / RUN / "fixture.log"
            log.parent.mkdir(mode=0o700)
            log.touch(mode=0o600)
            with self.assertRaises(FlowError):
                runner.activity_intent_path({"run_id": RUN, "fixture_log": str(log)}, "delete")

    def test_intent_survives_interruption_and_artifact_directory_changes(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runner, "fixture_lifecycle_directory") as lifecycle:
            root = Path(directory).resolve()
            log = root / RUN / "fixture.log"
            lifecycle.return_value = log.parent
            log.parent.mkdir(mode=0o700)
            log.touch(mode=0o600)
            fixture = {"fixture_log": str(log), "run_id": RUN}
            for action in ("save", "delete"):
                path = runner.activity_intent_path(fixture, action)
                runner.write_private(path, {"run_id": RUN, "first": True})
                with self.assertRaises(runner.FlowError):
                    runner.write_private(runner.activity_intent_path(fixture, action), {"first": False})
                self.assertTrue(json.loads(path.read_text())["first"])
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_existing_activity_including_soft_deleted_blocks_save(self):
        value = {"run_id": RUN, "schema": f"test_mobile_{RUN}", "database": "dedicated"}
        with patch.object(runner, "local_database", return_value=("dsn", "dedicated")), \
                patch.object(runner, "read_activity_state", return_value=([("id",)], 0)), \
                patch.object(runner, "write_private") as write:
            with self.assertRaisesRegex(FlowError, "already_recorded"):
                runner.check_empty_before_save(value, Path("artifacts"))
            write.assert_not_called()

    def test_arrival_or_original_intent_prevents_resaving_even_if_no_row_is_visible(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        fixture = {"run_id": RUN, "schema": f"test_mobile_{RUN}", "database": "dedicated"}
        with patch.object(runner, "local_database", return_value=("dsn", "dedicated")), \
                patch.object(runner, "read_activity_state", return_value=([], 0)), \
                patch.object(runner, "fixture_lifecycle_directory", return_value=root):
            for name in ("activity-arrivals.jsonl", "save-intent.json"):
                (root / name).touch()
                with self.subTest(name=name), self.assertRaisesRegex(FlowError, "read_only_recovery"):
                    runner.check_empty_before_save(fixture, root / "stage")
                self.assertFalse((root / "activity-save-intent.json").exists())
                (root / name).unlink()

    def test_delete_uses_two_observations_and_failed_confirmation_is_never_replayed(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory).resolve()
            log = root / RUN / "fixture.log"
            stack.enter_context(patch.object(runner, "fixture_lifecycle_directory", return_value=log.parent))
            log.parent.mkdir(mode=0o700)
            log.touch(mode=0o600)
            fixture = {"run_id": RUN, "api_origin": "http://127.0.0.1:18080", "fixture_log": str(log),
                       "accounts": {"A": {"phone": "synthetic"}}, "code": "fixture"}
            meta = {"device_id": "sim", "metro": {"bundle_sha256": "a" * 64}}
            active = {"activity_id": "one", "owner_user_id": "A", "status": "activity_exists_private"}
            deleted = {**active, "status": "activity_soft_deleted"}
            dialog = profile(self.row, node("删除日记", node("删除日记"), node("删除后将无法恢复，确定要删除吗？"),
                                            node("取消"), node("删除")))
            mocks = {name: stack.enter_context(patch.object(runner, name)) for name in (
                "check_save_proof", "capture_screenshot", "require_single_booted_simulator", "capture_hierarchy",
                "local_database", "verify_fixture_state", "verify_profile_activity", "request", "run_maestro")}
            mocks["local_database"].return_value = ("dsn", "db")
            mocks["request"].return_value = {"user": {"user_id": "A"}, "access_token": "secret"}
            mocks["verify_profile_activity"].return_value = {"detail_status": 200}
            mocks["verify_fixture_state"].side_effect = [active, active, deleted]
            mocks["capture_hierarchy"].side_effect = [(None, profile(self.row)), (None, dialog), (None, {})]
            intent = runner.activity_intent_path(fixture, "delete")

            def dispatch(flow, *_):
                if flow == runner.FLOWS["activity-delete"][0]:
                    self.assertFalse(intent.exists())
                    return {"status": "passed"}
                self.assertEqual(json.loads(intent.read_text())["activity_id"], "one")
                return {"status": "failed", "exit_code": 124}

            mocks["run_maestro"].side_effect = dispatch
            barrier = root / "barrier.json"
            env = {"ACTIVITY_RECOVERY_BARRIER": str(barrier), "ACTIVITY_RECOVERY_BARRIER_TIMEOUT": "0"}
            args = (fixture, root, "one", meta, env, root)
            self.assertEqual(runner.delete_activity(*args)["status"], "failed")
            self.assertFalse(barrier.exists())
            self.assertEqual(meta["junit_summary"]["exit_code"], 124)
            self.assertEqual(json.loads((root / "database-after.json").read_text()), deleted)
            self.assertEqual(mocks["verify_profile_activity"].call_args.args[-1], deleted)
            with self.assertRaisesRegex(FlowError, "already_attempted"):
                runner.delete_activity(*args)
            self.assertEqual(mocks["run_maestro"].call_count, 2)
