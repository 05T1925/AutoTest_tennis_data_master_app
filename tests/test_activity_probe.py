"""Exercise the real probe orchestration with deterministic HTTP/DB substitutes."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('activity_probe', ROOT / 'adapters/tennis_backend/probe_activity_api.py')
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
RUN = '012345abcdef'
TITLE = f'AutoTest private practice {RUN}'
ACTIVITY = 'activity-one'


class ActivityReadbackTest(unittest.TestCase):
    def test_post_delete_readback_rejects_a_different_activity_id(self):
        from scripts.verify_activity_state import ProbeFailure, require_same_activity

        receipt = {'activity_id': 'object-a'}
        require_same_activity(receipt, 'object-a')
        with self.assertRaisesRegex(ProbeFailure, 'activity_id_mismatch'):
            require_same_activity(receipt, 'object-b')


class ProfileActivityTest(unittest.TestCase):
    def setUp(self):
        self.receipt = {'run_id': RUN, 'schema': f'test_mobile_{RUN}', 'title': TITLE,
                        'activity_id': ACTIVITY, 'owner_user_id': 'owner', 'video_count': 0,
                        'status': 'activity_exists_private', 'database_read_only': True}
        self.activity = {'tennis_activity_id': ACTIVITY, 'owner_user_id': 'owner', 'title': TITLE,
                         'activity_type': 'casual_hit', 'default_visibility': 'private'}
        self.summary = {'video_count': 0, 'analysis_status': 'none'}
        self.detail = {'activity': self.activity, 'permissions': {'can_manage': True},
                       'videos': [], 'summary': self.summary}
        self.training = {**self.activity, **self.summary}
        self.deleted = {'detail': {'code': 'TENNIS_ACTIVITY_NOT_FOUND'}}

    def test_owner_readback_uses_only_get_and_reports_no_credentials(self):
        other = dict(self.training, tennis_activity_id='other', title='other')
        for status, code, detail, rows, count in (
            ('activity_exists_private', 200, self.detail, [other, self.training], 1),
            ('activity_soft_deleted', 404, self.deleted, [other], 0),
        ):
            receipt = dict(self.receipt, status=status, extra='sensitive')
            with self.subTest(status=status), patch.object(probe, 'request', side_effect=[detail, {'training': rows}]) as http:
                result = probe.verify_profile_activity(18084, 'sensitive', receipt)
                self.assertEqual(http.call_args_list, [
                    call(18084, 'GET', f'/api/v1/tennis-activities/{ACTIVITY}', code, token='sensitive'),
                    call(18084, 'GET', '/api/v1/me/profile-content', 200, token='sensitive'),
                ])
                self.assertEqual(result['activity_id'], ACTIVITY)
                self.assertEqual(result['detail_status'], code)
                self.assertEqual(result['profile_status'], 200)
                self.assertEqual(result['training_matches'], count)
                self.assertNotIn('sensitive', json.dumps(result))

    def test_inconsistent_receipt_stops_before_any_request(self):
        with patch.object(probe, 'request') as http:
            with self.assertRaises(probe.ProbeFailure):
                probe.verify_profile_activity(18084, '', self.receipt)
            for field, value in [('run_id', '012345678901'), ('schema', 'other'), ('title', 'other'),
                                 ('activity_id', ''), ('owner_user_id', None), ('status', 'unknown'),
                                 ('database_read_only', False), ('video_count', 1)]:
                with self.subTest(field=field), self.assertRaises(probe.ProbeFailure):
                    probe.verify_profile_activity(18084, 'token', {**self.receipt, field: value})
            http.assert_not_called()

    def test_detail_and_profile_must_each_match_the_database(self):
        for field, value in [('tennis_activity_id', 'other'), ('owner_user_id', 'other'), ('title', 'other'),
                             ('default_visibility', 'public'), ('activity_type', 'match'),
                             ('video_count', 1), ('analysis_status', 'pending')]:
            key = 'summary' if field in self.summary else 'activity'
            detail = {**self.detail, key: {**self.detail[key], field: value}}
            row = {**self.training, field: value}
            for responses in ([detail, {'training': [self.training]}], [self.detail, {'training': [row]}]):
                with self.subTest(field=field), patch.object(probe, 'request', side_effect=responses):
                    with self.assertRaises(probe.ProbeFailure):
                        probe.verify_profile_activity(18084, 'token', self.receipt)

    def test_invalid_permissions_videos_and_conflicting_profile_rows_fail(self):
        for detail in [dict(self.detail, videos=[{}]), dict(self.detail, permissions={'can_manage': False})]:
            with patch.object(probe, 'request', side_effect=[detail, {'training': [self.training]}]):
                with self.assertRaises(probe.ProbeFailure):
                    probe.verify_profile_activity(18084, 'token', self.receipt)
        for extra in [self.training, dict(self.training, title='other'), dict(self.training, tennis_activity_id='other')]:
            with patch.object(probe, 'request', side_effect=[self.detail, {'training': [self.training, extra]}]):
                with self.assertRaises(probe.ProbeFailure):
                    probe.verify_profile_activity(18084, 'token', self.receipt)

    def test_deleted_requires_specific_404_and_absence_of_both_id_and_title(self):
        receipt = dict(self.receipt, status='activity_soft_deleted')
        for detail, rows in [({'detail': {'code': 'OTHER'}}, []), (self.deleted, None),
                             (self.deleted, [{'tennis_activity_id': 'other'}]),
                             (self.deleted, [{'tennis_activity_id': [ACTIVITY], 'title': 'other'}]),
                             (self.deleted, [{'tennis_activity_id': 'other', 'title': [TITLE]}]),
                             (self.deleted, [dict(self.training, title='other')]),
                             (self.deleted, [dict(self.training, tennis_activity_id='other')])]:
            with patch.object(probe, 'request', side_effect=[detail, {'training': rows}]):
                with self.assertRaises(probe.ProbeFailure):
                    probe.verify_profile_activity(18084, 'token', receipt)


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
