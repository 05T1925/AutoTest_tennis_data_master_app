"""Synthetic, offline iOS evidence. No fixture, network or Simulator access."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import activity_recovery_supervisor as supervisor
from scripts.activity_recovery_evidence import inspect_activity_recovery
from scripts.inspect_single_run import inspect_run, validate_unread_ui
from scripts.run_manifest import ManifestError, create_run_manifest
from scripts.run_single_experiment import RunRecorder
from scripts.send_foreground_fixture_message import SendError
from scripts.single_plan import resume
from tests.test_activity_recovery_adapter import arrival_events


RUN = "abcdef123456"
IDENTITY = {"run_id": RUN, "schema": f"test_mobile_{RUN}"}
ORIGIN = "http://127.0.0.1:18080"
DEVICE = "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"
CONVERSATION = "11111111-1111-1111-1111-111111111111"
SENDER = "22222222-2222-2222-2222-222222222222"
OBJECT = "33333333-3333-3333-3333-333333333333"
RECIPIENT = "44444444-4444-4444-4444-444444444444"
CLEANUP_SCOPE = "f" * 64
ARRIVAL = json.dumps({"run_id": RUN, "conversation_id": CONVERSATION, "stage": "message_post"}) + "\n"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
METRO = {"bundle_bytes": 100, "bundle_sha256": "d" * 64, "manifest_sha256": "e" * 64,
         "project_root": "/synthetic/app", "sdk_version": "54.0.0"}


def node(label, *children, **attrs):
    return {"attributes": {"accessibilityText": label, "enabled": True, **attrs}, "children": list(children)}


def write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not isinstance(value, bytes):
        value = (value if isinstance(value, str) else json.dumps(value)).encode()
    path.write_bytes(value)
    path.chmod(0o600)


class InspectSingleRunTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run = self.root / "archive"

    def start(self, task, role):
        device = {"run_id": RUN, "device": DEVICE, "alias": "Test", "app_id": "host.exp.Exponent",
                  "runtime": "com.apple.CoreSimulator.SimRuntime.iOS-27-0", "version": "54.0.7"}
        self.manifest = create_run_manifest(
            request_id="12345678-1234-5678-1234-567812345678", run_id=RUN, platform="ios", task=task,
            app_id="host.exp.Exponent", api_origin=ORIGIN, product_commit="a" * 40, autotest_commit="b" * 40,
            build_id=METRO["bundle_sha256"], build_source="local:expo-go-54.0.7",
            fixture={**IDENTITY, "database": "tennis_mobile_e2e_test", "api_origin": ORIGIN},
            devices={role: device}, flow_revision="working-tree", owner="fixed_cli")
        hashes = {name: "c" * 64 for name in ("run_ios_expo_go_fixture_flow.py", "activity_delete.py",
                  "verify_foreground_fixture_message.py", "send_foreground_fixture_message.py")}
        self.manifest.update(status="passed", stages=[], metro=METRO, source_hashes=hashes)
        self.evidence = self.manifest["evidence"]
        self.evidence["cleanup"] = "cleanup.json"
        write(self.run / "cleanup.json", {**IDENTITY, "schema_absent": True, "fixture_files_absent": True})

    def stage(self, stage, *, passed=True, prompt_only=False, reused=False, **extras):
        index = len(self.manifest["stages"])
        folder = self.run / f"{RUN}-{stage}.{index}"
        flow = f"maestro/ios-{stage}.yaml"
        if stage == "message-b-receive":
            flow = "maestro/message/b-receive.yaml"
        if stage == "activity-delete" and not prompt_only:
            flow = "maestro/ios-activity-confirm-delete.yaml"
        self.manifest["source_hashes"][Path(flow).name] = "c" * 64
        junit = (folder / "prompt" if prompt_only else folder) / "junit.xml"
        status = "SUCCESS" if passed else "ERROR"
        failure = "" if passed else "<failure>synthetic</failure>"
        write(junit, f'<testsuite tests="1" failures="{int(not passed)}" device="Test - iOS 27.0 - {DEVICE}">'
                     f'<testcase file="{flow}" status="{status}">{failure}</testcase></testsuite>')
        summary = {"tests": 1, "failures": int(not passed), "errors": 0, "skipped": 0,
                   "exit_code": int(not passed), "status": "passed" if passed else "failed"}
        item = {"stage": stage, "junit": str(folder / "junit.xml"), "status": summary["status"], **extras}
        if prompt_only:
            write(junit.with_name("summary.json"), summary)
            item.update(status="failed", reason="wrong_activity_dialog")
        else:
            item["junit_summary"] = summary
        write(folder / "receipt.json", {**IDENTITY, **item, "device_id": DEVICE, "device_alias": "Test",
                                         "app_id": "host.exp.Exponent", "api_origin": ORIGIN,
                                         "product_commit": "a" * 40, "autotest_commit": "b" * 40, "metro": METRO})
        if not reused:
            self.manifest["stages"].append(item)
            self.evidence["junit"].append(str(junit.relative_to(self.run)))
        return folder

    def observation(self, path, tree):
        for suffix, key, content in ((".json", "page_trees", tree), (".png", "screenshots", PNG)):
            target = path.with_suffix(suffix)
            write(target, content)
            self.evidence[key].append(str(target.relative_to(self.run)))

    def message(self):
        self.start("message.ios.single.foreground", "B")
        self.manifest.update(initial_rows=0, message_id=OBJECT, send_attempts=1)
        self.manifest["fixture"]["conversation_id"] = CONVERSATION
        self.manifest["devices"]["B"].update(conversation_id=CONVERSATION, api_origin=ORIGIN, metro=METRO)
        self.stage("message-b-ready")
        self.receiver = self.stage("message-b-receive")
        image = self.receiver / "debug/Receive/takeScreenshot/b-chat-received.png"
        write(image, PNG)
        self.evidence["receiver_screenshot"] = str(image.relative_to(self.run))
        self.evidence["screenshots"].append(self.evidence["receiver_screenshot"])
        self.evidence.update(fixture_log="fixture-server.log", intent="intent.json", api="send.json",
                             recovery="recovery.json", verify="database-after-recovery.json")
        write(self.run / "fixture-server.log", f"Preparing run_id={RUN} schema=test_mobile_{RUN}\n"
              f"Seeded run_id={RUN}; port=18080\nTeardown verified: run_id={RUN} schema=test_mobile_{RUN} absent\n")
        body = f"ios-foreground-{RUN}"
        chat = [node(f"Mobile A {RUN}"), node("搜索聊天记录"), node("输入消息"), node("发送消息")]
        self.observation(self.run / "empty", node("", *chat, node("开始和 TA 聊聊网球吧。")))
        self.observation(self.run / "foreground", node("", *chat, node(body, node(body))))
        message = {**IDENTITY, "conversation_id": CONVERSATION, "sender_user_id": SENDER,
                   "client_message_id": f"autotest-ios-foreground-{RUN}"}
        api = {**message, "api_origin": ORIGIN, "message_text": body}
        write(self.run / "intent.json", {**api, "kind": "ios_single_simulator_foreground_message_intent",
                                         "send_attempts": 1, "send_outcome": "unknown"})
        found = {"http_status": 200, "found": True, "message_id": OBJECT}
        result = {**api, "business_result": "message_present_once", "message_id": OBJECT}
        write(self.run / "send.json", {**result, "http_status": 201, "http_result": "confirmed_success",
              "overall": "passed", "response_validation": "matched", "send_attempts": 1,
              "intent": str(self.run / "intent.json"), "by_client_id": {"post_write": found,
                  "preflight": {"http_status": 200, "found": False}}})
        write(self.run / "recovery.json", {**result, "http_result": "response_unknown", "intent": "recovery_only",
              "send_attempts": 0, "by_client_id": {"recovery": found}})
        write(self.run / self.evidence["verify"], {**message, "count": 1, "message_id": OBJECT,
              "deleted_at": None, "message_id_checked": True, "text_content": body,
              "status": "message_present_once", "database_transaction": "read_only"})

    def activity(self, *, new=False):
        self.start("activity.profile.review", "A")
        self.manifest["devices"]["A"]["activity_id"] = OBJECT
        title = f"AutoTest private practice {RUN}"
        identity = {**IDENTITY, "title": title, "owner_user_id": SENDER, "activity_id": OBJECT}
        before = {**identity, "status": "activity_exists_private", "database_read_only": True, "video_count": 0}
        after = {**before, "status": "activity_soft_deleted"}
        api = {**identity, "status": before["status"], "detail_status": 200, "profile_status": 200, "training_matches": 1}
        if new:
            self.stage("activity-prepare")
        saved = self.stage("activity-save-detail", reused=not new)
        write(saved / "create-receipt.json", before)
        if new:
            write(self.run / "save-intent.json", {**IDENTITY, "title": title, "stage_dir": str(saved), "outcome": "unknown"})
        else:
            self.manifest.update(reused_save=str(saved), save_dispatches_this_review=0)
        self.manifest.update(creation=before, confirm_dispatches=1)
        self.stage("activity-open-profile", passed=False)
        self.stage("activity-profile-login")
        self.stage("activity-open-training")
        self.prompt = self.stage("activity-delete", activity_id=OBJECT, prompt_only=True)
        self.confirm = self.stage("activity-delete", activity_id=OBJECT, open_prompt=str(self.prompt))
        profile = [node("编辑资料"), node(f"Mobile A {RUN}"), node("我的, tab, 5 of 5", selected=True), node("\uf30e, 训练")]
        row = node(f"\uf30e, {title}, 10 分钟 · 0 个视频 · 无视频 · 未分析, 对打, 删除日记",
                   node("删除日记", **{"resource-id": "profile.activity.delete"}))
        alert = node("删除日记", node("删除日记"), node("删除后将无法恢复，确定要删除吗？"), node("取消"), node("删除"))
        self.observation(self.prompt / "row", node("", *profile, row))
        for folder in (self.prompt, self.confirm):
            self.observation(folder / "dialog", node("", *profile, row, alert))
            write(folder / "database-before.json", before)
            write(folder / "api-before.json", api)
        self.observation(self.confirm / "after", node("", *profile))
        write(self.confirm / "api-at-dialog.json", api)
        write(self.confirm / "api-after.json", {**api, "detail_status": 404, "training_matches": 0, "status": after["status"]})
        write(self.confirm / "database-after.json", after)
        write(self.run / "verified-by-id.json", {**after, "count": 1, "deleted_at": "2025-01-01T10:00:00Z"})
        lifetime = self.run if new else self.root / RUN
        self.evidence.update(verify="verified-by-id.json", api=f"{self.confirm.name}/api-after.json",
                             delete_intent=str(lifetime / "activity-delete-intent.json"), fixture_log=str(lifetime / "fixture.log"))
        write(lifetime / "activity-delete-intent.json", {**before, "device_id": DEVICE, "stage_dir": str(self.confirm),
              "bundle_sha256": METRO["bundle_sha256"], "outcome": "unknown"})
        if new:
            self.seal()
        else:
            write(lifetime / "fixture.log", "\n".join(json.dumps({**self.manifest["fixture"], "stage": stage})
                  for stage in ("prepared", "seeded", "serving", "teardown_verified")))

    def inspect(self):
        write(self.run / "manifest.json", self.manifest)
        return inspect_run(RUN, root=self.root)

    def seal(self):
        self.manifest["single_run_version"] = 1
        self.manifest["fixture"]["accounts"] = {"A": SENDER, "B": RECIPIENT}
        self.evidence["fixture_log"] = "fixture.log"
        lifecycle = [{**self.manifest["fixture"], "stage": stage} for stage in ("prepared", "seeded", "serving")]
        lifecycle[1]["foreground_message"] = {"protocol": "fixture_intent_v1", "fixture_log": str(self.root / RUN / "fixture.log"),
            "sender_user_id": SENDER, "recipient_user_id": RECIPIENT, "conversation_id": CONVERSATION}
        write(self.run / "fixture.log", "\n".join(json.dumps(item) for item in lifecycle))
        for i, stage in enumerate(self.manifest["stages"]):
            path = Path(stage["junit"]).with_name("receipt.json")
            attempt = {"attempt_id": f"attempt-{i}", "source_hashes": self.manifest["source_hashes"].copy()}
            stage.update(**attempt, receipt=str(path.relative_to(self.run)))
            write(path, {**json.loads(path.read_text()), **attempt, "request_id": self.manifest["request_id"]})
        self.evidence["files"] = {str(path.relative_to(self.run)): {"source": str(path), "size": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in self.run.rglob("*")
                if path.is_file() and path.name != "manifest.json"}

    def unread(self):
        self.message()
        self.manifest["task"] = "message.ios.single.unread"
        self.manifest["stages"] = []
        self.evidence["junit"] = []
        self.evidence.pop("receiver_screenshot")
        self.evidence["screenshots"] = []
        self.evidence["page_trees"] = []
        self.evidence["verify"] = "database.json"
        (self.run / "database-after-recovery.json").rename(self.run / "database.json")
        send = json.loads((self.run / "send.json").read_text())
        dispatch = {key: send[key] for key in ("run_id", "schema", "conversation_id", "sender_user_id", "api_origin",
                    "message_text", "client_message_id", "message_id", "http_result", "http_status", "send_attempts",
                    "response_validation")}
        dispatch["kind"] = "ios_single_simulator_foreground_message_dispatch"
        write(self.run / "dispatch.json", dispatch)
        write(self.run / "message-posts.jsonl", ARRIVAL)
        write(self.run / "send.json", {**send, "original_dispatch": dispatch})
        stages = ("message-list-ready", "message-list-unread", "message-chat-read", "message-list-return", "message-chat-reenter")
        for index, (stage, state) in enumerate(zip(stages, ("baseline", "unread", "read", "returned", "reentered"))):
            folder = self.stage(stage)
            if index in (2, 4):
                tree = json.loads((self.run / "foreground.json").read_text())
            else:
                tree = node("", node("搜索聊天"), node(f"打开与Mobile A {RUN}的聊天，长按管理置顶、静音和隐藏"))
            if index == 0:
                write(self.run / "before-send.json", tree)
                self.evidence["page_trees"].append("before-send.json")
            self.observation(folder / "hierarchy", tree)
            screenshot = folder / "debug/synthetic/takeScreenshot" / (stage + ".png")
            write(screenshot, PNG)
            self.evidence["screenshots"].append(str(screenshot.relative_to(self.run)))
            receipt = {**IDENTITY, "stage": state, "status": "passed", "database_transaction": "read_only",
                       "sender_user_id": SENDER, "recipient_user_id": RECIPIENT, "conversation_id": CONVERSATION,
                       "database": self.manifest["fixture"]["database"], "sampled_at_ns": index+1, "attempts": 1,
                       "count": int(index > 0), "message_id": OBJECT if index else None, "message_seq": 1 if index else None,
                       "client_message_id": send["client_message_id"] if index else None, "deleted_at": None,
                       "text_content": send["message_text"] if index else None, "message_status": "sent" if index else None,
                       "last_read_message_id": OBJECT if index >= 2 else None,
                       "last_read_message_seq": int(index >= 2), "unread_count": int(index == 1)}
            write(self.run / f"read-{state}.json", receipt)
        self.seal()

    def test_complete_recovery_idempotent_and_original_http_preserved(self):
        self.message()
        result = self.inspect()
        self.assertEqual(result["status"], "passed", result.get("errors"))
        self.assertEqual(result["original_http"], 201)
        self.assertEqual(result["cleanup"], "passed")
        self.assertEqual(result["files"]["send.json"]["integrity"], "observed_only")
        self.assertEqual(result, inspect_run(RUN, root=self.root))
        (self.run / "send.json").unlink()
        result = inspect_run(RUN, root=self.root)
        self.assertEqual(result["original_http"], "unknown")
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["recovery"], "passed")

    def test_api_receipt_survives_failed_database_verifier_and_corrupt_recovery(self):
        self.message()
        write(self.run / self.evidence["verify"], "{")
        write(self.run / self.evidence["recovery"], "{")
        result = self.inspect()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["original_http"], 201)
        self.assertEqual(result["api"], "passed")
        self.assertEqual(result["database"], "failed")
        self.assertEqual(result["recovery"], "failed")

    def test_read_only_recovery_with_unknown_http_never_upgrades_original_response(self):
        self.message()
        recovery = json.loads((self.run / "recovery.json").read_text())
        write(self.run / "send.json", {**recovery, "send_attempts": 1, "intent": str(self.run / "intent.json"),
              "response_validation": "not_observed", "overall": "inconclusive_http_unknown_state_confirmed",
              "by_client_id": {**recovery["by_client_id"], "preflight": {"http_status": 200, "found": False}}})
        result = self.inspect()
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["original_http"], "unknown")
        self.assertEqual(result["database"], "passed")
        self.assertEqual(result["recovery"], "passed")

    def test_unread_rechecks_evidence_metadata_attempt_hashes_and_database_history(self):
        self.unread()
        result = self.inspect()
        self.assertEqual(result["status"], "passed", result["errors"])
        self.assertEqual(result["unread_count"], [0, 1, 0, 0, 0])
        self.assertEqual(result["observations"]["message-list-unread"]["badge"], "unobserved")
        self.assertEqual(result["files"]["dispatch.json"]["integrity"], "verified")
        attempt = self.manifest["stages"][1]
        attempt["source_hashes"]["run_ios_expo_go_fixture_flow.py"] = "1" * 64
        self.assertEqual(self.inspect()["status"], "failed")
        self.seal()
        path = self.run / "read-reentered.json"
        write(path, {**json.loads(path.read_text()), "last_read_message_seq": 0})
        self.assertIn("digest", str(self.inspect()["errors"]))
        self.seal()
        self.assertEqual(self.inspect()["status"], "failed")

    def test_duplicate_arrival_rejected_even_with_one_persisted_message(self):
        self.unread()
        write(self.run / "message-posts.jsonl", ARRIVAL * 2)
        self.seal()
        report = self.inspect()
        self.assertEqual(report["database"], "passed")
        self.assertEqual(report["message_posts"], 2)
        self.assertEqual(report["status"], "failed")

    def test_chat_already_open_before_message_is_not_a_list_start(self):
        self.unread()
        write(self.run / "before-send.json", (self.run / "empty.json").read_bytes())
        self.seal()
        self.assertEqual(self.inspect()["ui"], "failed")

    def test_started_attempt_does_not_authorize_replay(self):
        self.unread()
        self.manifest["stages"] = self.manifest["stages"][:2]
        self.manifest["stages"][-1]["status"] = "started"
        self.manifest["status"] = "running"
        self.evidence["junit"] = self.evidence["junit"][:1]
        self.assertEqual(self.inspect()["status"], "incomplete")
        self.assertEqual(self.inspect()["next_action"], "read_only_recovery")
        self.manifest.pop("message_id")
        self.evidence["api"] = None
        self.evidence["intent"] = None
        self.assertEqual(self.inspect()["status"], "incomplete")

    def test_malformed_manifest_and_referenced_symlink_ancestor_are_rejected(self):
        self.message()
        moved = self.root / "moved"
        self.receiver.rename(moved)
        self.receiver.symlink_to(moved, target_is_directory=True)
        self.assertEqual(self.inspect()["status"], "failed")
        self.manifest.pop("fixture")
        self.assertEqual(self.inspect()["status"], "failed")

    def test_pre_refresh_screenshot_is_not_receiver_proof(self):
        self.message()
        self.evidence["receiver_screenshot"] = "foreground.png"
        self.assertEqual(self.inspect()["status"], "failed")

    def test_badge_only_counts_inside_unique_target_not_navigation_or_other_rows(self):
        target = f"打开与Mobile A {RUN}的聊天，长按管理置顶、静音和隐藏"
        others = [node("搜索聊天"), node("消息, tab, 4 of 5", node("1")), node("其他", node("1"))]
        aggregated = node("", *others, node(target))
        self.assertEqual(validate_unread_ui("message-list-unread", aggregated, RUN)["badge"], "unobserved")
        visible = node("", *others, node(target, node("1")))
        self.assertEqual(validate_unread_ui("message-list-unread", visible, RUN)["badge"], 1)
        for tree in (node("", *others), node("", *others, node(target), node(target)),
                     node("", *others, node(target), node("搜索聊天记录")), node("", *others, node(target, node("2")))):
            with self.assertRaises(ManifestError):
                validate_unread_ui("message-list-unread", tree, RUN)

    def test_rejects_receipt_mismatch_corruption_and_escape_but_preserves_cleanup(self):
        self.message()
        path = self.run / self.evidence["verify"]
        original = json.loads(path.read_text())
        for field, value in (("message_id", SENDER), ("run_id", "012345abcdef"), ("sender_user_id", OBJECT),
                             ("count", True), ("deleted_at", "2025"), ("database_transaction", "read_write")):
            with self.subTest(field=field):
                write(path, {**original, field: value})
                result = self.inspect()
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["cleanup"], "passed")
        write(path, "{")
        self.assertEqual(self.inspect()["status"], "failed")
        copy = self.root / "copy.json"
        write(copy, original)
        path.unlink()
        path.symlink_to(copy)
        self.assertEqual(self.inspect()["status"], "failed")
        for reference in ("../copy.json", str(copy)):
            self.evidence["verify"] = reference
            self.assertEqual(self.inspect()["status"], "failed")

    def test_duplicate_run_is_ambiguous(self):
        self.message()
        write(self.root / "other/manifest.json", self.manifest)
        self.assertEqual(self.inspect()["status"], "failed")

    def test_wrong_device_or_flow_is_rejected(self):
        self.message()
        junit = self.receiver / "junit.xml"
        data = junit.read_text()
        for field in (DEVICE, "b-receive.yaml", "SUCCESS"):
            with self.subTest(field=field):
                write(junit, data.replace(field, "wrong"))
                self.assertEqual(self.inspect()["status"], "failed")
        write(junit, data.replace("maestro/", "other/maestro/"))
        self.assertEqual(self.inspect()["status"], "failed")

    def test_cleanup_interruption_before_and_after_receipt(self):
        self.message()
        self.manifest["status"] = "verified"
        self.evidence["cleanup"] = None
        path = self.run / "cleanup.json"
        receipt = path.read_bytes()
        path.unlink()
        result = self.inspect()
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["cleanup"], "unknown")
        write(path, receipt)
        self.assertEqual(self.inspect()["status"], "passed")
        write(path, {**json.loads(receipt), "fixture_files_absent": False})
        self.assertEqual(self.inspect()["cleanup"], "failed")

    def test_activity_keeps_both_failures_and_one_confirmation(self):
        self.activity()
        result = self.inspect()
        self.assertEqual(result["status"], "passed", result.get("errors"))
        self.assertEqual([attempt["status"] for attempt in result["attempts"]],
                         ["failed", "passed", "passed", "failed", "passed"])
        self.assertEqual(result["attempts"][3]["reason"], "wrong_activity_dialog")
        self.assertFalse(result["attempts"][3]["confirmed"])
        self.assertTrue(result["attempts"][4]["confirmed"])
        (self.confirm / "junit.xml").unlink()
        self.assertEqual(self.inspect()["status"], "incomplete")

    def test_new_activity_matches_save_intent_and_attempt_boundaries(self):
        self.activity(new=True)
        result = self.inspect()
        self.assertEqual(result["status"], "passed", result["errors"])
        marker = self.run / "save-intent.json"
        write(marker, {**json.loads(marker.read_text()), "stage_dir": str(self.prompt)})
        self.seal()
        self.assertEqual(self.inspect()["status"], "failed")

    def test_repo_relative_activity_receipt_uses_the_selected_archive_checkout(self):
        checkout = self.root
        self.root = checkout / "artifacts/ios-run"
        self.run = self.root / "selected"
        self.activity(new=True)
        path = self.run / "save-intent.json"
        marker = json.loads(path.read_text())
        stage = Path(marker["stage_dir"]).relative_to(checkout)
        write(path, {**marker, "stage_dir": str(stage)})
        self.seal()
        result = self.inspect()
        self.assertEqual(result["status"], "passed", result["errors"])
        write(path, {**marker, "stage_dir": str(Path("artifacts/ios-run/other") / stage.name)})
        self.seal()
        self.assertEqual(self.inspect()["status"], "failed")

    def test_saved_activity_without_prepare_is_not_a_complete_new_run(self):
        self.activity(new=True)
        self.manifest["stages"].pop(0)
        self.evidence["junit"].pop(0)
        self.assertEqual(self.inspect()["status"], "failed")

    def test_v1_cleanup_requires_collection_and_keeps_finalized_history_readable(self):
        self.unread()
        self.assertEqual(self.inspect()["status"], "passed")
        self.evidence["files"].pop("cleanup.json")
        self.manifest["status"] = "running"
        self.assertEqual(self.inspect()["status"], "incomplete")

    def test_stale_dialog_or_prior_confirmation_is_rejected(self):
        self.activity()
        write(self.prompt / "junit.xml", (self.confirm / "junit.xml").read_bytes())
        self.assertEqual(self.inspect()["status"], "failed")
        (self.prompt / "junit.xml").unlink()
        write(self.confirm / "dialog.json", (self.prompt / "row.json").read_bytes())
        self.assertEqual(self.inspect()["status"], "failed")

    def recorder(self, *, task="message.ios.single.foreground", reused_save=None):
        log = self.root / "artifacts/backend/fixture-lifecycle" / RUN / "fixture.log"
        fixture = {**IDENTITY, "database": "tennis_mobile_e2e_test", "platform": "ios", "api_origin": ORIGIN,
                   "fixture_log": str(log), "conversation_id": CONVERSATION, "code": "123456",
                   "accounts": {"A": {"user_id": SENDER, "phone": "12025550101"}, "B": {"user_id": RECIPIENT}}}
        prepared = {key: fixture[key] for key in ("schema", "database", "platform", "api_origin")}
        events = [{"stage": "prepared", **prepared, "cleanup_scope_sha256": CLEANUP_SCOPE},
                  {"stage": "seeded", "account_count": 2, "conversation_ready": True, "database_health": "ok",
                   "foreground_message": {"protocol": "fixture_intent_v1", "fixture_log": str(log),
                       "sender_user_id": SENDER, "recipient_user_id": RECIPIENT, "conversation_id": CONVERSATION}},
                  {"stage": "serving", "bind_host": "127.0.0.1", "port": 18080}]
        write(log, "".join(json.dumps({"run_id": RUN, **event}) + "\n" for event in events))
        self.lifetime = log.parent
        self.fixture = fixture
        return RunRecorder.start(self.root / "recorded", task=task, fixture=fixture, device=DEVICE,
                                 alias="Test", metro=METRO, product_commit="a" * 40, autotest_commit="b" * 40,
                                 reused_save=reused_save)

    def begin(self, recorder, index):
        stage = self.manifest["stages"][index]
        raw = Path(stage["junit"]).parent
        folder = recorder.run_dir / raw.name
        folder.mkdir(mode=0o700, exist_ok=True)
        receipt = json.loads((raw / "receipt.json").read_text())
        receipt["junit"] = str(folder / "junit.xml")
        flow = f"maestro/ios-{stage['stage']}.yaml"
        if stage["stage"] == "message-b-receive":
            flow = "maestro/message/b-receive.yaml"
        metadata = recorder.begin_attempt(stage["stage"], flow, stage_dir=folder, identity=receipt)
        return folder, {**receipt, **metadata}

    def test_recorder_blocks_save_before_or_after_failed_preparation(self):
        self.activity(new=True)
        rec = self.recorder(task="activity.profile.review")
        with self.assertRaises(ManifestError):
            self.begin(rec, 1)
        folder, receipt = self.begin(rec, 0)
        write(folder / "receipt.json", {**receipt, "status": "failed", "reason": "simulator_disconnected"})
        rec.finish_attempt(receipt["attempt_id"])
        with self.assertRaises(ManifestError):
            self.begin(RunRecorder(rec.path), 1)
        self.assertEqual([entry["status"] for entry in json.loads(rec.path.read_text())["stages"]], ["failed"])

    def test_recorder_rechecks_preparation_before_save(self):
        self.activity(new=True)
        rec = self.recorder(task="activity.profile.review")
        folder, receipt = self.begin(rec, 0)
        write(folder / "receipt.json", receipt)
        junit = (self.run / folder.name / "junit.xml").read_bytes()
        write(folder / "junit.xml", junit)
        rec.finish_attempt(receipt["attempt_id"])
        write(folder / "junit.xml", junit + b"\n")
        with self.assertRaises(ManifestError):
            self.begin(RunRecorder(rec.path), 1)
        write(folder / "junit.xml", junit)
        _, save = self.begin(RunRecorder(rec.path), 1)
        self.assertEqual(save["stage"], "activity-save-detail")

    def test_collect_indexes_guest_handoff_archive_and_confirmation(self):
        rec = self.recorder(task="activity.profile.review")
        write(rec.run_dir / "guest-handoff.json", {
            **IDENTITY, "receipt_id": "receipt", "receipt_sha256": "a" * 64,
            "run_id": RUN, "schema": self.fixture["schema"],
        })
        write(rec.run_dir / "guest-handoff-state.json", {
            **IDENTITY, "receipt_id": "receipt", "receipt_sha256": "a" * 64,
            "run_id": RUN, "schema": self.fixture["schema"],
        })
        rec.collect()
        manifest = json.loads(rec.path.read_text())
        self.assertIn("guest-handoff.json", manifest["evidence"]["files"])
        self.assertIn("guest-handoff-state.json", manifest["evidence"]["files"])

    def test_arrival_collection_rejects_replaced_source_or_snapshot(self):
        rec = self.recorder(task="activity.profile.review")
        source = self.lifetime / "activity-arrivals.jsonl"
        snapshot = rec.run_dir / source.name
        write(source, b"first\n")
        rec.collect()
        write(source, b"other\nsecond\n")
        with self.assertRaisesRegex(ManifestError, "append-only"):
            rec.collect()
        self.assertEqual(snapshot.read_bytes(), b"first\n")
        write(source, b"first\nsecond\n")
        write(snapshot, b"changed\n")
        with self.assertRaisesRegex(ManifestError, "snapshot changed"):
            rec.collect()
        self.assertFalse((rec.run_dir / "activity-arrivals.initial.jsonl").exists())

    def test_activity_interruption_keeps_original_attempt_open_after_recovery(self):
        self.activity(new=True)
        rec = self.recorder(task="activity.profile.review")
        root = rec.run_dir
        fixture_path = self.root / "fixture" / "fixture.json"
        write(fixture_path, self.fixture)
        events = arrival_events(activity_id=OBJECT)
        arrivals = self.lifetime / "activity-arrivals.jsonl"
        created = self.manifest["creation"]
        intent = {**IDENTITY, "owner_user_id": SENDER, "contract_version": 1, "device_id": DEVICE,
                  "app_id": "host.exp.Exponent", "bundle_sha256": METRO["bundle_sha256"],
                  "api_origin": ORIGIN, "product_commit": "a" * 40, "autotest_commit": "b" * 40,
                  "request_id": rec.request_id, "outcome": "unknown", "replay_allowed": False}
        for index in range(5):
            folder, receipt = self.begin(rec, index)
            write(folder / "receipt.json", receipt)
            write(folder / "junit.xml", (self.run / folder.name / "junit.xml").read_bytes())
            if receipt["stage"] == "activity-save-detail":
                saved = folder
                write(self.lifetime / "activity-save-intent.json", {**intent, "action": "create",
                      "title": created["title"], "attempt_id": receipt["attempt_id"], "stage_dir": str(folder)})
                write(saved / "create-receipt.json", created)
                write(arrivals, "".join(json.dumps(e) + "\n" for e in events[:2]))
            if receipt["stage"] == "activity-open-training":
                write(folder / "training.json", (self.prompt / "row.json").read_bytes())
            rec.finish_attempt(receipt["attempt_id"])
        write(root / "save-binding.json", {**created, "request_id": rec.request_id,
              "intent_sha256": hashlib.sha256((root / "save-intent.json").read_bytes()).hexdigest()})
        rec.collect()
        interrupt = supervisor._interrupt_worker

        def synthetic_worker(command, directory, identity, activity_id, timeout):
            self.assertIn("activity-delete", command)
            confirm, entry = self.begin(rec, 6)
            for name in ("prompt/junit.xml", "row.json", "dialog.json", "database-before.json", "api-before.json"):
                write(confirm / name, (self.prompt / name).read_bytes())
            for name in ("api-at-dialog.json", "junit.xml"):
                write(confirm / name, (self.confirm / name).read_bytes())
            write(self.lifetime / "activity-delete-intent.json", {**intent, "action": "delete",
                  "activity_id": activity_id, "attempt_id": entry["attempt_id"], "stage_dir": str(confirm)})
            write(arrivals, "".join(json.dumps(e) + "\n" for e in events))
            code = """
import os, sys, json
from pathlib import Path
from scripts.run_ios_expo_go_fixture_flow import wait_after_confirmation
folder = Path(sys.argv[1])
metadata = json.loads((folder / 'attempt-start.json').read_text())
metadata.update(run_id=sys.argv[2], device_id=sys.argv[3])
wait_after_confirmation(folder, metadata, sys.argv[4], os.environ, 'synthetic-session')
"""
            worker = [sys.executable, "-c", code, str(confirm), RUN, DEVICE, activity_id]
            return interrupt(worker, directory, identity, activity_id, timeout)

        def cleanup(*args):
            return {**IDENTITY, "schema_absent": True, "fixture_files_absent": True,
                    "cleanup_scope_sha256": CLEANUP_SCOPE, "message_post_count": 0,
                    "message_posts_sha256": hashlib.sha256(b"").hexdigest(),
                    "activity_create_count": 1, "activity_delete_count": 1,
                    "activity_arrival_count": 2, "activity_response_count": 2,
                    "activity_arrivals_sha256": hashlib.sha256(arrivals.read_bytes()).hexdigest()}

        database = self.fixture["database"]
        row = (OBJECT, SENDER, "casual_hit", "private", created["title"], "2026-12-28T00:00:00Z")
        replies = [{"detail": {"code": "TENNIS_ACTIVITY_NOT_FOUND"}}, {"training": []}]
        with patch.dict(os.environ, PYTHONPATH=str(supervisor.ROOT)), patch.object(supervisor, "ROOT", self.root), \
                patch.object(supervisor, "check_fixture_owner", return_value=self.lifetime), \
                patch.object(supervisor, "local_database", return_value=("dsn", database)), \
                patch.object(supervisor, "_interrupt_worker", side_effect=synthetic_worker), \
                patch("adapters.tennis_backend.probe_activity_api.read_activity_state", return_value=([row], 0)), \
                patch("adapters.tennis_backend.probe_activity_api.request", side_effect=replies) as http, \
                patch.object(supervisor, "stop_fixture") as stop, patch.object(supervisor, "check_cleanup", cleanup), \
                patch.object(supervisor, "device_released", return_value=True):
            result = supervisor.supervise_delete(app_repo=self.root, fixture_path=fixture_path, manifest=rec.path,
                device=DEVICE, save_dir=saved, activity_id=OBJECT, fixture_pid=12345, barrier_timeout=10)
        stop.assert_called_once()
        self.assertEqual([call.args[1] for call in http.call_args_list], ["GET", "GET"])
        self.assertTrue(all(call.kwargs["token"] == "synthetic-session" for call in http.call_args_list))
        self.assertFalse(any(b"synthetic-session" in p.read_bytes() for p in root.rglob("*") if p.is_file()))
        self.assertEqual(result["worker_exit_code"], -9)
        self.assertEqual(result["business_replay_count"], 0)
        self.assertEqual(result["status"], "evidence_incomplete", result["recovery"]["errors"])
        review = inspect_activity_recovery(root)
        self.assertEqual(review["missing"], ["original post-delete verifier"])
        self.assertEqual(review["interruption"]["worker_exit_code"], -9)
        self.assertEqual([review[k] for k in ("api", "database", "cleanup")], ["passed"] * 3)
        self.assertFalse((root / "verified-by-id.json").exists())
        barrier = root / "activity-barrier.json"
        original = json.loads(barrier.read_text())
        for key in ("worker_pid", "attempt_id", "device_id", "request_id", "junit_sha256"):
            altered = {**original, key: "other"}
            with self.subTest(field=key), self.assertRaises(ValueError):
                supervisor.validate_confirmation(root, review["identity"], altered, original["worker_pid"])
        write(root / "verified-by-id.json", result["db"])
        self.assertEqual(inspect_activity_recovery(root)["status"], "failed")

    def test_reused_activity_only_allows_review(self):
        self.activity()
        rec = self.recorder(task="activity.profile.review", reused_save=self.manifest["reused_save"])
        for stage in ("activity-prepare", "activity-save-detail"):
            self.stage(stage)
            with self.assertRaises(ManifestError):
                self.begin(rec, -1)
        _, review = self.begin(rec, 0)
        self.assertEqual(review["stage"], "activity-open-profile")

    def test_recorder_persists_started_before_runner_and_recovers_failure_receipt(self):
        self.message()
        rec = self.recorder()
        folder, receipt = self.begin(rec, 0)
        encoded = rec.path.read_text()
        self.assertNotIn("12025550101", encoded)
        self.assertNotIn('"code"', encoded)
        started = json.loads(encoded)["stages"][0]
        self.assertEqual(started["status"], "started")
        self.assertEqual(started["attempt_id"], receipt["attempt_id"])
        self.assertTrue((folder / "attempt-start.json").is_file())
        with self.assertRaises(ManifestError):
            self.begin(RunRecorder(rec.path), 1)
        write(folder / "receipt.json", {**receipt, "status": "failed", "reason": "simulator_disconnected"})
        RunRecorder(rec.path).collect()
        stage = json.loads(rec.path.read_text())["stages"][0]
        self.assertEqual(stage["reason"], "simulator_disconnected")
        self.assertEqual(stage["status"], "failed")
        with self.assertRaises((ManifestError, SendError)):
            self.recorder()

    def recorded_message(self):
        self.message()
        rec = self.recorder()
        for index, name in enumerate(("empty", "foreground")):
            folder, receipt = self.begin(rec, index)
            original = self.run / folder.name
            write(folder / "receipt.json", receipt)
            write(folder / "junit.xml", (original / "junit.xml").read_bytes())
            write(folder / "hierarchy.json", (self.run / f"{name}.json").read_bytes())
            shot = "b-chat-received" if index else "b-chat-ready"
            write(folder / f"debug/Case/takeScreenshot/{shot}.png", PNG)
            rec.finish_attempt(receipt["attempt_id"])
            if index == 0:
                intent = json.loads((self.run / "intent.json").read_text())
                write(rec.run_dir / "intent.json", intent)
                write(self.lifetime / "message-foreground-intent.json", intent)
                send = json.loads((self.run / "send.json").read_text())
                dispatch = {key: value for key, value in intent.items() if key != "send_outcome"}
                dispatch.update(kind="ios_single_simulator_foreground_message_dispatch", http_result="confirmed_success",
                                http_status=201, response_validation="matched", message_id=OBJECT)
                write(self.lifetime / "message-foreground-dispatch.json", dispatch)
                write(self.lifetime / "message-posts.jsonl", ARRIVAL)
                write(rec.run_dir / "send.json", {**send, "intent": str(rec.run_dir / "intent.json"), "original_dispatch": dispatch})
                write(rec.run_dir / "database.json", (self.run / self.evidence["verify"]).read_bytes())
                rec.collect()
        return rec

    def cleanup_receipt(self, rec, **changes):
        raw = (self.lifetime / "message-posts.jsonl").read_bytes()
        write(rec.run_dir / "cleanup.json", {**IDENTITY, "schema_absent": True, "fixture_files_absent": True,
              "cleanup_scope_sha256": CLEANUP_SCOPE, "message_post_count": len(raw.splitlines()),
              "message_posts_sha256": hashlib.sha256(raw).hexdigest(), **changes})

    def test_late_duplicate_fails_before_and_after_finalization_without_losing_first_snapshot(self):
        rec = self.recorded_message()
        write(self.lifetime / "message-posts.jsonl", ARRIVAL * 2)
        self.cleanup_receipt(rec)
        early = inspect_run(RUN, root=self.root, manifest_path=rec.path)
        self.assertNotEqual(early["status"], "passed")
        result = RunRecorder(rec.path).finalize()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["cleanup"], "passed")
        self.assertEqual(result["message_posts"], 2)
        self.assertEqual((rec.run_dir / "message-posts.jsonl").read_text(), ARRIVAL)
        summary = resume(RUN, root=self.root, manifest_path=rec.path)
        self.assertEqual(summary["archive_status"], "failed")
        self.assertEqual(summary["message_posts"], 2)
        self.assertFalse(summary["replay_allowed"])

    def test_cleanup_rejects_different_scope(self):
        rec = self.recorded_message()
        self.cleanup_receipt(rec, cleanup_scope_sha256="b" * 64)
        report = RunRecorder(rec.path).finalize()
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["cleanup"], "failed")

    def test_final_post_digest_checked_even_when_count_is_one(self):
        rec = self.recorded_message()
        self.cleanup_receipt(rec, message_posts_sha256="0" * 64)
        self.assertEqual(RunRecorder(rec.path).finalize()["status"], "failed")

    def test_recorder_reopens_after_cleanup_and_verifies_without_api_recovery(self):
        rec = self.recorded_message()
        self.assertEqual(rec.finalize()["status"], "incomplete")
        self.cleanup_receipt(rec)
        self.assertEqual(inspect_run(RUN, root=self.root, manifest_path=rec.path)["status"], "incomplete")
        result = RunRecorder(rec.path).finalize()
        self.assertEqual(result["status"], "passed", result["errors"])
        self.assertEqual(result["original_http"], 201)
        self.assertEqual(result["files"]["cleanup.json"]["integrity"], "verified")
        previous = rec.path.read_bytes()
        self.assertEqual(RunRecorder(rec.path).finalize()["status"], "passed")
        self.assertEqual(rec.path.read_bytes(), previous)

    def test_recorder_rejects_prior_version_and_foreign_stage_directory(self):
        self.message()
        self.inspect()
        with self.assertRaises(ManifestError):
            RunRecorder(self.run / "manifest.json")
        rec = self.recorder()
        with self.assertRaises(ManifestError):
            rec.begin_attempt("message-b-ready", "maestro/ios-message-b-ready.yaml", stage_dir=self.receiver, identity={})
