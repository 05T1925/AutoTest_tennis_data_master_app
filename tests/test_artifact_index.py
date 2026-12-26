import hashlib
import json

from scripts.artifact_index import EvidenceError, build_index, validate_index
from tests.recovery.support import RecoveryCase, write


class ArtifactIndexTests(RecoveryCase):
    def test_complete_index_matches_manifest_and_bytes(self):
        self.complete()
        index = validate_index(self.run)
        self.assertEqual(len(index['files']), 11)
        self.assertTrue(all(entry['referenced_by_other_run'] is False for entry in index['files']))
        self.assertEqual(index['identity'], self.identity())

    def test_missing_or_stale_index_cannot_pass(self):
        self.complete()
        (self.run / 'artifact-index.json').unlink()
        self.assertEqual(self.recover()['status'], 'evidence_incomplete')
        self.seal()
        self.mutate('result.json', ui='failed')
        self.assertEqual(self.recover()['status'], 'failed')

    def test_traversal_absolute_symlink_and_hardlink_rejected(self):
        self.artifact('data.json', 'fixture')
        spec = self.manifest['recovery_contract']['artifacts'][0]
        original = dict(spec)
        for path in ('../outside.json', str(self.run / 'data.json')):
            with self.subTest(path=path):
                spec['path'] = path
                self.save()
                with self.assertRaises(EvidenceError):
                    build_index(self.run)
        spec.update(original)
        self.save()
        (self.run / 'link').symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(EvidenceError, 'symlink'):
            build_index(self.run)
        (self.run / 'link').unlink()
        (self.root / 'hardlink.json').hardlink_to(self.run / 'data.json')
        with self.assertRaisesRegex(EvidenceError, 'hardlink'):
            build_index(self.run)

    def test_identity_mismatch_and_historical_receipts_rejected(self):
        self.artifact('data.json', 'fixture')
        for field, value in [('run_id', 'fedcba654321'), ('request_id', 'historical-request'),
                             ('device_ids', {'B': 'wrong-device'}), ('build_id', '0' * 64),
                             ('schema', 'test_mobile_history'), ('fixture_id', 'old-fixture'),
                             ('business', {'client_message_id': 'other-message'})]:
            with self.subTest(field=field):
                write(self.run / 'data.json', {'identity': {**self.identity(), field: value},
                                              'stage': 'fixture', 'status': 'passed'})
                raw = (self.run / 'data.json').read_bytes()
                self.manifest['recovery_contract']['artifacts'][0].update(
                    size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                self.save()
                with self.assertRaisesRegex(EvidenceError, 'identity'):
                    build_index(self.run)

    def test_empty_junit_malformed_json_and_duplicate_paths_rejected(self):
        self.artifact('data.json', 'fixture')
        for raw in (b'', b'{', b'{"identity":{},"identity":{}}'):
            write(self.run / 'data.json', raw)
            with self.assertRaises(EvidenceError):
                build_index(self.run)
        self.manifest['recovery_contract']['artifacts'] = []
        self.artifact('junit.xml', 'b-receive', 'junit')
        write(self.run / 'junit.xml', b'')
        with self.assertRaises(EvidenceError):
            build_index(self.run)
        self.manifest['recovery_contract']['artifacts'] *= 2
        self.save()
        with self.assertRaises(EvidenceError):
            build_index(self.run)

    def test_unlisted_historical_artifact_and_manifest_index_disagreement_rejected(self):
        self.complete()
        write(self.run / 'old-success.json', {'run_id': 'fedcba654321'})
        self.assertEqual(self.recover()['status'], 'failed')
        (self.run / 'old-success.json').unlink()
        index = json.loads((self.run / 'artifact-index.json').read_bytes())
        index['files'].pop()
        write(self.run / 'artifact-index.json', index)
        self.assertEqual(self.recover()['status'], 'failed')

    def test_junit_device_build_fixture_and_identity_properties_rejected(self):
        self.artifact('junit.xml', 'b-receive', 'junit')
        path = self.run / 'junit.xml'
        original = path.read_bytes()
        for field in ('device', 'build_id', 'fixture_id', 'request_id'):
            with self.subTest(field=field):
                value = 'offline-device-B' if field == 'device' else self.identity()[field]
                raw = original.replace(value.encode(), b'wrong')
                write(path, raw)
                spec = self.manifest['recovery_contract']['artifacts'][0]
                spec.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                self.save()
                with self.assertRaises(ValueError):
                    build_index(self.run)
