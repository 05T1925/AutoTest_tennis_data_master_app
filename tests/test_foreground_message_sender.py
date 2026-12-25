import contextlib
import importlib.util
import io
import json
import multiprocessing
import os
import shutil
import sys
import tempfile
import threading
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from scripts import send_foreground_fixture_message as sender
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


def live_fixture(root):
    value = fixture()
    log = root.resolve() / "artifacts/backend/fixture-lifecycle" / RUN / "fixture.log"
    log.parent.mkdir(mode=0o700, parents=True)
    value.update(database="tennis_mobile_e2e_fake", fixture_log=str(log))
    events = [
        {"stage": "prepared", "platform": "ios", "schema": value["schema"],
         "database": value["database"], "api_origin": value["api_origin"]},
        {"stage": "seeded", "account_count": 2, "conversation_ready": True, "database_health": "ok",
         "foreground_message": {"protocol": "fixture_intent_v1", "fixture_log": str(log),
                                "sender_user_id": SENDER, "recipient_user_id": RECIPIENT,
                                "conversation_id": CONVERSATION}},
        {"stage": "serving", "bind_host": "127.0.0.1", "port": 18084},
    ]
    log.write_text("".join(json.dumps({"run_id": RUN, **event}) + "\n" for event in events))
    log.chmod(0o600)
    return value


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


def invoke_sender(root, window, intent, output, message, mode, barrier):
    """Fresh interpreter per invocation. Count endpoint arrivals outside sender receipts."""
    os.chdir(root / window)
    script = Path.cwd() / "sender.py"
    shutil.copyfile(sender.__file__, script)
    spec = importlib.util.spec_from_file_location("window_sender", script)
    script_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script_module)
    posted = False

    def request(origin, method, path, **kwargs):
        nonlocal posted
        if path == "/api/v1/auth/phone-login":
            with (root / "events").open("a") as events:
                events.write("login\n")
            return 200, {"user": {"user_id": message["sender_user_id"]}, "access_token": "fixture-only"}
        if method == "POST" and path.endswith("/messages"):
            if mode == "after_intent":
                os._exit(51)
            with (root / "events").open("a") as events:
                events.write("message\n")
            posted = True
            if mode == "lost_response":
                os._exit(52)
            if mode == "timeout":
                raise TimeoutError()
            return 201, {"message": message}
        if method != "GET" or not path.endswith("/by-client-id/" + message["client_message_id"]):
            raise AssertionError("unexpected request")
        if mode == "before_intent":
            os._exit(50)
        if mode == "before_output" and posted:
            os._exit(53)
        if mode == "read_failure":
            return 503, {}
        if barrier is not None and not posted:
            with contextlib.suppress(threading.BrokenBarrierError):
                barrier.wait(timeout=3)
        found = (posted and mode != "timeout") or mode == "present"
        return 200, {"found": found, "message": message if found else None}

    cli = ["sender", "--fixture", str(root / "fixture.json"), "--intent", str(intent), "--output", str(output)]
    injected = partial(script_module.send_once, request=request)
    with patch.object(sys, "argv", cli), patch.object(script_module, "send_once", injected), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        sys.exit(script_module.main())


class ForegroundDispatchProcessTest(unittest.TestCase):
    def setUp(self):
        self.ctx = multiprocessing.get_context("spawn")
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.message = item()
        self.fixture = live_fixture(self.root)
        path = self.root / "fixture.json"
        path.write_text(json.dumps(self.fixture))
        path.chmod(0o600)
        for window in ("one", "two"):
            (self.root / window).mkdir(mode=0o700)

    def launch(self, window, mode, *, intent="intent.json", output="send.json", barrier=None):
        process = self.ctx.Process(target=invoke_sender,
                                   args=(self.root, window, intent, output, self.message, mode, barrier))
        process.start()
        self.addCleanup(process.close)
        self.addCleanup(process.join, timeout=3)
        self.addCleanup(process.kill)
        return process

    def finish(self, process):
        process.join(timeout=10)
        self.assertFalse(process.is_alive(), "sender subprocess timed out")
        return process.exitcode

    def counts(self):
        events = (self.root / "events").read_text().splitlines()
        return events.count("login"), events.count("message")

    def concurrent_send(self, *, shared):
        barrier = self.ctx.Barrier(2)
        intent = self.root / "shared.json" if shared else "intent.json"
        first = self.launch("one", "success", intent=intent, barrier=barrier)
        second = self.launch("two", "success", intent=intent, barrier=barrier)
        exits = sorted([self.finish(first), self.finish(second)])
        self.assertEqual(self.counts(), (2, 1), f"sender exits: {exits}")
        self.assertEqual(exits, [0, 1])

    def test_concurrent_same_intent(self):
        self.concurrent_send(shared=True)

    def test_concurrent_distinct_intents(self):
        self.concurrent_send(shared=False)

    def test_timeout_and_empty_lookup_cannot_resend_from_new_window(self):
        self.assertEqual(self.finish(self.launch("one", "timeout")), 1)
        second = self.finish(self.launch("two", "success", intent="other.json", output="other-result.json"))
        self.assertEqual(self.counts(), (2, 1), f"second exit: {second}")
        self.assertEqual(second, 1)
        report = json.loads((self.root / "two/other-result.json").read_text())
        self.assertEqual(report["send_attempts"], 0)
        self.assertEqual(report["business_result"], "message_absent")

    def test_exit_before_intent_allows_first_attempt(self):
        self.assertEqual(self.finish(self.launch("one", "before_intent")), 50)
        self.assertEqual(self.counts(), (1, 0))
        self.assertEqual(self.finish(self.launch("two", "success")), 0)
        self.assertEqual(self.counts(), (2, 1))

    def test_exit_after_intent_with_negative_recovery_never_posts(self):
        self.assertEqual(self.finish(self.launch("one", "after_intent")), 51)
        self.assertEqual(self.finish(self.launch("two", "success")), 1)
        self.assertEqual(self.counts(), (2, 0))
        recovered = json.loads((self.root / "two/send.json").read_text())
        self.assertEqual(recovered["send_attempts"], 0)
        self.assertIsNone(recovered["original_dispatch"])

    def test_lost_response_then_failed_and_successful_recovery(self):
        self.assertEqual(self.finish(self.launch("one", "lost_response")), 52)
        self.assertEqual(self.finish(self.launch("two", "read_failure")), 1)
        failed = json.loads((self.root / "two/send.json").read_text())
        self.assertEqual(failed["business_result"], "readback_failed")
        self.assertEqual(self.finish(self.launch("two", "present", output="recovery.json")), 1)
        recovered = json.loads((self.root / "two/recovery.json").read_text())
        self.assertEqual(recovered["overall"], "inconclusive_http_unknown_state_confirmed")
        self.assertEqual(recovered["message_id"], self.message["message_id"])
        self.assertEqual(self.counts(), (3, 1))

    def test_exit_after_response_keeps_original_http_and_id_without_resend(self):
        self.assertEqual(self.finish(self.launch("one", "before_output")), 53)
        self.assertFalse((self.root / "one/send.json").exists())
        original_id = self.message["message_id"]
        self.message["message_id"] = str(uuid4())
        self.assertEqual(self.finish(self.launch("two", "present")), 1)
        recovered = json.loads((self.root / "two/send.json").read_text())
        self.assertEqual(recovered["original_dispatch"]["http_status"], 201)
        self.assertEqual(recovered["original_dispatch"]["message_id"], original_id)
        self.assertEqual(recovered["business_result"], "message_id_mismatch")
        self.assertEqual(recovered["send_attempts"], 0)
        self.assertEqual(self.counts(), (2, 1))


class ForegroundMessageSenderTest(unittest.TestCase):
    def send(self, request):
        with tempfile.TemporaryDirectory() as directory:
            return send_once(live_fixture(Path(directory)), request=request, intent_path=Path(directory) / "intent.json")

    def test_missing_intent_path_prevents_any_request(self):
        request = Mock(return_value=(503, {}))
        with self.assertRaisesRegex(SendError, "intent_path_required"):
            send_once(fixture(), request=request)
        request.assert_not_called()

    def test_intent_reads_and_publication_reject_symlinked_ancestor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target"
            (target / "nested").mkdir(mode=0o700, parents=True)
            link = root / "link"
            link.symlink_to(target, target_is_directory=True)
            marker = sender.intent_payload(
                origin=fixture()["api_origin"], run_id=RUN, schema=f"test_mobile_{RUN}",
                conversation_id=CONVERSATION, sender_id=SENDER,
                body=f"ios-foreground-{RUN}", client_id=f"autotest-ios-foreground-{RUN}")
            alias = link / "nested/intent.json"
            with self.assertRaisesRegex(SendError, "symlink"):
                sender.write_intent(alias, marker)
            sender.write_intent(target / "nested/intent.json", marker)
            with self.assertRaisesRegex(SendError, "symlink"):
                sender.read_intent(alias, marker)

    def test_legacy_fixture_requires_prior_intent_and_only_recovers(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        intent = root / "old.json"
        request = Mock(side_effect=[(200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}),
                                    (200, {"found": False, "message": None})])
        legacy = fixture()
        with self.assertRaises(SendError):
            send_once(legacy, request=request, intent_path=intent)
        request.assert_not_called()
        sender.write_intent(intent, sender.intent_payload(
            origin=legacy["api_origin"], run_id=RUN, schema=legacy["schema"], conversation_id=CONVERSATION,
            sender_id=SENDER, body=f"ios-foreground-{RUN}", client_id=f"autotest-ios-foreground-{RUN}"))
        report = send_once(legacy, request=request, intent_path=intent)
        self.assertEqual(report["send_attempts"], 0)
        self.assertEqual(set(report["by_client_id"]), {"recovery"})
        self.assertEqual(request.call_count, 2)

    def test_explicit_legacy_intent_also_blocks_subsequent_fresh_alias_on_current_fixture(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        value = live_fixture(root)
        intent = root / "old.json"
        sender.write_intent(intent, sender.intent_payload(
            origin=value["api_origin"], run_id=RUN, schema=value["schema"], conversation_id=CONVERSATION,
            sender_id=SENDER, body=f"ios-foreground-{RUN}", client_id=f"autotest-ios-foreground-{RUN}"))
        for alias in (intent, root / "new.json"):
            request = Mock(side_effect=[(200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}),
                                        (200, {"found": False, "message": None})])
            recovered = send_once(value, request=request, intent_path=alias)
            self.assertEqual(recovered["send_attempts"], 0)
            self.assertEqual(set(recovered["by_client_id"]), {"recovery"})

    def test_arrival_without_intent_stops_a_new_window_even_if_lookup_is_empty(self):
        arrival = {"run_id": RUN, "conversation_id": CONVERSATION, "stage": "message_post"}
        for timing in ("before_login", "during_preflight", "empty_file", "broken_link"):
            with self.subTest(timing=timing), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                value = live_fixture(root)
                arrivals = Path(value["fixture_log"]).with_name("message-posts.jsonl")
                if timing == "before_login":
                    sender.write_receipt(arrivals, arrival)
                elif timing == "empty_file":
                    arrivals.touch(mode=0o600)
                elif timing == "broken_link":
                    arrivals.symlink_to(root / "missing")
                calls = []

                def request(origin, method, path, **kwargs):
                    if path.endswith("/phone-login"):
                        calls.append("login")
                        return 200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}
                    if method == "GET":
                        calls.append("lookup")
                        if timing == "during_preflight" and not arrivals.exists():
                            sender.write_receipt(arrivals, arrival)
                        return 200, {"found": False, "message": None}
                    calls.append("message_post")
                    raise TimeoutError()

                with self.assertRaises(SendError):
                    send_once(value, request=request, intent_path=root / "new-window" / "intent.json")
                self.assertEqual(calls, ["login", "lookup"] if timing == "during_preflight" else [])

    def test_first_positive_lookup_after_timeout_binds_id_across_windows(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        value = live_fixture(root)
        sent = item()
        login = (200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"})
        first = Mock(side_effect=[login, (200, {"found": False, "message": None}), TimeoutError(),
                                  (200, {"found": True, "message": sent})])
        result = send_once(value, request=first, intent_path=root / "first.json")
        self.assertEqual(result["message_id"], sent["message_id"])
        second = Mock(side_effect=[login, (200, {"found": True, "message": item()})])
        recovered = send_once(value, request=second, intent_path=root / "second.json")
        self.assertEqual(recovered["business_result"], "message_id_mismatch")
        self.assertEqual(recovered["message_id"], sent["message_id"])
        self.assertEqual(recovered["send_attempts"], 0)

    def test_preflight_hit_or_broken_response_cannot_be_retried_under_new_alias(self):
        sent = item()
        login = (200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"})
        absent = (200, {"found": False, "message": None})
        present = (200, {"found": True, "message": sent})
        cases = ([present], [sender.InvalidResponse(200)], [absent, sender.InvalidResponse(201), absent])
        for responses in cases:
            with self.subTest(responses=responses), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                value = live_fixture(root)
                initial = Mock(side_effect=[login, *responses])
                first = send_once(value, request=initial, intent_path=root / "first.json")
                self.assertEqual(first["overall"], "failed")
                restart = Mock(side_effect=[login, absent])
                recovery = send_once(value, request=restart, intent_path=root / "other.json")
                self.assertEqual(recovery["send_attempts"], 0)
                self.assertEqual(set(recovery["by_client_id"]), {"recovery"})
                if len(responses) == 1:
                    self.assertEqual(recovery["http_result"], "not_attempted")
                    self.assertEqual(recovery["message_id"], first["message_id"])
                else:
                    self.assertEqual(recovery["original_dispatch"]["response_validation"], "invalid_json")

    def test_alias_cannot_use_another_lifecycle_evidence_slot(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        value = live_fixture(root)
        lifecycle = Path(value["fixture_log"]).parent
        request = Mock()
        for name in ("message-foreground-dispatch.json", "message-foreground-observed.json", "dispatch.json",
                     "activity-delete-intent.json"):
            with self.subTest(name=name), self.assertRaises(SendError):
                send_once(value, request=request, intent_path=lifecycle / name)
        request.assert_not_called()
        sent = item()
        calls = Mock(side_effect=[(200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"}),
                                  (200, {"found": False, "message": None}), (201, {"message": sent}),
                                  (200, {"found": True, "message": sent})])
        marker = lifecycle / "message-foreground-intent.json"
        self.assertEqual(send_once(value, request=calls, intent_path=marker)["overall"], "passed")

    def test_missing_admission_torn_log_wrong_identity_or_ended_run_blocks_login(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        value = live_fixture(root)
        log = Path(value["fixture_log"])
        data = log.read_text()
        events = [json.loads(line) for line in data.splitlines()]
        del events[1]["foreground_message"]
        for invalid in ("".join(json.dumps(event) + "\n" for event in events), data[:-3],
                        data.replace(RECIPIENT, str(uuid4())), data.replace(CONVERSATION, str(uuid4())),
                        data.replace(str(log), "/other/fixture.log"), data.replace(RUN, "012345abcdef"),
                        data + json.dumps({"run_id": RUN, "stage": "teardown_verified"}) + "\n"):
            request = Mock()
            log.write_text(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(SendError):
                send_once(value, request=request, intent_path=root / "other.json")
            request.assert_not_called()

    def test_private_lifecycle_intent_and_explicit_alias_cannot_be_substituted(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        value = live_fixture(root)
        log = Path(value["fixture_log"])
        marker = log.with_name("message-foreground-intent.json")
        alias = root / "intent.json"
        request = Mock()
        for path in (alias, marker):
            path.symlink_to(root / "missing")
            with self.assertRaises(SendError):
                send_once(value, request=request, intent_path=alias)
            path.unlink()
            path.write_text(json.dumps({"run_id": "012345abcdef"}))
            path.chmod(0o600)
            with self.assertRaises(SendError):
                send_once(value, request=request, intent_path=alias)
            path.unlink()
        for path in (log, log.parent):
            mode = path.stat().st_mode
            path.chmod(mode | 0o044)
            with self.assertRaises(SendError):
                send_once(value, request=request, intent_path=alias)
            path.chmod(mode)
        original_log = log.rename(log.with_name("original.log"))
        log.symlink_to(original_log)
        with self.assertRaises(SendError):
            send_once(value, request=request, intent_path=alias)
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
            value = live_fixture(Path(directory))
            with patch("scripts.send_foreground_fixture_message.os.fsync", side_effect=OSError()), self.assertRaises(OSError):
                send_once(value, request=request, intent_path=intent)
            self.assertEqual(request.call_count, 2)
            self.assertFalse(intent.exists())
            log = Path(value["fixture_log"])
            self.assertEqual(list(log.parent.iterdir()), [log])

    def test_existing_intent_with_negative_recovery_never_sends_again(self):
        login = (200, {"user": {"user_id": SENDER}, "access_token": "fixture-only"})
        absent = (200, {"found": False, "message": None})
        with tempfile.TemporaryDirectory() as directory:
            intent = Path(directory) / "intent.json"
            value = live_fixture(Path(directory))
            first = Mock(side_effect=[login, absent, TimeoutError(), absent])
            send_once(value, request=first, intent_path=intent)
            restart = Mock(side_effect=[login, absent])
            result = send_once(value, request=restart, intent_path=intent)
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

        malformed_id = {**sent, "message_id": "message-without-a-uuid"}
        for response, readback in ((malformed_id, sent), (sent, malformed_id), (malformed_id, malformed_id)):
            with self.subTest(malformed_uuid=response is malformed_id):
                request = Mock(side_effect=[login, (200, {"found": False, "message": None}),
                                            (201, {"message": response}), (200, {"found": True, "message": readback})])
                result = self.send(request)
                self.assertNotEqual(result["overall"], "passed")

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
            value = live_fixture(Path(directory))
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

            first = send_once(value, request=first_request, intent_path=intent)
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
            recovered = send_once(value, request=second_request, intent_path=intent)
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
