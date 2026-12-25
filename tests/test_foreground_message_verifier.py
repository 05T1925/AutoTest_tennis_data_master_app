import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from scripts.send_foreground_fixture_message import SendError
from scripts.verify_foreground_fixture_message import VerifyError, classify_rows
from scripts import verify_message_read_state as read_state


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


class MessageReadStateTest(unittest.TestCase):
    def setUp(self):
        self.message_id = str(uuid4())
        self.database = "tennis_mobile_e2e_test"
        self.fixture = dict(fixture(), database=self.database)
        self.enterContext(patch.object(read_state, "read_fixture", return_value=self.fixture))
        self.enterContext(patch.object(read_state, "local_database", return_value=("local-dsn", self.database)))
        self.connect = self.enterContext(patch.object(read_state.psycopg, "connect"))
        self.sleep = self.enterContext(patch.object(read_state.time, "sleep"))

    def snapshot(self, state, *, messages=None, seq=1, recipient=None):
        message_id = None if state == "baseline" else self.message_id
        last_seq = seq if message_id else 0
        read = state == "read"
        if recipient is None:
            recipient = (RECIPIENT, int(state == "unread"), message_id if read else None, last_seq if read else 0)
        if messages is None:
            messages = [row(id=message_id) + (seq,)] if message_id else []
        connection = MagicMock()
        conversation, members, rows = MagicMock(), MagicMock(), MagicMock()
        conversation.fetchone.return_value = (self.database, message_id, last_seq)
        members.fetchall.return_value = [recipient, (SENDER, 0, message_id, last_seq)]
        rows.fetchall.return_value = messages
        connection.execute.side_effect = [None, None, conversation, members, rows]
        connection.__enter__.return_value = connection
        return connection

    def check(self, stage, *snapshots, timeout=1):
        self.connect.side_effect = snapshots
        return read_state.verify(Path("fixture.json"), stage, timeout=timeout,
                                 expected_message_id=None if stage == "baseline" else self.message_id)

    def history(self):
        return [self.check(stage, self.snapshot(state)) for stage, state in (
            ("baseline", "baseline"), ("unread", "unread"), ("read", "read"),
            ("returned", "read"), ("reentered", "read"),
        )]

    def test_isolated_read_progression_and_offline_recheck(self):
        receipts = self.history()
        self.assertEqual([r["unread_count"] for r in receipts], [0, 1, 0, 0, 0])
        self.assertEqual([r["last_read_message_seq"] for r in receipts], [0, 0, 1, 1, 1])
        self.assertEqual([r["last_read_message_id"] for r in receipts], [None, None] + [self.message_id] * 3)
        self.assertNotIn("local-dsn", json.dumps(receipts))
        self.assertNotIn("phone", json.dumps(receipts))
        read_state.validate_history(json.loads(json.dumps(receipts)))
        self.assertEqual(self.connect.call_count, 5)

    def test_poll_reads_new_snapshot_and_never_issues_writes(self):
        connections = [self.snapshot("unread"), self.snapshot("read")]
        receipt = self.check("read", *connections)
        self.assertEqual(receipt["attempts"], 2)
        self.assertEqual(self.connect.call_count, 2)
        for connection in connections:
            connection.__exit__.assert_called_once()
            calls = connection.execute.call_args_list
            self.assertEqual(calls[0].args[0], "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            self.assertIn("statement_timeout", calls[1].args[0])
            for call in calls[2:]:
                query = call.args[0].as_string()
                self.assertTrue(query.lstrip().startswith("SELECT"))
                self.assertIn(self.fixture["schema"], query)
                self.assertIn(CONVERSATION, call.args[1])
        self.assertEqual(self.check("unread", self.snapshot("baseline"), self.snapshot("unread"))["attempts"], 2)

    def test_timeout_and_read_pointer_regression_stop(self):
        with self.assertRaisesRegex(VerifyError, "timeout"):
            self.check("read", self.snapshot("unread"), timeout=0)
        for stage, actual in (("baseline", "read"), ("unread", "read"), ("read", "baseline"),
                              ("returned", "unread"), ("reentered", "unread")):
            with self.subTest(stage=stage), self.assertRaises(VerifyError):
                self.check(stage, self.snapshot(actual))
        self.sleep.assert_not_called()

    def test_deadline_prevents_a_late_poll_from_passing(self):
        with patch.object(read_state.time, "monotonic", side_effect=[10, 10.1, 11.1]):
            with self.assertRaisesRegex(VerifyError, "timeout"):
                self.check("read", self.snapshot("unread"), self.snapshot("read"))
        self.connect.assert_called_once()

    def test_empty_baseline_must_have_no_pointer_or_pending_message(self):
        for recipient in ((RECIPIENT, 1, None, 0), (RECIPIENT, 0, self.message_id, 0),
                          (RECIPIENT, 0, None, 1)):
            with self.subTest(recipient=recipient), self.assertRaises(VerifyError):
                self.check("baseline", self.snapshot("baseline", recipient=recipient))
        with self.assertRaises(VerifyError):
            self.check("baseline", self.snapshot("baseline", messages=[row() + (1,)]))

    def test_contradictory_pointer_membership_or_message_fails_closed(self):
        message = row(id=self.message_id) + (1,)
        for changes in (
            {"recipient": (SENDER, 1, None, 0)}, {"recipient": (RECIPIENT, 2, None, 0)},
            {"recipient": (RECIPIENT, 1, self.message_id, 1)}, {"recipient": (RECIPIENT, 1, None, 1)},
            {"messages": [message, row(deleted_at="time") + (2,)]},
            {"messages": [row(id=self.message_id, deleted_at="time") + (1,)]},
            {"messages": [row() + (1,)]}, {"seq": 0},
        ):
            with self.subTest(changes=changes), self.assertRaises(VerifyError):
                self.check("unread", self.snapshot("unread", **changes))
        self.sleep.assert_not_called()

    def test_missing_expected_id_and_database_mismatch_never_connect(self):
        with self.assertRaises(VerifyError):
            read_state.verify(Path("fixture.json"), "read")
        with self.assertRaises(VerifyError):
            read_state.verify(Path("fixture.json"), "baseline", expected_message_id=self.message_id)
        for timeout in (-1, float("nan"), float("inf")):
            with self.assertRaises(VerifyError):
                self.check("baseline", timeout=timeout)
        self.fixture["database"] = "wrong"
        with self.assertRaises(VerifyError):
            self.check("baseline")
        self.connect.assert_not_called()

    def test_history_rejects_mixed_stale_incomplete_and_inconsistent_receipts(self):
        receipts = self.history()
        for bad in (receipts[:-1], list(reversed(receipts)), [None] * 5):
            with self.assertRaises(VerifyError):
                read_state.validate_history(bad)
        for changes in (
            {"run_id": "0123456789ab"}, {"schema": "another"}, {"conversation_id": str(uuid4())},
            {"recipient_user_id": SENDER}, {"database_transaction": "read_write"}, {"status": "failed"},
            {"count": True}, {"unread_count": False}, {"last_read_message_seq": 0},
            {"message_seq": 2, "last_read_message_seq": 2}, {"sampled_at_ns": receipts[0]["sampled_at_ns"]},
            {"message_id": str(uuid4())}, {"client_message_id": "other"}, {"deleted_at": "later"},
        ):
            with self.subTest(changes=changes), self.assertRaises(VerifyError):
                read_state.validate_history([*receipts[:-1], dict(receipts[-1], **changes)])
        del receipts[-1]["deleted_at"]
        with self.assertRaises(VerifyError):
            read_state.validate_history(receipts)

    def test_cli_retains_private_first_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "read.json"
            argv = ["verify", "--fixture", "fixture.json", "--stage", "returned", "--message-id", self.message_id,
                    "--output", str(path)]
            self.connect.side_effect = [self.snapshot("unread"), self.snapshot("read")]
            with patch.object(read_state.sys, "argv", argv), patch("builtins.print"), patch.object(read_state.os, "umask"):
                self.assertEqual(read_state.main(), 1)
                original = path.read_bytes()
                self.assertEqual(json.loads(original)["status"], "failed")
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(read_state.main(), 1)
                self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
