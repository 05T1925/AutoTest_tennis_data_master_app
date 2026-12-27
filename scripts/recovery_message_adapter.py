"""Record one foreground message run or append a GET-only recovery observation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.artifact_index import (
    build_index, check, digest, identity_for, load_manifest, local_root,
    match_identity, now, parse_json, read_local, save_index, validate_artifact, write_exclusive,
)
from scripts.process_recovery import append_event, inspect_recovery, recover
from scripts.recovery_message_evidence import cleanup_matches, verifier_matches
from scripts.run_manifest import ManifestError, create_run_manifest, write_manifest
from scripts.send_foreground_fixture_message import (
    SendError, api_request, fixture_lifecycle_directory, read_by_client_id, send_once, validate_fixture,
)


def business_for(fixture):
    _, run_id, conversation, sender = validate_fixture(fixture)
    return dict(client_message_id='autotest-ios-foreground-' + run_id, sender=sender,
                recipient=fixture['accounts']['B']['user_id'], conversation=conversation,
                body_sha256=digest(('ios-foreground-' + run_id).encode()))


def manifest_for_message(*, fixture, product_commit, autotest_commit, build_id, device, level):
    lifecycle = fixture_lifecycle_directory(fixture)
    api = level == 'api'
    check(api == (device is None), 'UI device and evidence level disagree')
    manifest = create_run_manifest(
        request_id=str(uuid4()), run_id=fixture['run_id'], platform='ios',
        task='message.api.foreground' if api else 'message.ios.single.foreground',
        app_id={'api': 'tennis.backend', 'device': 'host.exp.Exponent', 'substitute': 'offline.test'}[level],
        api_origin=fixture['api_origin'], product_commit=product_commit, autotest_commit=autotest_commit,
        build_id=build_id, build_source='local:' + level,
        fixture=dict(run_id=fixture['run_id'], schema=fixture['schema'],
                     fixture_id=digest(read_local(lifecycle, 'fixture.log'))),
        devices={} if api else {'B': {'device': device}}, flow_revision='recovery-message-v1', owner='fixed_cli')
    manifest['recovery_contract'] = dict(version=1, evidence_level=level, business=business_for(fixture),
                                         expected_writes=1, artifacts=[])
    return manifest


def live_fixture(manifest, fixture):
    identity = identity_for(manifest)
    check(identity['business'] == business_for(fixture) and identity['run_id'] == fixture['run_id']
          and manifest['api_origin'] == fixture['api_origin'], 'fixture_business_identity_mismatch')
    lifecycle = fixture_lifecycle_directory(fixture)
    check(digest(read_local(lifecycle, 'fixture.log')) == identity['fixture_id'], 'fixture lifecycle changed')
    return lifecycle


def record_read_only_lookup(run_dir, fixture, token, *, request=api_request, cleanup_observation=None):
    """Use an existing in-memory A login. No login, sender, or write fallback here."""
    root = local_root(run_dir)
    _, manifest, _ = load_manifest(root)
    identity = identity_for(manifest)
    lifecycle = live_fixture(manifest, fixture)
    claim = parse_json(read_local(lifecycle, 'recovery-owner.json'))
    match_identity(claim['identity'], identity, 'owner')
    check(claim['run_dir'] == str(root), 'wrong recovery directory')
    business = identity['business']
    conversation = business['conversation']
    client_id = business['client_message_id']
    query = dict(api_origin=manifest['api_origin'], run_id=identity['run_id'], conversation_id=conversation,
                 sender_user_id=business['sender'], client_message_id=client_id, message_id=None, by_client_id={})
    endpoint = f'/api/v1/messages/conversations/{conversation}/messages/by-client-id/{client_id}'
    outcome = read_by_client_id(request, token, endpoint, query, 'recovery')
    lookup = dict(identity=identity, read_only=True, lookup_status=outcome,
                  http_status=query['by_client_id']['recovery']['http_status'])
    if outcome == 'message_present_once':
        lookup.update(found=True, count=1, message_id=query['message_id'], sent_status='sent', deleted_at=None)
    elif outcome == 'message_absent':
        lookup.update(found=False, count=0)
    elif outcome in {'readback_unknown', 'readback_failed'}:
        lookup.update(lookup_status='unavailable', reason=outcome)
    # Identity/content mismatches deliberately lack a valid found/count pair and fail recovery.
    return {'lookup': lookup, 'recovery': recover(root, lookup=lookup, cleanup_observation=cleanup_observation)}


class RecoveryMessageAdapter:
    def __init__(self, run_dir, manifest):
        self.root = Path(run_dir).absolute()
        check(self.root.resolve() == self.root, 'unsafe run directory')
        self.root.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.manifest = manifest
        self.identity = identity_for(manifest)
        self.level = manifest['recovery_contract']['evidence_level']
        self.active = None
        self.statuses = {}
        self.specs = manifest['recovery_contract']['artifacts']
        manifest['status'] = 'running'
        write_exclusive(self.root, 'manifest.json', manifest)

    def begin(self, stage):
        check(self.active is None, 'overlapping stages')
        self.active = {**self.identity, 'stage': stage, 'stage_attempt': 1, 'started_at': now(),
                       'pid': os.getpid(), 'cleanup': 'pending', 'recovery_count': 0}
        append_event(self.root, dict(self.active, finished_at=None, exit_code=None, status='running', artifacts=[]))

    def publish(self, path, kind, value):
        stage = self.active['stage']
        if kind != 'junit':
            value = dict(value, identity=self.identity, stage=stage)
        write_exclusive(self.root, path, value)
        raw = read_local(self.root, path)
        spec = dict(path=path, stage=stage, kind=kind, required=True, generated_at=now(),
                    sha256=digest(raw), size=len(raw))
        self.specs.append(spec)
        write_manifest(self.root / 'manifest.json', self.manifest)
        return spec

    def finish(self, status, **details):
        stage = self.active['stage']
        self.publish(stage + '.json', 'json', dict(details, status=status))
        refs = [dict(path=s['path'], sha256=s['sha256']) for s in self.specs if s['stage'] == stage]
        append_event(self.root, dict(self.active, finished_at=now(), exit_code=int(status != 'passed'),
                                     status=status, artifacts=refs, cleanup=status if stage == 'cleanup' else 'pending'))
        self.active = None
        self.statuses[stage] = status

    def observe_b(self, stage, observation, message_id=None):
        match_identity(observation.get('identity'), self.identity, stage)
        fields = {}
        if message_id:
            check(observation.get('message_id') == message_id, 'B message ID mismatch')
            fields['message_id'] = message_id
        if self.level == 'api':
            check(observation.get('history_count') == int(stage == 'b-receive'), 'B history mismatch')
            fields.update(history_count=observation['history_count'], ui='not_run')
        else:
            raw = observation.get('junit')
            check(isinstance(raw, bytes) and raw, 'missing B JUnit')
            spec = self.publish(stage + '.junit.xml', 'junit', raw)
            validate_artifact(raw, spec, self.identity)
            fields.update(junit_sha256=spec['sha256'], ui='passed')
            if self.level == 'device':
                fields['sources'] = observation['sources']
        check(observation.get('status') == 'passed', 'B observation failed')
        self.finish('passed', **fields)

    def verify(self, verifier, send):
        self.begin('verifier')
        message_id = send['message_id']
        try:
            value = dict(verifier(message_id))
            value['body_sha256'] = digest(value.pop('text_content', '').encode())
            value['sent_status'] = 'sent' if value.pop('status', None) == 'message_present_once' else None
            value['database_read_only'] = value.get('database_transaction') == 'read_only'
            ok = verifier_matches(value, self.identity, message_id)
        except Exception as error:
            value = {'failure': type(error).__name__}
            ok = False
        status = 'passed' if ok else 'failed'
        self.publish('verify.log', 'verify', dict(value, status=status))
        self.publish('result.json', 'result', dict(status=status, verified=ok, api=self.statuses['a-send'],
                     ui='not_run' if self.level == 'api' else 'passed', message_id=message_id,
                     write_count=send['send_attempts']))
        self.finish(status, **value)

    def run(self, fixture, *, request, b_ready, b_receive, verifier, cleanup, checkpoint):
        lifecycle = live_fixture(self.manifest, fixture)
        check(not self.statuses and not self.active, 'existing run requires recovery')
        for name in ('message-foreground-intent.json', 'message-foreground-dispatch.json',
                     'message-foreground-observed.json', 'message-posts.jsonl', 'single-run.json'):
            check(not os.path.lexists(lifecycle / name), 'prior activity requires read-only recovery')
        owner = dict(identity=self.identity, pid=os.getpid(), run_dir=str(self.root))
        write_exclusive(lifecycle, 'recovery-owner.json', owner)
        marker = lifecycle / 'message-foreground-intent.json'
        attempts = 0

        def phase(phase_name, report):
            nonlocal attempts
            if phase_name == 'preflight_absent':
                self.finish('passed', **report['by_client_id']['preflight'])
                self.begin('b-ready')
                self.observe_b('b-ready', b_ready())
                self.begin('a-send')
            elif phase_name == 'intent_published':
                self.publish('intent.json', 'intent', dict(outcome='unknown', canonical_sha256=digest(marker.read_bytes())))
                checkpoint('before_post')
                live_fixture(self.manifest, fixture)
            elif phase_name == 'post_result_observed':
                attempts = report['send_attempts']
                checkpoint('after_post')

        self.begin('fixture')
        self.finish('passed', lifecycle_sha256=self.identity['fixture_id'])
        self.begin('a-preflight')
        try:
            send = send_once(fixture, request=request, intent_path=marker, phase_hook=phase, owner=owner)
            if self.active['stage'] == 'a-preflight':
                self.finish('failed', failure=send['business_result'], **send['by_client_id'].get('preflight', {}))
            else:
                check(attempts == 1 and send['send_attempts'] == 1, 'prior dispatch')
                status = 'passed' if send['overall'] == 'passed' else 'failed'
                if send['http_result'] == 'response_unknown':
                    status = 'unknown'
                self.finish(status, preflight_found=False, write_attempts=attempts, http_result=send['http_result'],
                            http_status=send.get('http_status'), response_validation=send['response_validation'],
                            business_result=send['business_result'], message_id=send['message_id'],
                            readback=send['by_client_id'].get('post_write') or send['by_client_id'].get('recovery'),
                            dispatch_sha256=digest(Path(send['dispatch_receipt']).read_bytes()))
                if status != 'failed' and send['business_result'] == 'message_present_once':
                    self.begin('b-receive')
                    checkpoint('before_receive')
                    self.observe_b('b-receive', b_receive(send), send['message_id'])
                    checkpoint('after_receive')
                    self.verify(verifier, send)
        except Exception as error:
            if self.active is None or (self.root / (self.active['stage'] + '.json')).exists():
                raise
            reason = str(error) if isinstance(error, (ManifestError, SendError)) else type(error).__name__
            self.finish('failed', failure=reason, write_attempts=attempts)
        self.begin('cleanup')
        try:
            details = cleanup()
            cleaned = cleanup_matches(details, self.identity, attempts)
        except Exception as error:
            details = {'failure': type(error).__name__}
            cleaned = False
        self.finish('passed' if cleaned else 'failed', **details)
        self.manifest['status'] = 'verified'
        for stage, status in self.statuses.items():
            if status != 'passed':
                self.manifest.update(status=status, first_problem=stage)
                break
        write_manifest(self.root / 'manifest.json', self.manifest)
        try:
            save_index(self.root, build_index(self.root))
        except ManifestError:
            # Preserve invalid original JUnit and let recovery diagnose the rejected index.
            pass
        report = recover(self.root)
        return dict(api=report.get('api', self.statuses.get('a-send', 'unknown')),
                    ui=report['ui'], business_verifier=report.get('business_verifier', 'unknown'),
                    cleanup=self.statuses['cleanup'], recovery=report,
                    artifact_index='passed' if report.get('index_sha256') else report['evidence'])


def main():
    parser = argparse.ArgumentParser(description='Inspect a completed or interrupted message run offline.')
    parser.add_argument('run_dir', type=Path)
    args = parser.parse_args()
    try:
        report = inspect_recovery(args.run_dir)
    except (OSError, ValueError, KeyError, TypeError) as error:
        report = dict(status='manual_review_required', replay_allowed=False, errors=[type(error).__name__])
    print(json.dumps(report, sort_keys=True))
    return int(report['status'] != 'passed')


if __name__ == '__main__':
    raise SystemExit(main())
