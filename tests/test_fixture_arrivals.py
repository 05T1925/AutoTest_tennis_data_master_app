import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adapters/tennis_backend"))
from mobile_message_fixture import observe_message_posts


class FixtureArrivalTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "message-posts.jsonl"
        self.app = AsyncMock()
        self.observed = observe_message_posts(self.app, root, "abc123def456", "target")
        self.endpoint = "/api/v1/messages/conversations/target/messages"

    async def test_only_exact_http_message_posts_are_counted(self):
        for scope in ({"type": "websocket", "path": self.endpoint},
                      {"type": "http", "method": "GET", "path": self.endpoint},
                      {"type": "http", "method": "POST", "path": "/api/v1/auth/phone-login"},
                      {"type": "http", "method": "POST", "path": self.endpoint.replace("target", "other")},
                      {"type": "http", "method": "POST", "path": self.endpoint + "/read"}):
            await self.observed(scope, None, None)
            self.app.assert_awaited_with(scope, None, None)
        self.assertFalse(self.path.exists())

    async def test_duplicate_arrivals_count_even_when_first_response_is_lost(self):
        scope = {"type": "http", "method": "POST", "path": self.endpoint,
                 "headers": [(b"authorization", b"private")], "query_string": b"sensitive"}
        receive = AsyncMock()
        self.app.side_effect = [ConnectionResetError(), None]
        with self.assertRaises(ConnectionResetError):
            await self.observed(scope, receive, None)
        await self.observed(scope, receive, None)
        receive.assert_not_awaited()
        self.assertEqual(self.app.await_count, 2)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        expected = {"run_id": "abc123def456", "conversation_id": "target", "stage": "message_post"}
        self.assertEqual([json.loads(line) for line in self.path.read_text().splitlines()], [expected, expected])

    async def test_existing_receipt_or_symlink_stops_before_app(self):
        scope = {"type": "http", "method": "POST", "path": self.endpoint}
        self.path.touch(mode=0o600)
        with self.assertRaises(FileExistsError):
            await self.observed(scope, None, None)
        self.path.unlink()
        self.path.symlink_to(self.path.with_name("other"))
        with self.assertRaises(OSError):
            await self.observed(scope, None, None)
        self.app.assert_not_awaited()
