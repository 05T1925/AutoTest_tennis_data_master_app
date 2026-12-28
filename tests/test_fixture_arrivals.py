import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adapters/tennis_backend"))
from mobile_message_fixture import observe_activity_requests, observe_message_posts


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


class ActivityFixtureArrivalTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "activity-arrivals.jsonl"
        self.app = AsyncMock()
        self.observed = observe_activity_requests(self.app, root, "abc123def456")

    async def test_server_response_is_durable_when_final_body_becomes_visible(self):
        endpoint = "/api/v1/tennis-activities/activity-1"

        async def serve(scope, receive, send):
            await send({"type": "http.response.start", "status": 200})
            await send({"type": "http.response.body", "body": b'{"tennis_activity_id":', "more_body": True})
            await send({"type": "http.response.body", "body": b'"activity-2"}'})

        async def observe(message):
            events = [json.loads(line) for line in self.path.read_text().splitlines()]
            if message["type"] == "http.response.body" and not message.get("more_body"):
                self.assertEqual([row["activity_id"] for row in events], ["activity-1", "activity-2"])
            else:
                self.assertEqual(len(events), 1)

        self.app.side_effect = serve
        await self.observed({"type": "http", "method": "DELETE", "path": endpoint}, None, observe)

    async def test_incomplete_response_leaves_only_the_arrival(self):
        self.app.side_effect = ConnectionResetError()
        with self.assertRaises(ConnectionResetError):
            await self.observed({"type": "http", "method": "POST", "path": "/api/v1/tennis-activities"}, None, None)
        self.assertEqual(json.loads(self.path.read_text())["stage"], "activity_arrival")

    async def test_create_and_delete_record_arrival_before_response_and_capture_identity(self):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 201})
            await send({"type": "http.response.body", "body": b'{"tennis_activity_id":"activity-1"}'})
        self.app.side_effect = app
        start = {"type": "http.response.start", "status": 200}
        await self.observed({"type": "http", "method": "POST", "path": "/api/v1/tennis-activities",
                             "headers": [(b"x-request-id", b"save-request")]}, None, AsyncMock())
        async def delete_app(scope, receive, send):
            await send(start)
            await send({"type": "http.response.body", "body": b'{"tennis_activity_id":"activity-1"}'})
        self.app.side_effect = delete_app
        await self.observed({"type": "http", "method": "DELETE",
                             "path": "/api/v1/tennis-activities/activity-1", "headers": []}, None, AsyncMock())
        events = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertEqual([event["stage"] for event in events], [
            "activity_arrival", "activity_response", "activity_arrival", "activity_response",
        ])
        self.assertEqual([event["operation"] for event in events[::2]], ["create", "delete"])
        self.assertEqual(events[1]["activity_id"], "activity-1")
        self.assertEqual(events[2]["activity_id"], "activity-1")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    async def test_non_activity_paths_and_invalid_post_shape_are_not_counted(self):
        for scope in ({"type": "http", "method": "POST", "path": "/api/v1/tennis-activities/activity-1"},
                      {"type": "http", "method": "GET", "path": "/api/v1/tennis-activities"},
                      {"type": "websocket", "method": "POST", "path": "/api/v1/tennis-activities"}):
            await self.observed(scope, None, None)
        self.assertFalse(self.path.exists())

    async def test_auth_events_are_separate_and_exclude_private_inputs(self):
        for path in ('phone-login', 'logout', 'refresh', 'other'):
            await self.observed({'type': 'http', 'method': 'POST', 'path': '/api/v1/auth/' + path,
                                 'headers': [(b'authorization', b'private')]}, None, AsyncMock())
        self.assertFalse(self.path.exists())
        events = self.path.with_name('auth-arrivals.jsonl').read_text().splitlines()
        self.assertEqual([json.loads(line) for line in events], [
            {'run_id': 'abc123def456', 'stage': 'auth_arrival', 'operation': op}
            for op in ('phone-login', 'logout', 'refresh')])
