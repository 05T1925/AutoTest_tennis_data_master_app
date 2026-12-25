import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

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

    def test_activity_stages_are_allowlisted_and_profile_training_is_separate(self):
        self.assertIn("activity-delete", FLOWS)
        self.assertTrue((FLOWS["activity-delete"][0]).is_file())
        self.assertIn("我的, tab, 5 of 5", (Path("maestro/ios-activity-open-profile.yaml")).read_text())
        training_flow = Path("maestro/ios-activity-open-training.yaml").read_text()
        self.assertIn("tapOn: '^训练$'", training_flow)
        self.assertIn("^AutoTest private practice ${MAESTRO_RUN_ID}$", training_flow)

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
