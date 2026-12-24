"""Exercise the real probe orchestration with deterministic HTTP/DB substitutes."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('activity_probe', ROOT / 'adapters/tennis_backend/probe_activity_api.py')
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
RUN = '012345abcdef'
TITLE = f'AutoTest private practice {RUN}'


class ActivityReadbackTest(unittest.TestCase):
    def test_post_delete_readback_rejects_a_different_activity_id(self):
        from scripts.verify_activity_state import ProbeFailure, require_same_activity

        receipt = {'activity_id': 'object-a'}
        require_same_activity(receipt, 'object-a')
        with self.assertRaisesRegex(ProbeFailure, 'activity_id_mismatch'):
            require_same_activity(receipt, 'object-b')
ACTIVITY = 'activity-one'


class ActivityProbeTest(unittest.TestCase):
    def run_probe(self, *, create_error=None, delete_error=None, row_change=None, cleanup=True,
                  login_mismatch=False, permission_mismatch=False, empty=False, duplicate=False):
        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            root = Path(directory)
            fixture_file = root / 'fixture.json'
            fixture_file.write_text(json.dumps({'run_id': RUN, 'schema': f'test_mobile_{RUN}',
                'database': 'tennis_mobile_e2e_unit',
                'accounts': {'A': {'phone': 'synthetic-a', 'user_id': 'owner'},
                             'B': {'phone': 'synthetic-b', 'user_id': 'stranger'}}, 'code': 'synthetic'}))
            deleted = False
            def state(*args, **kwargs):
                row = [ACTIVITY, 'owner', 'casual_hit', 'private', TITLE, 'timestamp' if deleted else None]
                if row_change:
                    row_change(row)
                return ([] if empty else [row, row] if duplicate else [row]), 0
            calls = []
            def http(port, method, path, expected, **kwargs):
                nonlocal deleted
                calls.append((method, path))
                if path.endswith('phone-login'):
                    owner = kwargs['payload']['phone'] == 'synthetic-a'
                    return {'access_token': 'synthetic', 'user': {'user_id': 'wrong' if login_mismatch else 'owner' if owner else 'stranger'}}
                if method == 'POST':
                    if create_error:
                        raise create_error
                    return {'tennis_activity_id': ACTIVITY}
                if method == 'DELETE':
                    deleted = True
                    if delete_error:
                        raise delete_error
                    return {'success': True, 'tennis_activity_id': ACTIVITY, 'deleted_at': 'timestamp'}
                if expected == 404:
                    return {'detail': {'code': 'TENNIS_ACTIVITY_NOT_FOUND'}}
                return {'activity': {'tennis_activity_id': ACTIVITY, 'owner_user_id': 'owner', 'title': TITLE,
                                     'activity_type': 'casual_hit', 'default_visibility': 'private'},
                        'permissions': {'can_manage': not permission_mismatch}, 'videos': [],
                        'summary': {'video_count': 0, 'analysis_status': 'none'}}
            def ready(process, log, artifacts, port):
                log.write_text(f'Preparing run_id={RUN} schema=test_mobile_{RUN}\n')
                return fixture_file, RUN
            process = Mock()
            process.poll.return_value = None
            process.wait.return_value = 0
            stack.enter_context(patch.dict(os.environ, {'TENNIS_API_ENV': 'development'}))
            stack.enter_context(patch.object(probe, 'ROOT', root))
            stack.enter_context(patch.object(probe, 'local_database', return_value=('private-dsn', 'tennis_mobile_e2e_unit')))
            stack.enter_context(patch.object(probe, 'matching_network', return_value=(18084, 'http://127.0.0.1:18084')))
            stack.enter_context(patch.object(probe.subprocess, 'Popen', return_value=process))
            stack.enter_context(patch.object(probe.subprocess, 'check_output', return_value='commit\n'))
            stack.enter_context(patch.object(probe, 'await_fixture', side_effect=ready))
            stack.enter_context(patch.object(probe, 'request', side_effect=http))
            stack.enter_context(patch.object(probe, 'read_activity_state', side_effect=state))
            stack.enter_context(patch.object(probe, 'check_cleanup', return_value={
                'run_id': RUN, 'schema': f'test_mobile_{RUN}', 'schema_absent': cleanup, 'fixture_files_absent': cleanup}))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            code = probe.run(root, 'ios')
            report = json.loads(next((root / 'artifacts/backend').glob('activity-probe-*/result.json')).read_text())
            return code, report, calls

    def test_confirmed_lifecycle_passes(self):
        code, report, calls = self.run_probe()
        self.assertEqual(code, 0, report)

    def test_create_timeout_state_confirmation_never_passes_or_retries(self):
        for error in (TimeoutError(), ConnectionResetError(), __import__('http.client').client.RemoteDisconnected(),
                      KeyboardInterrupt(), SystemExit(143)):
            with self.subTest(error=type(error).__name__):
                code, report, calls = self.run_probe(create_error=error)
                self.assertEqual(code, 1, report)
                self.assertEqual(sum(method == 'POST' and path.endswith('tennis-activities') for method, path in calls), 1)
                self.assertEqual(report['create']['http_result'], 'response_unknown')
                self.assertEqual(report['business']['status'], 'activity_exists_private')
                self.assertTrue(report['recovered_or_state_confirmed'])
                self.assertFalse(report['api_passed'])

    def test_delete_timeout_state_confirmation_never_passes_or_retries(self):
        for error in (TimeoutError(), ConnectionResetError(), __import__('http.client').client.RemoteDisconnected(),
                      KeyboardInterrupt(), SystemExit(143)):
            with self.subTest(error=type(error).__name__):
                code, report, calls = self.run_probe(delete_error=error)
                self.assertEqual(code, 1, report)
                self.assertEqual(sum(method == 'DELETE' for method, path in calls), 1)
                self.assertEqual(report['delete']['http_result'], 'response_unknown')
                self.assertEqual(report['business']['status'], 'activity_soft_deleted')
                self.assertFalse(report['api_passed'])

    def test_duplicate_records_fail_unique_business_verification(self):
        code, report, calls = self.run_probe(duplicate=True)
        self.assertEqual(code, 1)
        self.assertEqual(report['failure']['code'], 'activity_count_mismatch')
        self.assertEqual(sum(method == 'POST' and path.endswith('tennis-activities') for method, path in calls), 1)

    def test_login_identity_mismatch_is_a_business_failure(self):
        code, report, calls = self.run_probe(login_mismatch=True)
        self.assertEqual(code, 1)
        self.assertEqual(report['failure']['code'], 'login_identity_mismatch')
        self.assertFalse(any(method == 'POST' and path.endswith('tennis-activities') for method, path in calls))

    def test_permission_mismatch_is_retained(self):
        code, report, calls = self.run_probe(permission_mismatch=True)
        self.assertEqual(code, 1)
        self.assertEqual(report['failure']['code'], 'identity_or_permission_mismatch')
        self.assertEqual(sum(method == 'POST' and path.endswith('tennis-activities') for method, path in calls), 1)

    def test_no_database_evidence_fails_without_replaying_create(self):
        code, report, calls = self.run_probe(empty=True)
        self.assertEqual(code, 1)
        self.assertEqual(report['failure']['code'], 'activity_count_mismatch')
        self.assertEqual(sum(method == 'POST' and path.endswith('tennis-activities') for method, path in calls), 1)

    def test_cleanup_failure_keeps_other_receipts_but_fails_overall(self):
        code, report, calls = self.run_probe(cleanup=False)
        self.assertEqual(code, 1)
        self.assertTrue(report['api_passed'])
        self.assertTrue(report['business_verify'])
        self.assertFalse(report['cleanup_passed'])
        self.assertEqual(report['overall'], 'failed')

    def test_evidence_from_another_run_is_rejected(self):
        def other_run(row):
            row[4] = 'AutoTest private practice fedcba987654'
        code, report, calls = self.run_probe(row_change=other_run)
        self.assertEqual(code, 1)
        self.assertEqual(report['failure']['code'], 'identity_or_permission_mismatch')

    def test_ui_verifier_rejects_wrong_fixture_database_before_querying(self):
        fixture = {'run_id': RUN, 'schema': f'test_mobile_{RUN}', 'database': 'tennis_mobile_e2e_other'}
        with patch.object(probe, 'read_activity_state') as read:
            with self.assertRaisesRegex(probe.ProbeFailure, 'fixture_database_mismatch'):
                probe.verify_fixture_state('private-dsn', 'tennis_mobile_e2e_unit', fixture, TITLE,
                                           'activity_exists_private')
            read.assert_not_called()

    def test_explicit_require_survives_optimized_python(self):
        result = __import__('subprocess').run([
            __import__('sys').executable, '-O', '-c',
            f"import importlib.util; s=importlib.util.spec_from_file_location('probe', {str(ROOT / 'adapters/tennis_backend/probe_activity_api.py')!r}); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); m.require(False, 'optimized_check')"],
            capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('optimized_check', result.stderr)

    def test_http_success_with_invalid_body_is_not_response_unknown(self):
        report = {}
        writes = []
        with patch.object(probe, 'request', side_effect=probe.InvalidResponseBody(201)):
            with self.assertRaises(probe.InvalidResponseBody):
                probe.write_once(report, 'create', lambda: writes.append(json.loads(json.dumps(report))),
                                 18084, 'POST', '/api/v1/tennis-activities', 201, payload={})
        self.assertEqual(report['create']['http_result'], 'confirmed_success')
        self.assertEqual(report['create']['response_body'], 'invalid_json')
        self.assertEqual(report['create']['attempts'], 1)


if __name__ == '__main__':
    unittest.main()
