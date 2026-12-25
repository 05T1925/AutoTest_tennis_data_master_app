import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from scripts.send_foreground_fixture_message import SendError, send_once, validate_fixture


RUN = "abc123def456"
CONVERSATION = str(uuid4())
SENDER = str(uuid4())
RECIPIENT = str(uuid4())


def fixture():
    return {
        "run_id": RUN,
        "schema": f"test_mobile_{RUN}",
        "platform": "ios",
        "api_origin": "http://127.0.0.1:18084",
        "conversation_id": CONVERSATION,
        "accounts": {
            "A": {"phone": "12025550101", "user_id": SENDER},
            "B": {"phone": "12025550102", "user_id": RECIPIENT},
        },
        "code": "000000",
    }


def item():
    return {
        "message_id": str(uuid4()),
        "client_message_id": f"autotest-ios-foreground-{RUN}",
        "conversation_id": CONVERSATION,
        "sender_user_id": SENDER,
        "message_type": "text",
        "text_content": f"ios-foreground-{RUN}",
        "status": "sent",
        "deleted_at": None,
    }


class ForegroundMessageSenderTest(unittest.TestCase):
    def send(self, request):
        with tempfile.TemporaryDirectory() as directory:
            return send_once(fixture(), request=request, intent_path=Path(directory) / "intent.json")

    def test_missing_intent_path_prevents_any_request(self):
        request = Mock(return_value=(503, {}))
        with self.assertRaisesRegex(SendError, "intent_path_required"):
            send_once(fixture(), request=request)
        request.assert_not_called()

    def test_ambiguous_preflight_never_authorizes_post(self):
        login = (200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"})
        for before in ({"items": []}, {"found": False}, {"found": False, "message": item()},
                       {"found": False, "message": None, "items": []}, {"found": True, "message": None},
                       {"found": False, "message": None, "messages": [item()]},
                       {"found": False, "message": None, "event_id": "event"}):
            with self.subTest(before=before):
                request = Mock(side_effect=[login, (200, before), (201, {}), (200, before)])
                result = self.send(request)
                self.assertEqual(request.call_count, 2)
                self.assertEqual(result["send_attempts"], 0)
                self.assertEqual(result["business_result"], "preflight_read_failed")

    def test_intent_sync_failure_stops_before_post_and_cleans_temporary_file(self):
        login = (200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"})
        request = Mock(side_effect=[login, (200, {"found": False, "message": None})])
        with tempfile.TemporaryDirectory() as directory:
            intent = Path(directory) / "intent.json"
            with patch("scripts.send_foreground_fixture_message.os.fsync", side_effect=OSError()), self.assertRaises(OSError):
                send_once(fixture(), request=request, intent_path=intent)
            self.assertEqual(request.call_count, 2)
            self.assertEqual(list(intent.parent.iterdir()), [])

    def test_existing_intent_with_negative_recovery_never_sends_again(self):
        login = (200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"})
        absent = (200, {"found": False, "message": None})
        with tempfile.TemporaryDirectory() as directory:
            intent = Path(directory) / "intent.json"
            first = Mock(side_effect=[login, absent, TimeoutError(), absent])
            send_once(fixture(), request=first, intent_path=intent)
            restart = Mock(side_effect=[login, absent])
            result = send_once(fixture(), request=restart, intent_path=intent)
            self.assertEqual(restart.call_args.args[1], "GET")
            self.assertEqual(result["send_attempts"], 0)
            self.assertEqual(result["business_result"], "message_absent")
            self.assertNotEqual(result["overall"], "passed")

    def test_missing_soft_delete_or_malformed_message_id_fails_both_checks(self):
        sent = item()
        login = (200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"})
        for field in ("deleted_at", "message_id"):
            malformed = sent.copy()
            if field == "deleted_at":
                del malformed[field]
            else:
                malformed[field] = [sent[field]]
            for response, readback in ((malformed, sent), (sent, malformed)):
                with self.subTest(field=field, bad_response=response is malformed):
                    request = Mock(side_effect=[login, (200, {"found": False, "message": None}),
                                                (201, {"message": response}), (200, {"found": True, "message": readback})])
                    result = self.send(request)
                    self.assertNotEqual(result["overall"], "passed")
                    if response is malformed:
                        self.assertEqual(result["response_validation"], "mismatch")
                    else:
                        self.assertEqual(result["business_result"], "identity_or_content_mismatch")

    def test_confirmed_single_send_and_readback_passes(self):
        sent = item()
        calls = []

        def request(origin, method, path, *, payload=None, token=None):
            calls.append((method, path, payload, token))
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "GET":
                found = len([call for call in calls if call[0] == "POST" and call[1] != "/api/v1/auth/phone-login"]) != 0
                return 200, {"found": found, "message": sent if found else None}
            return 201, {"message": sent}

        result = self.send(request)
        self.assertEqual(result["by_client_id"]["preflight"], {"http_status": 200, "found": False})
        self.assertEqual(result["by_client_id"]["post_write"]["message_id"], sent["message_id"])
        self.assertEqual(result["overall"], "passed")
        self.assertEqual(result["http_result"], "confirmed_success")
        self.assertEqual(result["business_result"], "message_present_once")
        self.assertEqual(result["send_attempts"], 1)
        self.assertEqual(sum(method == "POST" and path.endswith("/messages") for method, path, _, _ in calls), 1)
        self.assertTrue(all(
            path.endswith(f"/messages/by-client-id/autotest-ios-foreground-{RUN}")
            for method, path, _, _ in calls if method == "GET"))
        self.assertNotIn("fixture-only", str(result))

    def test_timeout_then_readback_confirms_state_without_claiming_http_success(self):
        sent = item()
        post_calls = 0

        def request(origin, method, path, *, payload=None, token=None):
            nonlocal post_calls
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "POST":
                post_calls += 1
                raise TimeoutError()
            return 200, {"found": post_calls != 0, "message": sent if post_calls else None}

        result = self.send(request)
        self.assertEqual(result["by_client_id"]["recovery"]["message_id"], sent["message_id"])
        self.assertEqual(post_calls, 1)
        self.assertEqual(result["http_result"], "response_unknown")
        self.assertEqual(result["business_result"], "message_present_once")
        self.assertEqual(result["overall"], "inconclusive_http_unknown_state_confirmed")

    def test_timeout_without_readback_never_retries_or_passes(self):
        post_calls = 0

        def request(origin, method, path, *, payload=None, token=None):
            nonlocal post_calls
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "POST":
                post_calls += 1
                raise TimeoutError()
            return 200, {"found": False, "message": None}

        result = self.send(request)
        self.assertEqual(post_calls, 1)
        self.assertEqual(result["http_result"], "response_unknown")
        self.assertEqual(result["business_result"], "message_absent")
        self.assertNotEqual(result["overall"], "passed")

    def test_write_once_intent_precedes_post_and_existing_intent_only_recovers(self):
        sent = item()
        with tempfile.TemporaryDirectory() as directory:
            intent = Path(directory) / "intent.json"
            first_calls = []
            posted = False

            def first_request(origin, method, path, *, payload=None, token=None):
                nonlocal posted
                first_calls.append((method, path))
                if path == "/api/v1/auth/phone-login":
                    return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
                if method == "GET":
                    return 200, {"found": posted, "message": sent if posted else None}
                self.assertTrue(intent.is_file(), "intent must exist before message POST")
                self.assertEqual(intent.stat().st_mode & 0o777, 0o600)
                value = json.loads(intent.read_text())
                self.assertEqual(value["send_outcome"], "unknown")
                self.assertEqual(value["client_message_id"], sent["client_message_id"])
                self.assertNotIn("000000", intent.read_text())
                posted = True
                return 201, {"message": sent}

            first = send_once(fixture(), request=first_request, intent_path=intent)
            self.assertEqual(first["overall"], "passed")
            self.assertEqual(sum(method == "POST" and path.endswith("/messages") for method, path in first_calls), 1)

            second_calls = []

            def second_request(origin, method, path, *, payload=None, token=None):
                second_calls.append((method, path))
                if path == "/api/v1/auth/phone-login":
                    return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
                self.assertEqual(method, "GET")
                self.assertTrue(path.endswith(
                    f"/messages/by-client-id/autotest-ios-foreground-{RUN}"))
                return 200, {"found": True, "message": sent}

            original = intent.read_bytes()
            recovered = send_once(fixture(), request=second_request, intent_path=intent)
            self.assertEqual(intent.read_bytes(), original)
            self.assertEqual(set(recovered["by_client_id"]), {"recovery"})
            self.assertEqual(recovered["intent"], "recovery_only")
            self.assertEqual(recovered["overall"], "inconclusive_http_unknown_state_confirmed")
            self.assertEqual(recovered["send_attempts"], 0)
            self.assertEqual(sum(method == "POST" and path.endswith("/messages") for method, path in second_calls), 0)

    def test_response_and_readback_message_ids_must_match(self):
        response = item()
        readback = {**response, "message_id": str(uuid4())}
        posts = 0

        def request(origin, method, path, *, payload=None, token=None):
            nonlocal posts
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "POST":
                posts += 1
                return 201, {"message": response}
            return 200, {"found": posts != 0, "message": readback if posts else None}

        result = self.send(request)
        self.assertEqual(posts, 1)
        self.assertEqual(result["business_result"], "message_id_mismatch")
        self.assertNotEqual(result["overall"], "passed")

    def test_non_sent_or_deleted_readback_never_passes(self):
        for change in ({"status": "failed"}, {"deleted_at": "2026-01-01T00:00:00Z"}):
            with self.subTest(change=change):
                response = item()
                readback = {**response, **change}
                posts = 0

                def request(origin, method, path, *, payload=None, token=None):
                    nonlocal posts
                    if path == "/api/v1/auth/phone-login":
                        return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
                    if method == "POST":
                        posts += 1
                        return 201, {"message": response}
                    return 200, {"found": posts != 0, "message": readback if posts else None}

                result = self.send(request)
                self.assertEqual(result["business_result"], "identity_or_content_mismatch")
                self.assertNotEqual(result["overall"], "passed")

    def test_wrong_client_id_from_by_client_id_stops_before_post(self):
        sent = item()
        wrong = {**sent, "client_message_id": "other-run-client-id"}
        posts = 0

        def request(origin, method, path, *, payload=None, token=None):
            nonlocal posts
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "POST":
                posts += 1
                return 201, {"message": sent}
            return 200, {"found": True, "message": wrong}

        result = self.send(request)
        self.assertEqual(posts, 0)
        self.assertEqual(result["business_result"], "identity_or_content_mismatch")

    def test_existing_run_message_blocks_a_second_post(self):
        sent = item()
        posts = []

        def request(origin, method, path, *, payload=None, token=None):
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "POST":
                posts.append(payload)
                return 201, {"message": sent}
            return 200, {"found": True, "message": sent}

        result = self.send(request)
        self.assertEqual(posts, [])
        self.assertEqual(result["send_attempts"], 0)
        self.assertEqual(result["business_result"], "run_message_already_present")

    def test_multiple_matching_rows_fail_without_a_second_send(self):
        sent = item()
        posts = 0

        def request(origin, method, path, *, payload=None, token=None):
            nonlocal posts
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "POST":
                posts += 1
                return 201, {"message": sent}
            if posts == 0:
                return 200, {"found": False, "message": None}
            return 200, {"items": [sent, {**sent, "message_id": str(uuid4())}]}

        result = self.send(request)
        self.assertEqual(posts, 1)
        self.assertEqual(result["business_result"], "readback_failed")
        self.assertNotEqual(result["overall"], "passed")

    def test_preflight_read_failure_prevents_post(self):
        posts = []

        def request(origin, method, path, *, payload=None, token=None):
            if path == "/api/v1/auth/phone-login":
                return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
            if method == "POST":
                posts.append(payload)
                return 201, {"message": item()}
            raise OSError()

        result = self.send(request)
        self.assertEqual(posts, [])
        self.assertEqual(result["send_attempts"], 0)
        self.assertEqual(result["business_result"], "preflight_read_unknown")

    def test_fixture_must_be_private_ios_loopback_and_role_separated(self):
        value = fixture()
        value["api_origin"] = "http://example.test:18084"
        with self.assertRaisesRegex(SendError, "not_loopback"):
            validate_fixture(value)
        value = fixture()
        value["accounts"]["B"]["user_id"] = SENDER
        with self.assertRaisesRegex(SendError, "roles_overlap"):
            validate_fixture(value)
        value = fixture()
        value["platform"] = "android"
        with self.assertRaisesRegex(SendError, "identity_or_platform"):
            validate_fixture(value)


if __name__ == "__main__":
    unittest.main()
