import unittest
from uuid import uuid4

from scripts.send_foreground_fixture_message import SendError
from scripts.verify_foreground_fixture_message import VerifyError, classify_rows


RUN = "abc123def456"
SENDER = str(uuid4())
RECIPIENT = str(uuid4())
CONVERSATION = str(uuid4())


def fixture():
    return {
        "run_id": RUN,
        "schema": f"test_mobile_{RUN}",
        "platform": "ios",
        "api_origin": "http://127.0.0.1:18086",
        "conversation_id": CONVERSATION,
        "accounts": {
            "A": {"phone": "12025550101", "user_id": SENDER},
            "B": {"phone": "12025550102", "user_id": RECIPIENT},
        },
        "code": "000000",
    }


def row(**change):
    value = (str(uuid4()), f"autotest-ios-foreground-{RUN}", SENDER, CONVERSATION,
             "text", "sent", f"ios-foreground-{RUN}", None)
    data = dict(zip(("id", "client", "sender", "conversation", "type", "status", "content", "deleted_at"), value))
    data.update(change)
    return (data["id"], data["client"], data["sender"], data["conversation"],
            data["type"], data["status"], data["content"], data["deleted_at"])


class ForegroundMessageVerifierTest(unittest.TestCase):
    def test_unique_message_with_both_fixture_members_passes(self):
        message = row()
        result = classify_rows(fixture(), [SENDER, RECIPIENT], [message], expected_message_id=message[0])
        self.assertEqual(result["status"], "message_present_once")
        self.assertIsNone(result["deleted_at"])
        self.assertEqual(result["message_id"], message[0])
        self.assertTrue(result["database_transaction"] == "read_only")

    def test_expected_message_id_and_soft_delete_are_checked(self):
        with self.assertRaisesRegex(VerifyError, "message_id_mismatch"):
            classify_rows(fixture(), [SENDER, RECIPIENT], [row()], expected_message_id=str(uuid4()))
        for message in [row(deleted_at="timestamp"), row()[:-1]]:
            with self.assertRaises(VerifyError):
                classify_rows(fixture(), [SENDER, RECIPIENT], [message])

    def test_missing_or_duplicate_message_fails(self):
        with self.assertRaisesRegex(VerifyError, "message_absent"):
            classify_rows(fixture(), [SENDER, RECIPIENT], [])
        with self.assertRaisesRegex(VerifyError, "duplicate_messages"):
            classify_rows(fixture(), [SENDER, RECIPIENT], [row(), row()])
        with self.assertRaisesRegex(VerifyError, "duplicate_messages"):
            classify_rows(fixture(), [SENDER, RECIPIENT], [row(), row(deleted_at="timestamp")])

    def test_wrong_sender_conversation_or_content_fails(self):
        for change in ({"sender": RECIPIENT}, {"conversation": str(uuid4())}, {"content": "other"},
                       {"client": "wrong-client"}, {"status": "failed"}):
            with self.subTest(change=change), self.assertRaises(VerifyError):
                classify_rows(fixture(), [SENDER, RECIPIENT], [row(**change)])

    def test_wrong_membership_and_fixture_platform_fail(self):
        with self.assertRaisesRegex(VerifyError, "membership"):
            classify_rows(fixture(), [SENDER], [row()])
        value = fixture()
        value["platform"] = "android"
        with self.assertRaises(SendError):
            classify_rows(value, [SENDER, RECIPIENT], [row()])


if __name__ == "__main__":
    unittest.main()
