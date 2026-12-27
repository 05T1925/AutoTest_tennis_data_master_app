import json
import multiprocessing
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from scripts import run_recovery_message as runner

from scripts.artifact_index import EvidenceError, canonical, digest, validate_index, write_exclusive
from scripts.verify_foreground_fixture_message import classify_rows
from scripts.send_foreground_fixture_message import SendError, send_once
from scripts.process_recovery import inspect_recovery, recover
from scripts.recovery_message_adapter import RecoveryMessageAdapter, manifest_for_message, record_read_only_lookup


class FakeMessageAPI:
    def __init__(self, fixture, *, lose_response=False):
        self.fixture = fixture
        self.lose_response = lose_response
        self.posts = 0
        self.preflight_error = False
        self.lookup_error = False
        self.gets = 0
        self.message = None
        self.requests = []
        self.post_log = Path(fixture["fixture_log"]).parent / "message-posts.jsonl"

    def __call__(self, origin, method, path, *, payload=None, token=None, timeout=5):
        self.requests.append((method, path))
        if path == "/api/v1/auth/phone-login":
            return 200, {"user": {"user_id": self.fixture["accounts"]["A"]["user_id"]},
                         "access_token": uuid4().hex}
        if method == "GET" and "/by-client-id/" in path:
            self.gets += 1
            if self.preflight_error or self.lookup_error and self.posts:
                return 503, {}
            if self.post_log.exists():
                self.message = json.loads(self.post_log.read_bytes().splitlines()[0])
            return 200, {"found": self.message is not None, "message": self.message}
        if method == "POST" and path.endswith("/messages"):
            lifecycle = Path(self.fixture["fixture_log"]).parent
            claim = json.loads((lifecycle / "recovery-owner.json").read_bytes())
            intent = Path(claim["run_dir"]) / "intent.json"
            if (intent.stat().st_mode & 0o777 != 0o600 or json.loads(intent.read_bytes())["identity"] != claim["identity"]
                    or not (lifecycle / "message-foreground-intent.json").is_file()):
                raise AssertionError("intent must precede dispatch")
            self.posts += 1
            self.message = {
                "message_id": str(uuid4()),
                "client_message_id": payload["client_message_id"],
                "conversation_id": self.fixture["conversation_id"],
                "sender_user_id": self.fixture["accounts"]["A"]["user_id"],
                "message_type": "text",
                "text_content": payload["text_content"],
                "status": "sent",
                "deleted_at": None,
            }
            with self.post_log.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(self.message) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            if self.lose_response:
                raise TimeoutError("synthetic response dropped after service commit")
            return 201, {"message": self.message}
        raise AssertionError(f"unexpected fake API request {method} {path}")


class RecoveryMessageAdapterTests(unittest.TestCase):
    def setUp(self):
        retained = os.environ.get("AUTOTEST_RECOVERY_MESSAGE_ARTIFACTS")
        if retained:
            self.root = Path(retained).resolve() / self._testMethodName
            self.root.mkdir(mode=0o700, parents=True, exist_ok=False)
        else:
            self.temporary = tempfile.TemporaryDirectory()
            self.addCleanup(self.temporary.cleanup)
            self.root = Path(self.temporary.name).resolve()
        self.run_id = uuid4().hex[:12]
        self.conversation = str(uuid4())
        self.sender_id = str(uuid4())
        self.recipient_id = str(uuid4())
        self.fixture = self.make_fixture()
        self.run_dir = self.root / "artifacts" / "run"
        self.adapter = RecoveryMessageAdapter(self.run_dir, manifest_for_message(
            fixture=self.fixture, product_commit="a" * 40, autotest_commit="b" * 40,
            build_id="c" * 64, device="offline-device-B", level="substitute"))
        self.api = FakeMessageAPI(self.fixture)

    def make_fixture(self):
        fixture_log = (self.root / "product" / "artifacts" / "backend" / "fixture-lifecycle"
                       / self.run_id / "fixture.log")
        fixture_log.parent.mkdir(mode=0o700, parents=True)
        fixture = {
            "run_id": self.run_id,
            "schema": "test_mobile_" + self.run_id,
            "database": "tennis_mobile_e2e_fake",
            "platform": "ios",
            "api_origin": "http://127.0.0.1:18084",
            "conversation_id": self.conversation,
            "fixture_log": str(fixture_log),
            "accounts": {
                "A": {"phone": "1" + "0" * 10, "user_id": self.sender_id},
                "B": {"phone": "1" + "0" * 9 + "1", "user_id": self.recipient_id},
            },
            "code": f"{secrets.randbelow(10**6):06d}",
        }
        events = [
            {"run_id": self.run_id, "stage": "prepared", "schema": fixture["schema"],
             "platform": "ios", "database": fixture["database"], "api_origin": fixture["api_origin"]},
            {"run_id": self.run_id, "stage": "seeded", "account_count": 2,
             "conversation_ready": True, "database_health": "ok",
             "foreground_message": {"protocol": "fixture_intent_v1", "fixture_log": str(fixture_log),
                 "sender_user_id": self.sender_id, "recipient_user_id": self.recipient_id,
                 "conversation_id": self.conversation}},
            {"run_id": self.run_id, "stage": "serving", "bind_host": "127.0.0.1", "port": 18084},
        ]
        fixture_log.write_text("".join(json.dumps(event) + "\n" for event in events))
        fixture_log.chmod(0o600)
        return fixture

    def junit(self, stage, *, passed=True):
        identity = self.adapter.identity
        properties = "".join(
            f'<property name="{key}" value="{value}"/>'
            for key, value in identity.items() if isinstance(value, str)
        )
        properties += f'<property name="stage" value="{stage}"/>'
        properties += f'<property name="identity_sha256" value="{digest(canonical(identity))}"/>'
        flow = "maestro/ios-message-b-ready.yaml" if stage == "b-ready" else "maestro/message/b-receive.yaml"
        outcome = "SUCCESS" if passed else "ERROR"
        failure = "" if passed else "<failure message=\"B did not receive\"/>"
        return (f'<testsuite tests="1" failures="{int(not passed)}" errors="0" skipped="0" '
                'device="iOS Simulator - offline-device-B"><properties>' + properties + '</properties>'
                f'<testcase file="{flow}" name="receive" status="{outcome}">'
                + failure + '</testcase></testsuite>\n').encode()

    def execute_adapter(self, api, *, receive_status="passed", verifier_ok=True, cleanup_ok=True,
                        override=None, checkpoint=lambda name: None, failed_junit=False, cleanup_error=False):
        def ready():
            return {"status": "passed", "identity": self.adapter.identity, "junit": self.junit("b-ready"),
                    **(override or {})}

        def receive(send_report):
            message = json.loads(api.post_log.read_bytes().splitlines()[0])
            self.assertEqual(message["message_id"], send_report["message_id"])
            return {"status": receive_status, "identity": self.adapter.identity, "message_id": message["message_id"],
                    "junit": self.junit("b-receive", passed=receive_status == "passed" and not failed_junit)}

        def verifier(message_id):
            message = json.loads(api.post_log.read_bytes().splitlines()[0])
            checkpoint("verifier_running")
            fields = ("message_id", "client_message_id", "sender_user_id", "conversation_id",
                      "message_type", "status", "text_content", "deleted_at")
            receipt = classify_rows(self.fixture, [self.sender_id, self.recipient_id],
                                    [tuple(message[k] for k in fields)], expected_message_id=message_id)
            if not verifier_ok:
                receipt["count"] = 2
            return receipt

        def cleanup():
            self.cleanup_calls = getattr(self, "cleanup_calls", 0) + 1
            resource = self.root / "fixture-resource"
            resource.unlink(missing_ok=True)
            checkpoint("cleanup_running")
            if cleanup_error:
                raise OSError("readback failed")
            return {"independent": True, "schema_absent": cleanup_ok,
                    "fixture_files_absent": not resource.exists(), "processes_stopped": True,
                    "device_lock_released": True, "write_count": self.post_count(),
                    "run_id": self.run_id, "schema": self.fixture["schema"]}

        return self.adapter.run(self.fixture, request=api, b_ready=ready, b_receive=receive,
                                verifier=verifier, cleanup=cleanup, checkpoint=checkpoint)

    def test_real_sender_call_order_seals_complete_evidence(self):
        api = self.api
        result = self.execute_adapter(api)
        self.assertEqual(result["recovery"]["status"], "passed")
        self.assertEqual((api.posts, api.gets), (1, 2))
        self.assertEqual(result["api"], "passed")
        self.assertEqual((result["ui"], result["business_verifier"], result["cleanup"]),
                         ("passed", "passed", "passed"))
        self.assertEqual(result["artifact_index"], "passed")
        events = [json.loads(line) for line in (self.run_dir / "stages.jsonl").read_text().splitlines()]
        self.assertEqual([event["stage"] for event in events if event["status"] == "running"],
                         ["fixture", "a-preflight", "b-ready", "a-send", "b-receive", "verifier", "cleanup"])
        self.assertEqual(json.loads((self.run_dir / "intent.json").read_text())["outcome"], "unknown")
        index = json.loads((self.run_dir / "artifact-index.json").read_text())
        self.assertEqual(index["identity"], self.adapter.identity)
        self.assertTrue({"intent.json", "verify.log", "result.json", "b-receive.junit.xml"}
                        <= {entry["path"] for entry in index["files"]})

    def test_lost_http_response_stays_unknown_and_recovery_only_reads(self):
        api = FakeMessageAPI(self.fixture, lose_response=True)
        result = self.execute_adapter(api)
        self.assertEqual((api.posts, api.gets), (1, 2))
        self.assertEqual(result["api"], "unknown")
        self.assertEqual(result["recovery"]["status"], "unknown")
        self.assertEqual(result["recovery"]["original_outcome"], "unknown")
        self.assertEqual(result["recovery"]["business"], "passed")
        lookup = record_read_only_lookup(self.run_dir, self.fixture, uuid4().hex, request=api)
        self.assertEqual(api.gets, 3)
        self.assertTrue(api.requests[-1][1].endswith("/by-client-id/autotest-ios-foreground-" + self.run_id))
        self.assertEqual(lookup["recovery"]["status"], "unknown")
        self.assertEqual(lookup["recovery"]["business"], "passed")
        self.assertEqual(api.posts, 1)
        validate_index(self.run_dir)
        self.assertEqual(recover(self.run_dir)["status"], "unknown")
        (self.run_dir / "lookup-000002.json").write_text("{}")
        with self.assertRaisesRegex(EvidenceError, "observation changed"):
            validate_index(self.run_dir)

    def test_b_receive_failure_keeps_ui_unknown_and_never_passes_over_api_success(self):
        api = self.api
        result = self.execute_adapter(api, receive_status="failed")
        self.assertEqual(api.posts, 1)
        self.assertEqual(result["api"], "passed")
        self.assertEqual(result["ui"], "unknown")
        self.assertNotEqual(result["recovery"]["status"], "passed")
        self.assertFalse((self.run_dir / "verifier.json").exists())
        self.assertEqual(result["recovery"]["api"], "passed")
        self.assertEqual(result["recovery"]["cleanup"], "passed")

    def test_verifier_failure_remains_separate_from_cleanup_success(self):
        api = self.api
        result = self.execute_adapter(api, verifier_ok=False)
        self.assertEqual(result["ui"], "passed")
        self.assertEqual(result["business_verifier"], "failed")
        self.assertEqual(result["cleanup"], "passed")
        self.assertNotEqual(result["recovery"]["status"], "passed")
        verifier = json.loads((self.run_dir / "verifier.json").read_text())
        self.assertEqual(verifier["count"], 2)

    def test_cleanup_failure_cannot_upgrade_verified_business_to_passed(self):
        api = self.api
        result = self.execute_adapter(api, cleanup_ok=False)
        self.assertEqual(result["business_verifier"], "passed")
        self.assertEqual(result["cleanup"], "failed")
        self.assertEqual(result["recovery"]["status"], "cleanup_failed")
        self.assertEqual(json.loads((self.run_dir / "cleanup.json").read_text())["write_count"], 1)

    def test_wrong_fixture_identity_stops_before_api_or_business_write(self):
        self.fixture["schema"] = "test_mobile_aaaaaaaaaaaa"
        with self.assertRaisesRegex(SendError, "fixture_identity_or_platform_mismatch"):
            self.execute_adapter(self.api)
        self.assertEqual(self.api.requests, [])
        self.assertEqual(self.post_count(), 0)

    def test_wrong_sender_and_conversation_stop_before_api_write(self):
        for obj, key in [(self.fixture["accounts"]["A"], "user_id"), (self.fixture, "conversation_id")]:
            original = obj[key]
            obj[key] = str(uuid4())
            with self.assertRaisesRegex(EvidenceError, "fixture_business_identity_mismatch"):
                self.execute_adapter(self.api)
            obj[key] = original
        self.assertEqual(self.api.requests, [])
        self.assertEqual(self.post_count(), 0)

    def reject_ready(self, **changes):
        result = self.execute_adapter(self.api, override={"identity": {**self.adapter.identity, **changes}})
        self.assertEqual(result["ui"], "unknown")
        self.assertEqual(result["recovery"]["status"], "failed")
        self.assertEqual(self.post_count(), 0)
        self.assertFalse((self.run_dir / "intent.json").exists())

    def test_wrong_device(self):
        self.reject_ready(device_ids={"B": "foreign"})

    def test_wrong_build(self):
        self.reject_ready(build_id="d" * 64)

    def test_wrong_run(self):
        self.reject_ready(run_id=uuid4().hex[:12])

    def test_wrong_lifecycle(self):
        self.reject_ready(fixture_id="e" * 64)

    def test_failed_junit_contradicts_success(self):
        result = self.execute_adapter(self.api, failed_junit=True)
        self.assertEqual((result["ui"], result["recovery"]["status"]), ("unknown", "failed"))
        self.assertTrue((self.run_dir / "b-receive.junit.xml").exists())

    def test_legacy_sender_cannot_bypass_owner_after_failed_ready(self):
        self.reject_ready(request_id=str(uuid4()))
        with self.assertRaisesRegex(SendError, "owner"):
            send_once(self.fixture, request=self.api, intent_path=self.root / "other-window.json")
        self.assertEqual(self.post_count(), 0)

    def test_ambiguous_recovery_message_is_rejected(self):
        self.api.lose_response = True
        self.execute_adapter(self.api)
        def foreign(origin, method, path, **options):
            self.assertEqual(method, "GET")
            status, response = self.api(origin, method, path, **options)
            response["message"]["conversation_id"] = str(uuid4())
            return status, response

        record = record_read_only_lookup(self.run_dir, self.fixture, uuid4().hex, request=foreign)
        self.assertEqual(record["recovery"]["status"], "failed")
        self.assertEqual(self.post_count(), 1)

    def test_cleanup_exception_is_never_retried(self):
        result = self.execute_adapter(self.api, cleanup_error=True)
        self.assertEqual(self.cleanup_calls, 1)
        self.assertEqual(result["recovery"]["status"], "cleanup_failed")
        self.assertEqual(result["business_verifier"], "passed")

    def test_unknown_preflight_no_dispatch(self):
        self.api.preflight_error = True
        result = self.execute_adapter(self.api)
        self.assertEqual(self.api.posts, 0)
        self.assertNotEqual(result["recovery"]["status"], "passed")
        self.assertEqual(result["cleanup"], "passed")

    def test_unavailable_recovery_never_retries_or_passes(self):
        self.api.lose_response = self.api.lookup_error = True
        result = self.execute_adapter(self.api)
        self.assertEqual((result["api"], result["recovery"]["status"]), ("unknown", "unknown"))
        self.assertEqual(self.api.gets, 2)
        self.assertEqual(self.api.posts, 1)

    def test_no_reopen_and_no_overwrite(self):
        self.execute_adapter(self.api)
        original = (self.run_dir / "intent.json").read_bytes()
        with self.assertRaises(FileExistsError):
            RecoveryMessageAdapter(self.run_dir, self.adapter.manifest)
        with self.assertRaises(FileExistsError):
            write_exclusive(self.run_dir, "intent.json", {})
        self.assertEqual((self.run_dir / "intent.json").read_bytes(), original)
        self.assertEqual(self.post_count(), 1)
        self.assertNotEqual(recover(self.run_dir)["status"], "passed")

    def test_inspection_does_not_append_or_hide_prior_failure(self):
        self.execute_adapter(self.api)
        path = self.run_dir / "result.json"
        original = path.read_bytes()
        path.write_text("{}")
        self.assertEqual(recover(self.run_dir)["status"], "failed")
        path.write_bytes(original)
        inspection = inspect_recovery(self.run_dir)
        self.assertEqual(inspection["status"], "manual_review_required")
        self.assertEqual(len(list((self.run_dir / ".recovery").glob("*.json"))), 2)

    def run_worker(self, device=None):
        output = self.root / 'worker'
        output.mkdir(mode=0o700)
        source = output / 'fixture.json'
        write_exclusive(output, source.name, self.fixture)
        service = output / 'backend/app/messages/service.py'
        service.parent.mkdir(parents=True)
        service.touch()
        pipe = Mock()
        pipe.recv.return_value = 130
        observed = []

        def request(host, method, path, **kwargs):
            if path.endswith('phone-login') and kwargs['payload']['phone'] == self.fixture['accounts']['B']['phone']:
                return 200, {'user': {'user_id': self.recipient_id}, 'access_token': uuid4().hex}
            if method == 'GET' and path.endswith('/messages'):
                return 200, {'items': [self.api.message] if self.api.message else []}
            return self.api(host, method, path, **kwargs)

        def verify(path, expected_message_id, on_read):
            on_read()
            fields = ('message_id', 'client_message_id', 'sender_user_id', 'conversation_id',
                      'message_type', 'status', 'text_content', 'deleted_at')
            return classify_rows(self.fixture, [self.sender_id, self.recipient_id],
                                 [tuple(self.api.message[k] for k in fields)], expected_message_id=expected_message_id)

        def cleanup(fixture, directory, device, code):
            observed.append((pipe.send.call_args.args[0], code))
            return dict(independent=True, schema_absent=True, fixture_files_absent=True, processes_stopped=True,
                        run_id=self.run_id, schema=self.fixture['schema'],
                        device_lock_released=True if device else 'not_applicable',
                        write_count=self.post_count())

        self.addCleanup(os.umask, os.umask(0o077))
        with patch.object(runner, 'api_request', request), patch.object(runner, 'verify', verify), \
                patch.object(runner, 'probe_cleanup', cleanup), patch.object(runner, 'head', return_value='a' * 40), \
                patch('os.dup2'):
            runner.worker(pipe, output, output, source, 'none', device)
        self.assertEqual(observed, [(('stop', self.run_id), 130)])
        report = inspect_recovery(output / 'run')
        pipe.send.assert_called_with(('done', report['status']))
        return report

    def test_worker_requests_owned_teardown_before_independent_probe(self):
        report = self.run_worker()
        self.assertEqual(self.post_count(), 1)
        self.assertEqual(report['status'], 'evidence_incomplete')
        self.assertEqual((report['api'], report['business_verifier'], report['cleanup']), ('passed',) * 3)
        self.assertEqual(report['ui'], 'not_run')

    def simulate_maestro(self, *, absolute=False, ready_shot='b-chat-ready', receive_shot='b-chat-received',
                         wrong_flow=False):
        """Exercise both recorder stages with synthetic Maestro output and no device commands."""
        from scripts import run_ios_expo_go_fixture_flow as ios

        device = str(uuid4()).upper()
        self.fixture['accounts']['A']['nickname'] = 'Mobile A ' + self.run_id
        metro = dict(project_root='/synthetic/app', bundle_bytes=100, sdk_version='54.0.0',
                     bundle_sha256='c' * 64, manifest_sha256='d' * 64)
        png = (runner.ROOT / 'fixtures/media/synthetic-tennis-court.png').read_bytes()

        def maestro(flow, folder, env, target):
            path = flow if absolute else flow.relative_to(runner.ROOT)
            if wrong_flow:
                path = Path('elsewhere') / path.name
            xml = (f'<testsuites><testsuite device="Simulator - {target}" tests="1" failures="0">'
                   f'<testcase file="{path}" status="SUCCESS"/></testsuite></testsuites>')
            write_exclusive(folder, 'junit.xml', xml.encode())
            shot = ready_shot if flow.name == 'ios-message-b-ready.yaml' else receive_shot
            screenshots = folder / 'debug/Case/takeScreenshot'
            screenshots.mkdir(mode=0o700, parents=True)
            write_exclusive(screenshots, shot + '.png', png)
            return ios.junit_summary(folder / 'junit.xml', 0)

        def hierarchy(target, path, env):
            content = 'ios-foreground-' + self.run_id if self.api.posts else '开始和 TA 聊聊网球吧。'
            labels = ['Mobile A ' + self.run_id, '搜索聊天记录', '输入消息', content]
            tree = {'children': [{'attributes': {'accessibilityText': label}} for label in labels]}
            write_exclusive(path.parent, path.name, tree)
            return path.read_bytes(), tree

        with patch.dict(os.environ, MAESTRO_BIN='synthetic'), \
                patch('scripts.device_lock.lock_root', return_value=self.root), \
                patch.object(runner.subprocess, 'check_output', side_effect=['2.14.0', 'host.exp.Exponent']), \
                patch.object(ios, 'simulator_identity', return_value={'name': 'synthetic'}), \
                patch.object(ios, 'metro_identity', return_value=metro), \
                patch.object(ios, 'require_single_booted_simulator'), \
                patch.object(ios, 'run_maestro', maestro), patch.object(ios, 'capture_hierarchy', hierarchy):
            return self.run_worker(device)

    def test_worker_accepts_relative_maestro_junit_for_both_stages(self):
        report = self.simulate_maestro()
        self.assertEqual((report['status'], report['ui'], self.post_count()), ('passed', 'passed', 1))

    def test_worker_accepts_absolute_registered_flow_and_rechecks_screenshot(self):
        report = self.simulate_maestro(absolute=True)
        self.assertEqual(report['status'], 'passed')
        shot, = (self.root / 'worker/ui').rglob('b-chat-received.png')
        original = shot.read_bytes()
        shot.write_bytes(b'changed')
        with self.assertRaises(EvidenceError):
            validate_index(self.root / 'worker/run')
        self.assertEqual(inspect_recovery(self.root / 'worker/run')['status'], 'failed')
        shot.unlink()
        with self.assertRaises(FileNotFoundError):
            validate_index(self.root / 'worker/run')
        missing = inspect_recovery(self.root / 'worker/run')
        self.assertEqual((missing['status'], missing['evidence']), ('evidence_incomplete', 'incomplete'))
        write_exclusive(shot.parent, shot.name, original)
        self.assertEqual(inspect_recovery(self.root / 'worker/run')['status'], 'passed')
        self.assertEqual(self.post_count(), 1)

    def test_worker_rejects_same_named_flow_from_another_directory_before_post(self):
        report = self.simulate_maestro(wrong_flow=True)
        self.assertEqual((report['status'], self.post_count()), ('failed', 0))

    def test_worker_rejects_profile_screenshot_in_place_of_empty_chat_before_post(self):
        report = self.simulate_maestro(absolute=True, ready_shot='receiver-profile')
        self.assertEqual((report['status'], self.post_count()), ('failed', 0))

    def test_worker_rejects_ready_screenshot_at_receive_without_resending(self):
        report = self.simulate_maestro(receive_shot='b-chat-ready')
        self.assertEqual((report['status'], report['api'], self.post_count()), ('failed', 'passed', 1))
        self.assertFalse(report['replay_allowed'])

    def test_edited_result_rejected(self):
        self.execute_adapter(self.api)
        validate_index(self.run_dir)
        (self.run_dir / "result.json").write_text("{}")
        self.assertEqual(recover(self.run_dir)["status"], "failed")

    def post_count(self):
        path = self.api.post_log
        return len(path.read_bytes().splitlines()) if path.exists() else 0

    def interrupt_child(self, boundary, posts, status):
        context = multiprocessing.get_context("fork")
        parent, child = context.Pipe()
        (self.root / "fixture-resource").touch()

        def pause(name):
            if name == boundary:
                child.send((name, self.api.gets))
                child.recv()

        def child_run():
            for fd, name in [(1, "stdout"), (2, "stderr")]:
                with (self.root / name).open("xb") as stream:
                    os.dup2(stream.fileno(), fd)
            self.execute_adapter(self.api, checkpoint=pause)

        process = context.Process(target=child_run)
        process.start()
        child.close()
        gets = None
        try:
            self.assertTrue(parent.poll(15), boundary)
            name, gets = parent.recv()
            self.assertEqual(name, boundary)
            self.assertEqual(self.post_count(), posts)
        finally:
            if process.is_alive():
                process.kill()
            process.join(10)
            parent.close()
            write_exclusive(self.root, "child.json", {"checkpoint": boundary, "exit_code": process.exitcode,
                "signal": "SIGKILL", "pid": process.pid, "reaped": not process.is_alive(), "gets": gets})
        self.assertEqual(process.exitcode, -9)
        self.assertFalse(process.is_alive())
        original = {p: p.read_bytes() for p in self.run_dir.iterdir() if p.is_file()}
        initial = recover(self.run_dir)
        self.assertFalse(initial["replay_allowed"])
        self.assertNotEqual(initial["status"], "passed")
        for count in (2, 3):
            result = record_read_only_lookup(self.run_dir, self.fixture, uuid4().hex, request=self.api)
            report = result["recovery"]
            self.assertEqual(report["recovery_count"], count)
            self.assertEqual(report["status"], status, report["errors"])
            self.assertEqual(report["business"], "passed" if posts else "unknown")
            self.assertFalse(report["replay_allowed"])
            self.assertEqual(self.post_count(), posts)
            self.assertEqual(self.api.gets, count - 1)
            self.assertEqual(self.api.requests[-1], ("GET", f"/api/v1/messages/conversations/{self.conversation}"
                                                     f"/messages/by-client-id/autotest-ios-foreground-{self.run_id}"))
        for path, data in original.items():
            self.assertEqual(path.read_bytes(), data)
        if boundary == "cleanup_running":
            self.assertFalse((self.root / "fixture-resource").exists())
        return report

    def test_sigkill_after_intent_keeps_zero_posts_and_read_only_recovery(self):
        self.interrupt_child("before_post", 0, "manual_review_required")

    def test_sigkill_after_post_before_dispatch_receipt_recovers_without_resend(self):
        self.interrupt_child("after_post", 1, "unknown")
        self.assertFalse((self.run_dir / "a-send.json").exists())
        self.assertFalse((self.api.post_log.parent / "message-foreground-dispatch.json").exists())

    def test_sigkill_after_b_ready_before_b_receive_keeps_ui_unverified(self):
        report = self.interrupt_child("before_receive", 1, "evidence_incomplete")
        self.assertEqual(report["ui"], "unknown")

    def test_sigkill_after_b_receive_before_verifier_keeps_business_unverified(self):
        report = self.interrupt_child("after_receive", 1, "evidence_incomplete")
        self.assertEqual((report["ui"], report["business_verifier"]), ("passed", "unknown"))
        self.assertNotEqual(report["original_events"][-1]["stage"], "verifier")

    def test_sigkill_during_verifier(self):
        report = self.interrupt_child("verifier_running", 1, "evidence_incomplete")
        self.assertEqual(report["business_verifier"], "unknown")
        self.assertEqual(report["original_events"][-1]["stage"], "verifier")

    def test_sigkill_during_cleanup_keeps_cleanup_pending(self):
        report = self.interrupt_child("cleanup_running", 1, "verified_pending_cleanup")
        self.assertEqual((report["business_verifier"], report["cleanup"]), ("passed", "unknown"))
