"""Synthetic, local-only evidence builders shared by recovery counterexamples."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from scripts.run_manifest import create_run_manifest, write_manifest

STAGES = ('fixture', 'a-preflight', 'b-ready', 'a-send', 'b-receive', 'verifier', 'cleanup')
NOW = '2026-12-25T00:00:00+00:00'


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = value if isinstance(value, bytes) else (json.dumps(value, sort_keys=True) + '\n').encode()
    path.write_bytes(data)
    path.chmod(0o600)


class RecoveryCase(unittest.TestCase):
    def setUp(self):
        parent = os.environ.get('AUTOTEST_RECOVERY_ARTIFACTS')
        if parent:
            self.root = Path(tempfile.mkdtemp(prefix=self._testMethodName + '-', dir=parent))
        else:
            temporary = tempfile.TemporaryDirectory()
            self.addCleanup(temporary.cleanup)
            self.root = Path(temporary.name)
        self.root = self.root.resolve()
        self.run = self.root / 'run'
        self.run.mkdir(mode=0o700)
        run_id = uuid4().hex[:12]
        self.manifest = create_run_manifest(
            request_id=str(uuid4()), run_id=run_id,
            platform='ios', task='recovery.offline.message', app_id='synthetic.offline.app',
            api_origin='http://127.0.0.1:1', product_commit='a' * 40, autotest_commit='b' * 40,
            build_id='c' * 64, build_source='synthetic:offline', owner='offline-test',
            fixture={'run_id': run_id, 'schema': 'test_mobile_' + run_id, 'fixture_id': 'offline-fixture-' + run_id},
            devices={'B': {'device': 'offline-device-B'}}, flow_revision='offline-v1')
        self.manifest['recovery_contract'] = {
            'version': 1, 'evidence_level': 'substitute',
            'business': {'client_message_id': 'offline-client-' + run_id, 'sender': 'synthetic-A',
                         'conversation': 'synthetic-conversation'},
            'expected_writes': 1, 'artifacts': []}
        self.save()

    def save(self, name='manifest.json'):
        write_manifest(self.run / name, self.manifest)

    def identity(self):
        from scripts.artifact_index import identity_for
        return identity_for(self.manifest)

    def artifact(self, name, stage, kind='json', **values):
        identity = self.identity()
        if kind == 'junit':
            properties = ''.join(f'<property name="{key}" value="{value}"/>'
                                 for key, value in {**identity, 'stage': stage}.items()
                                 if isinstance(value, str))
            properties += f'<property name="identity_sha256" value="{self.identity_digest()}"/>'
            data = (f'<testsuite tests="1" failures="0" errors="0" skipped="0" '
                    f'device="offline - offline-device-B"><properties>{properties}</properties>'
                    '<testcase file="maestro/message/b-receive.yaml" name="offline" status="SUCCESS"/>'
                    '</testsuite>').encode()
        else:
            data = (json.dumps({'identity': identity, 'stage': stage, 'status': 'passed',
                                **values}, sort_keys=True) + '\n').encode()
        write(self.run / name, data)
        spec = {'path': name, 'kind': kind, 'stage': stage, 'required': True,
                'generated_at': NOW, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}
        self.manifest['recovery_contract']['artifacts'].append(spec)
        self.save()
        return spec

    def identity_digest(self):
        from scripts.artifact_index import canonical
        return hashlib.sha256(canonical(self.identity())).hexdigest()

    def event(self, stage, status='passed', attempt=1, artifacts=None, **changes):
        from scripts.process_recovery import append_event
        value = {**self.identity(), 'stage': stage, 'stage_attempt': attempt,
                 'started_at': NOW, 'finished_at': None if status == 'running' else NOW,
                 'pid': os.getpid(), 'exit_code': None if status == 'running' else int(status != 'passed'),
                 'status': status, 'artifacts': artifacts or [],
                 'cleanup': 'pending' if stage != 'cleanup' else status, 'recovery_count': 0, **changes}
        return append_event(self.run, value)

    def complete(self, cleanup=True):
        for stage in STAGES:
            if stage == 'cleanup' and not cleanup:
                continue
            self.event(stage, 'running')
            fields = {}
            if stage == 'a-send':
                self.artifact('intent.json', stage, 'intent', outcome='unknown')
                fields = {'write_attempts': 1, 'http_result': 'confirmed_success',
                          'message_id': 'offline-message', 'preflight_found': False}
            if stage == 'verifier':
                fields = {'database_read_only': True, 'count': 1, 'message_id': 'offline-message',
                          'sent_status': 'sent', 'deleted_at': None}
            if stage == 'cleanup':
                fields = {'schema_absent': True, 'fixture_files_absent': True,
                          'processes_stopped': True, 'device_lock_released': True,
                          'write_count': 1, 'independent': True}
            spec = self.artifact(stage + '.json', stage, **fields)
            self.event(stage, artifacts=[{'path': spec['path'], 'sha256': spec['sha256']}])
        self.artifact('junit.xml', 'b-receive', 'junit')
        self.artifact('verify.log', 'verifier', 'verify', database_read_only=True, count=1,
                      message_id='offline-message', sent_status='sent', deleted_at=None)
        self.artifact('result.json', 'verifier', 'result', verified=True, ui='passed',
                      message_id='offline-message', write_count=1)
        self.seal()

    def seal(self):
        from scripts.artifact_index import build_index, save_index
        self.save()
        save_index(self.run, build_index(self.run))

    def mutate(self, name, **changes):
        path = self.run / name
        value = json.loads(path.read_bytes())
        value.update(changes)
        write(path, value)

    def reconstruct(self):
        """Rebuild a synthetic seal to test semantic rejection beyond byte mismatches."""
        from scripts.artifact_index import canonical, digest
        for spec in self.manifest['recovery_contract']['artifacts']:
            raw = (self.run / spec['path']).read_bytes()
            spec.update(size=len(raw), sha256=digest(raw))
        mapping = {s['path']: s['sha256'] for s in self.manifest['recovery_contract']['artifacts']}
        journal = self.run / 'stages.jsonl'
        if journal.exists():
            events = [json.loads(line) for line in journal.read_bytes().splitlines()]
            previous = '0' * 64
            for event in events:
                event.pop('event_sha256')
                for artifact in event['artifacts']:
                    artifact['sha256'] = mapping[artifact['path']]
                event['previous_sha256'] = previous
                event['event_sha256'] = digest(canonical(event))
                previous = event['event_sha256']
            write(journal, b''.join(canonical(event) + b'\n' for event in events))
        (self.run / 'artifact-index.json').unlink(missing_ok=True)
        self.seal()

    def recover(self, **options):
        from scripts.process_recovery import recover
        return recover(self.run, **options)
