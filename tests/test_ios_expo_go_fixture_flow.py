import re
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

from scripts import run_ios_expo_go_fixture_flow as runner
from scripts.run_ios_expo_go_fixture_flow import (
    FLOWS, FlowError, artifact_reference, flow_environment, junit_summary,
)


RUN = "abc123def456"
SENDER = str(uuid4())
RECIPIENT = str(uuid4())


def fixture():
    return {
        "run_id": RUN,
        "schema": f"test_mobile_{RUN}",
        "platform": "ios",
        "api_origin": "http://127.0.0.1:18086",
        "conversation_id": str(uuid4()),
        "accounts": {
            "A": {"phone": "12025550101", "user_id": SENDER, "nickname": "Synthetic A"},
            "B": {"phone": "12025550102", "user_id": RECIPIENT, "nickname": "Synthetic B"},
        },
        "code": "000000",
    }


class ExpoGoFixtureFlowTest(unittest.TestCase):
    def test_lock_is_inherited_by_hierarchy_and_maestro(self):
        from scripts import agent_cli_step, device_lock
        self.assertIs(agent_cli_step.device_fds, device_lock.device_fds)

    def test_each_stage_gets_only_its_required_fixture_role_and_peer(self):
        value = fixture()
        base = {"AUTOTEST_PRIVATE_MARKER": "kept"}
        a = flow_environment(value, "activity-prepare", base)
        b = flow_environment(value, "message-b-ready", base)
        receive = flow_environment(value, "message-b-receive", base)
        self.assertEqual(a["MAESTRO_FIXTURE_PHONE"], value["accounts"]["A"]["phone"])
        self.assertEqual(b["MAESTRO_FIXTURE_PHONE"], value["accounts"]["B"]["phone"])
        self.assertEqual(b["MAESTRO_FIXTURE_PEER"], "Synthetic A")
        self.assertEqual(receive["MAESTRO_FIXTURE_PHONE"], "")
        self.assertEqual(receive["MAESTRO_FIXTURE_PEER"], "Synthetic A")
        self.assertEqual(a["MAESTRO_FIXTURE_MESSAGE"], f"ios-foreground-{RUN}")
        self.assertEqual(base, {"AUTOTEST_PRIVATE_MARKER": "kept"})

    def test_unknown_flow_is_rejected(self):
        with self.assertRaisesRegex(FlowError, "allowlisted"):
            flow_environment(fixture(), "arbitrary.yaml", {})

    def test_activity_prepare_requires_guest_receipt_before_device_work(self):
        with self.assertRaisesRegex(FlowError, "guest_handoff_required"):
            runner.run(Path("/tmp/app"), Path("/tmp/fixture.json"),
                       "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA", "activity-prepare", Path("/tmp/run"),
                       fixture=fixture())

    def test_expo_receiver_requires_guest_login_and_empty_chat_without_clearing_host(self):
        flow = FLOWS["message-b-ready"][0].read_text()
        login = FLOWS["message-list-ready"][0].read_text()
        self.assertIn("runFlow: ios-message-list-ready.yaml", flow)
        self.assertNotRegex(login + flow, "clearState|launchApp|open-empty-chat|获取验证码")
        self.assertLess(login.index("MAESTRO_API_PORT"), login.index("inputText"))
        self.assertLess(login.index("Mobile B ${MAESTRO_RUN_ID}"), login.index("player-messages-tab"))
        self.assertNotIn("tapOn:", login.split("player-messages-tab")[1])
        self.assertIn("开始和 TA 聊聊网球吧。", flow)
        self.assertIn("^${MAESTRO_FIXTURE_PEER}$", flow)

    def test_unread_stages_never_send_from_the_ui(self):
        for stage in runner.UNREAD_STAGES:
            flow, role, peer = FLOWS[stage]
            self.assertEqual(role, "B" if stage == "message-list-ready" else None)
            self.assertEqual(peer, "A")
            content = flow.read_text()
            self.assertNotRegex(content, "发送消息|clearState|launchApp|point:")
            self.assertIn("takeScreenshot: " + stage, content)
        self.assertNotIn("tapOn", FLOWS["message-list-unread"][0].read_text())

    def test_failed_ui_and_interruption_never_advance_to_the_next_action(self):
        for index in range(5):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as tmp:
                events = []
                def stage(name):
                    events.append(name)
                    return (int(name == runner.UNREAD_STAGES[index]), Path(tmp))
                send = Mock(return_value="test-id")
                with patch.object(runner, "send_message", send), patch.object(runner, "verify_read") as verify, \
                        patch.object(runner.time, "sleep"), patch.object(runner, "write_private"):
                    code, _ = runner.run_unread(stage, Mock(), Path(tmp), fixture(), Path(tmp), {}, "sim")
                self.assertEqual(code, 1)
                self.assertEqual(events, list(runner.UNREAD_STAGES[:index+1]))
                self.assertEqual(send.call_count, int(index > 0))
                self.assertEqual(verify.call_count, index)

    def test_guest_profile_recovery_checks_endpoint_before_fixture_login(self):
        value = fixture()
        env = flow_environment(value, "activity-profile-login", {})
        self.assertEqual(env["MAESTRO_FIXTURE_PHONE"], value["accounts"]["A"]["phone"])
        self.assertEqual(env["MAESTRO_API_PORT"], "18086")
        flow = FLOWS["activity-profile-login"][0].read_text()
        self.assertLess(flow.index("登录后使用我的页"), flow.index("tapOn"))
        self.assertLess(flow.index("API http://127[.]0[.]0[.]1:"), flow.index("inputText"))
        self.assertIn("^Mobile A ${MAESTRO_RUN_ID}$", flow)
        self.assertNotRegex(flow, r"保存|删除|获取验证码|clearState|activity[.]save")

    def test_activity_stages_are_allowlisted_and_profile_training_is_separate(self):
        self.assertIn("activity-delete", FLOWS)
        self.assertTrue((FLOWS["activity-delete"][0]).is_file())
        profile = FLOWS["activity-open-profile"][0].read_text()
        self.assertIn("我的, tab, 5 of 5", profile)
        self.assertIn("notVisible: '^推荐$'", profile)
        self.assertIn("^Mobile A ${MAESTRO_RUN_ID}$", profile)
        training_flow = Path("maestro/ios-activity-open-training.yaml").read_text()
        taps = re.findall(r"^- tapOn: '([^']+)'", training_flow, re.MULTILINE)
        self.assertEqual(len(taps), 1)
        self.assertRegex("\uf30e, 训练", taps[0])
        for label in ("训练", "训练, tab, 2 of 5", "比赛, 训练"):
            self.assertNotRegex(label, taps[0])
        self.assertIn("^Mobile A ${MAESTRO_RUN_ID}$", training_flow)
        self.assertIn("AutoTest private practice ${MAESTRO_RUN_ID}", training_flow)
        self.assertNotIn("删除", taps[0])

    def test_junit_failure_elements_override_inconsistent_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "junit.xml"
            for case in ('<testcase status="ERROR"/>', '<testcase><failure/></testcase>',
                         '<testcase><error/></testcase>', '<testcase><skipped/></testcase>'):
                with self.subTest(case=case):
                    path.write_text(f'<testsuite tests="1" failures="0">{case}</testsuite>')
                    self.assertEqual(junit_summary(path, 0)["status"], "failed")

    def test_junit_requires_one_real_case_and_zero_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "junit.xml"
            path.write_text('<testsuites><testsuite tests="1"><testcase name="flow"/></testsuite></testsuites>')
            self.assertEqual(junit_summary(path, 0)["status"], "passed")
            self.assertEqual(junit_summary(path, 1)["status"], "failed")
            path.write_text('<testsuites><testsuite tests="2"><testcase name="one"/><testcase name="two"/></testsuite></testsuites>')
            self.assertEqual(junit_summary(path, 0)["status"], "failed")
            path.write_text('<testsuites><testsuite tests="1" failures="1"><testcase name="flow"><failure/></testcase></testsuite></testsuites>')
            self.assertEqual(junit_summary(path, 0)["status"], "failed")

    def test_malformed_junit_counts_are_a_failed_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "junit.xml"
            path.write_text('<testsuites><testsuite tests="one"><testcase name="flow"/></testsuite></testsuites>')
            summary = junit_summary(path, 0)
            self.assertEqual(summary, {"status": "failed", "reason": "junit_malformed_counts", "exit_code": 0})
            path.write_text('<testsuites><testsuite tests="-1"><testcase name="flow"/></testsuite></testsuites>')
            self.assertEqual(junit_summary(path, 0)["reason"], "junit_malformed_counts")

    def test_artifact_reference_supports_relative_and_external_roots(self):
        self.assertEqual(artifact_reference(Path("artifacts/ios-run/result.json")),
                         "artifacts/ios-run/result.json")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            self.assertEqual(artifact_reference(path), str(path.resolve()))


if __name__ == "__main__":
    unittest.main()
