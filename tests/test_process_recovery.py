import json
from unittest.mock import patch
import os
from pathlib import Path
import signal
import subprocess
import sys
import selectors

from scripts.process_recovery import read_journal
from tests.recovery.support import RecoveryCase, STAGES, write

ROOT = Path(__file__).resolve().parents[1]


def finish_process(process):
    if process.poll() is None:
        process.kill()
    process.communicate(timeout=10)


class ProcessRecoveryTests(RecoveryCase):
    def test_complete_run_passes_only_with_all_independent_evidence(self):
        self.complete()
        result = self.recover()
        self.assertEqual(result['status'], 'passed', result)
        self.assertEqual((result['ui'], result['business'], result['cleanup']), ('passed',) * 3)
        self.assertFalse(result['replay_allowed'])

    def test_manifest_only_run_alias_conflict_truncation_and_temporary_files(self):
        self.assertEqual(self.recover()['status'], 'evidence_incomplete')
        (self.run / 'manifest.json').rename(self.run / 'run.json')
        self.assertEqual(self.recover()['status'], 'evidence_incomplete')
        self.save()
        self.manifest['build_id'] = '0' * 64
        self.save('run.json')
        self.assertEqual(self.recover()['status'], 'manual_review_required')
        (self.run / 'run.json').unlink()
        write(self.run / '.manifest.json.123.tmp', b'{')
        self.assertEqual(self.recover()['status'], 'evidence_incomplete')
        self.assertIn('.manifest.json.123.tmp', self.recover()['temporary_files'])
        write(self.run / 'manifest.json', b'{')
        self.assertEqual(self.recover()['status'], 'manual_review_required')

    def test_failed_or_unknown_history_never_becomes_passed(self):
        self.complete()
        for attempt, status in enumerate(('failed', 'unknown'), start=2):
            self.event('cleanup', 'running', attempt=attempt)
            self.event('cleanup', status, attempt=attempt, exit_code=1)
            result = self.recover()
            self.assertNotEqual(result['status'], 'passed')
            self.assertTrue(any(event['status'] == status for event in result['original_events']))

    def test_missing_and_partial_cleanup_reported_independently(self):
        self.complete(cleanup=False)
        result = self.recover()
        self.assertEqual(result['status'], 'verified_pending_cleanup', result)
        self.assertEqual(result['business'], 'passed')
        self.assertEqual(result['cleanup'], 'unknown')

    def test_cleanup_dimensions_interrupt_retry_and_unknown_lock(self):
        for field in ('schema_absent', 'fixture_files_absent', 'processes_stopped', 'device_lock_released'):
            with self.subTest(field=field):
                case = RecoveryCase()
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.complete()
                observation = {'identity': case.identity(), 'stage': 'cleanup', 'status': 'failed',
                               'schema_absent': True, 'fixture_files_absent': True,
                               'processes_stopped': True, 'device_lock_released': True,
                               'write_count': 1, 'independent': True, field: None}
                write(case.run / 'cleanup-observation.json', observation)
                result = case.recover(cleanup_observation='cleanup-observation.json')
                self.assertEqual(result['status'], 'cleanup_failed', result)
                self.assertEqual(result['cleanup'], 'failed')
                self.assertEqual(result['business'], 'passed')
                before = (case.run / 'cleanup.json').read_bytes()
                self.assertEqual(case.recover(cleanup_observation='cleanup-observation.json')['status'], 'cleanup_failed')
                self.assertEqual((case.run / 'cleanup.json').read_bytes(), before)

    def test_repeated_recovery_preserves_original_and_appends_receipts(self):
        self.complete()
        originals = {p.name: p.read_bytes() for p in self.run.iterdir() if p.is_file()}
        first, second = self.recover(), self.recover()
        self.assertEqual((first['status'], second['status']), ('passed', 'passed'))
        self.assertEqual((first['recovery_count'], second['recovery_count']), (1, 2))
        for name, raw in originals.items():
            self.assertEqual((self.run / name).read_bytes(), raw, name)
        self.assertEqual(len(list((self.run / '.recovery').glob('[0-9]*.json'))), 2)

    def test_business_write_counts_junit_and_verifier_disagreement_rejected(self):
        self.complete()
        self.mutate('result.json', write_count=2)
        self.assertEqual(self.recover()['status'], 'failed')
        self.assertEqual(len(read_journal(self.run)['events']), len(STAGES) * 2)

    def test_stage_order_and_duplicate_business_attempt_rejected(self):
        self.event('a-send', 'running')
        self.event('a-send')
        self.event('a-send', 'running', attempt=2)
        result = self.recover()
        self.assertEqual(result['status'], 'failed', result)
        self.assertIn('stage order', ' '.join(result['errors']))

    def test_journal_truncation_and_tampering_preserve_complete_prefix(self):
        self.event('fixture', 'running')
        path = self.run / 'stages.jsonl'
        with path.open('ab') as stream:
            stream.write(b'{"partial":')
        journal = read_journal(self.run)
        self.assertEqual(len(journal['events']), 1)
        self.assertTrue(journal['truncated'])
        self.assertEqual(self.recover()['status'], 'manual_review_required')
        with self.assertRaises(ValueError):
            self.event('fixture')
        raw = path.read_bytes().splitlines()[0] + b'\n'
        write(path, raw.replace(b'"running"', b'"passed"'))
        self.assertTrue(read_journal(self.run)['errors'])

    def test_unknown_read_only_recovery_found_absent_and_failed_lookup(self):
        for stage in ('fixture', 'a-preflight', 'b-ready'):
            self.event(stage, 'running')
            self.event(stage)
        self.event('a-send', 'running')
        self.event('a-send', 'unknown')
        for found in (True, False):
            receipt = {'identity': self.identity(), 'read_only': True, 'found': found,
                       'count': int(found), 'message_id': 'offline-message' if found else None,
                       'sent_status': 'sent' if found else None, 'deleted_at': None}
            name = 'lookup-' + str(found) + '.json'
            write(self.run / name, receipt)
            result = self.recover(lookup_receipt=name)
            self.assertEqual(result['status'], 'unknown' if found else 'manual_review_required', result)
            self.assertEqual(result['business'], 'passed' if found else 'unknown')
            self.assertFalse(result['replay_allowed'])
        write(self.run / 'lookup-invalid.json', {**receipt, 'read_only': False})
        self.assertEqual(self.recover(lookup_receipt='lookup-invalid.json')['status'], 'failed')

    def test_concurrent_recovery_processes(self):
        self.complete()
        command = [sys.executable, str(ROOT / 'scripts/process_recovery.py'), str(self.run)]
        processes = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(4)]
        for process in processes:
            self.addCleanup(finish_process, process)
        records = []
        for process in processes:
            try:
                output, error = process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                output, error = process.communicate(timeout=10)
            records.append(dict(pid=process.pid, stdout=output.decode(), stderr=error.decode(),
                                exit_code=process.returncode, reaped=process.poll() is not None))
        write(self.root / 'children.json', records)
        self.assertEqual([item['exit_code'] for item in records], [0] * 4, records)
        reports = [json.loads(item['stdout']) for item in records]
        self.assertEqual(sorted(x['recovery_count'] for x in reports), [1, 2, 3, 4])

    def test_transient_lock_creation_enoent_is_bounded(self):
        self.complete()
        original = os.open
        attempts = []

        def transient(path, flags, *args, **kwargs):
            if path == '.recovery.lock':
                attempts.append(path)
                if len(attempts) == 1:
                    raise FileNotFoundError(2, 'missing', path)
            return original(path, flags, *args, **kwargs)

        with patch('os.open', side_effect=transient):
            self.assertEqual(self.recover()['status'], 'passed')
        self.assertEqual(len(attempts), 2)

    def test_real_process_kill_at_each_stage_and_send_boundary(self):
        for boundary in (*STAGES, 'before-post', 'after-post', 'response-lost'):
            with self.subTest(boundary=boundary):
                scenario = self.root / boundary
                scenario.mkdir(mode=0o700)
                command = [sys.executable, str(ROOT / 'tests/recovery/worker.py'), str(scenario), boundary]
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.addCleanup(finish_process, process)
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=15), 'worker did not reach barrier')
                marker = process.stdout.readline()
                self.assertEqual(marker.strip(), 'READY', process.stderr.read() if process.poll() is not None else marker)
                process.kill()
                output, error = process.communicate(timeout=10)
                self.assertEqual(process.returncode, -signal.SIGKILL, error)
                from scripts.process_recovery import recover
                run = scenario / 'run'
                service = scenario / 'service.json'
                posts = json.loads(service.read_bytes())['posts'] if service.exists() else []
                expected_count = int(boundary in ('after-post', 'response-lost', 'b-receive', 'verifier', 'cleanup'))
                self.assertEqual(len(posts), expected_count)
                raw = (run / 'stages.jsonl').read_bytes()
                first = recover(run)
                second = recover(run)
                self.assertNotEqual(first['status'], 'passed', first)
                self.assertEqual(first['status'], second['status'])
                self.assertEqual((run / 'stages.jsonl').read_bytes(), raw)
                self.assertEqual(json.loads(service.read_bytes())['posts'] if service.exists() else [], posts)
                # Query the substitute's persisted state by the original unique client ID.
                manifest = json.loads((run / 'manifest.json').read_bytes())
                from scripts.artifact_index import identity_for
                identity = identity_for(manifest)
                matching = [p for p in posts if p['client_message_id'] == identity['business']['client_message_id']]
                lookup = {'identity': identity, 'read_only': True, 'found': bool(matching), 'count': len(matching),
                          'message_id': matching[0]['message_id'] if matching else None,
                          'sent_status': 'sent' if matching else None, 'deleted_at': None}
                write(run / 'lookup.json', lookup)
                recovered = recover(run, lookup_receipt='lookup.json')
                self.assertNotEqual(recovered['status'], 'passed')
                self.assertEqual(recovered['business'], 'passed' if matching else 'unknown')
                write(scenario / 'fault-result.json', {'boundary': boundary, 'exit_code': process.returncode,
                      'writes': len(posts), 'first': first, 'second': second, 'read_only_recovery': recovered})

    def test_semantic_write_count_verifier_and_result_failures_survive_resealing(self):
        mutations = [('a-send.json', {'write_attempts': 2}), ('a-send.json', {'preflight_found': True}),
                     ('verify.log', {'message_id': 'other'}), ('verify.log', {'count': True}),
                     ('verify.log', {'database_read_only': False}), ('verify.log', {'deleted_at': 'deleted'}),
                     ('verify.log', {'sent_status': 'pending'}), ('result.json', {'ui': 'failed'}),
                     ('result.json', {'verified': False}), ('result.json', {'status': 'failed'}),
                     ('cleanup.json', {'write_count': 2})]
        for name, values in mutations:
            with self.subTest(name=name, values=values):
                case = RecoveryCase()
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.complete()
                case.mutate(name, **values)
                case.reconstruct()
                result = case.recover()
                self.assertEqual(result['status'], 'failed', result)
                self.assertEqual(result['exit_code'], 1)

    def test_original_manifest_failure_and_negative_lookup_cannot_pass(self):
        self.manifest['status'] = 'failed'
        self.manifest['failure'] = {'stage': 'a-send', 'reason': 'original failure'}
        self.complete()
        self.assertEqual(self.recover()['status'], 'failed')
        write(self.run / 'lookup.json', {'identity': self.identity(), 'read_only': True, 'found': False, 'count': 0})
        result = self.recover(lookup_receipt='lookup.json')
        self.assertEqual(result['status'], 'failed')
        self.assertIn('contradicts', ' '.join(result['errors']))

    def test_legacy_run_alias_is_readable_and_never_promoted_to_passed(self):
        self.manifest.pop('recovery_contract')
        self.manifest['status'] = 'passed'
        self.save('run.json')
        (self.run / 'manifest.json').unlink()
        report = self.recover()
        self.assertEqual(report['manifest'], 'run.json')
        self.assertEqual(report['original_status'], 'passed')
        self.assertEqual(report['status'], 'evidence_incomplete')

    def test_receipt_before_manifest_update_and_missing_required_stage(self):
        self.complete()
        self.manifest['recovery_contract']['artifacts'] = [
            s for s in self.manifest['recovery_contract']['artifacts'] if s['path'] != 'result.json']
        self.save()
        self.assertEqual(self.recover()['status'], 'failed')

    def test_unknown_can_be_verified_without_losing_initial_unknown(self):
        for stage in STAGES[:4]:
            self.event(stage, 'running')
            self.event(stage, 'unknown' if stage == 'a-send' else 'passed')
        initial = self.recover()
        write(self.run / 'lookup.json', {'identity': self.identity(), 'read_only': True, 'found': True,
              'count': 1, 'message_id': 'offline-message', 'sent_status': 'sent', 'deleted_at': None})
        recovered = self.recover(lookup_receipt='lookup.json')
        self.assertEqual((initial['status'], recovered['status']), ('unknown', 'unknown'))
        self.assertEqual(recovered['business'], 'passed')
        self.assertEqual(recovered['original_events'], initial['original_events'])

    def test_missing_cleanup_receipt_is_evidence_incomplete(self):
        self.complete()
        (self.run / 'cleanup.json').unlink()
        result = self.recover()
        self.assertEqual(result['status'], 'evidence_incomplete')
        self.assertEqual(result['cleanup'], 'unknown')

    def test_interrupted_cleanup_explicit_retry_and_duplicate_cleanup(self):
        self.complete(cleanup=False)
        command = [sys.executable, str(ROOT / 'tests/recovery/worker.py'), str(self.root)]
        process = subprocess.Popen([*command, 'cleanup-after-schema'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(finish_process, process)
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=15))
        self.assertEqual(process.stdout.readline().strip(), b'READY')
        process.kill()
        output, error = process.communicate(timeout=10)
        self.assertEqual(process.returncode, -signal.SIGKILL, error)
        resources = self.root / 'synthetic-resources'
        self.assertFalse((resources / 'schema').exists())
        self.assertTrue((resources / 'fixture-files').exists())
        initial = self.recover()
        self.assertEqual(initial['status'], 'verified_pending_cleanup')
        for boundary in ('cleanup-retry', 'cleanup-repeat'):
            completed = subprocess.run([*command, boundary], capture_output=True, timeout=15)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            result = self.recover(cleanup_observation='cleanup-' + boundary + '.json')
            self.assertEqual(result['cleanup'], 'passed')
            self.assertEqual(result['status'], 'verified_pending_cleanup', result)
            self.assertEqual(result['original_events'], initial['original_events'])
        self.assertEqual(list(resources.iterdir()), [])

    def test_recovery_receipt_chain_and_partial_publication_rejected(self):
        self.complete()
        self.recover()
        self.recover()
        path = self.run / '.recovery/000001.json'
        original = path.read_bytes()
        value = json.loads(original)
        value['business'] = 'tampered'
        write(path, value)
        with self.assertRaisesRegex(ValueError, 'chain'):
            self.recover()
        write(path, original)
        write(self.run / '.recovery/.000003.json.orphan.tmp', b'{')
        with self.assertRaisesRegex(ValueError, 'publication'):
            self.recover()

    def test_recovery_receipt_filename_sequence_rejected(self):
        self.complete()
        self.recover()
        (self.run / '.recovery/000001.json').rename(self.run / '.recovery/000002.json')
        with self.assertRaisesRegex(ValueError, 'sequence'):
            self.recover()

    def test_index_and_receipt_publish_never_overwrite(self):
        from scripts.artifact_index import write_exclusive
        write_exclusive(self.run, 'intent.json', {'identity': self.identity(), 'outcome': 'unknown'})
        original = (self.run / 'intent.json').read_bytes()
        with self.assertRaises(FileExistsError):
            write_exclusive(self.run, 'intent.json', {'outcome': 'replaced'})
        self.assertEqual((self.run / 'intent.json').read_bytes(), original)

    def test_journal_atomic_append_from_multiple_processes(self):
        script = ('import json,sys; from pathlib import Path; '
                  'from scripts.process_recovery import append_event; '
                  'append_event(Path(sys.argv[1]),json.loads(sys.argv[2]))')
        event = self.event('fixture', 'running')
        for field in ('sequence', 'previous_sha256', 'event_sha256'):
            event.pop(field)
        processes = [subprocess.Popen([sys.executable, '-c', script, str(self.run), json.dumps(event)],
                                      cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(6)]
        for process in processes:
            self.addCleanup(finish_process, process)
        for process in processes:
            output, error = process.communicate(timeout=15)
            self.assertEqual(process.returncode, 0, error)
        journal = read_journal(self.run)
        self.assertEqual(len(journal['events']), 7)
        self.assertEqual(journal['errors'], [])
        self.assertFalse(journal['truncated'])
        # Atomic publication cannot make overlapping stages valid.
        self.assertEqual(self.recover()['status'], 'failed')

    def test_foreign_junit_verifier_result_cleanup_all_exit_nonzero(self):
        self.complete()
        for name in ('junit.xml', 'verify.log', 'result.json', 'cleanup.json'):
            with self.subTest(name=name):
                path = self.run / name
                raw = path.read_bytes()
                write(path, raw.replace(self.identity()['run_id'].encode(), b'fedcba654321'))
                completed = subprocess.run([sys.executable, str(ROOT / 'scripts/process_recovery.py'), str(self.run)],
                                           capture_output=True, timeout=15)
                self.assertEqual(completed.returncode, 1, completed.stderr)
                report = json.loads(completed.stdout)
                self.assertEqual(report['status'], 'failed', report)
                self.assertTrue(report['errors'])
                write(path, raw)

    def test_recovery_observation_cannot_be_overwritten(self):
        self.event('fixture', 'running')
        write(self.run / 'lookup.json', {'identity': self.identity(), 'read_only': True, 'found': False, 'count': 0})
        self.recover(lookup_receipt='lookup.json')
        write(self.run / 'lookup.json', {'identity': self.identity(), 'read_only': True, 'found': True, 'count': 1})
        with self.assertRaisesRegex(ValueError, 'observation changed'):
            self.recover(lookup_receipt='lookup.json')

    def test_unavailable_read_only_lookup_keeps_business_unknown(self):
        for stage in STAGES[:4]:
            self.event(stage, 'running')
            self.event(stage, 'unknown' if stage == 'a-send' else 'passed')
        write(self.run / 'lookup-unavailable.json', {'identity': self.identity(), 'read_only': True,
                                                    'lookup_status': 'unavailable'})
        result = self.recover(lookup_receipt='lookup-unavailable.json')
        self.assertEqual(result['status'], 'unknown')
        self.assertEqual(result['business'], 'unknown')
        self.assertFalse(result['replay_allowed'])
