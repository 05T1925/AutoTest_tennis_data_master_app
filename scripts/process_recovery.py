"""Inspect interrupted runs and append recovery receipts. Never execute business actions."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.artifact_index import (
    STAGES, EvidenceError, build_index, canonical, check, digest, identity_for, load_manifest,
    local_root, locked, match_identity, now, open_local, parse_json, read_local,
    recovery_history, relative_path, scan_files, validate_index, write_exclusive,
)

IDENTITY_KEYS = ('run_id', 'request_id', 'app_id', 'build_id', 'product_commit',
                 'device_ids', 'schema', 'fixture_id', 'business')


def read_journal(root):
    """Return the intact prefix and an explicit corruption or truncation diagnostic."""
    result = {'events': [], 'truncated': False, 'errors': []}
    try:
        raw = read_local(root, 'stages.jsonl', allow_empty=True)
    except FileNotFoundError:
        return result
    lines = raw.splitlines(keepends=True)
    previous = '0' * 64
    for sequence, line in enumerate(lines, start=1):
        if not line.endswith(b'\n'):
            result['truncated'] = True
            result['errors'].append('truncated journal event at line ' + str(sequence))
            break
        try:
            event = parse_json(line)
            recorded_hash = event.pop('event_sha256', None)
            check(event.get('sequence') == sequence and event.get('previous_sha256') == previous
                  and digest(canonical(event)) == recorded_hash, 'journal hash chain mismatch at line ' + str(sequence))
            event['event_sha256'] = recorded_hash
            result['events'].append(event)
            previous = recorded_hash
        except (ValueError, KeyError, TypeError) as error:
            result['errors'].append(str(error))
            break
    return result


def _validate_event(event, identity):
    match_identity({key: event.get(key) for key in IDENTITY_KEYS}, identity, 'journal')
    check(event.get('stage') in STAGES and type(event.get('stage_attempt')) is int
          and event['stage_attempt'] > 0, 'invalid journal stage or attempt')
    check(event.get('status') in {'running', 'passed', 'failed', 'unknown'}, 'invalid journal status')
    check(type(event.get('pid')) is int and event['pid'] > 0 and isinstance(event.get('started_at'), str)
          and event['started_at'], 'missing process or start time')
    running = event['status'] == 'running'
    check((event.get('finished_at') is None and event.get('exit_code') is None) if running else
          (isinstance(event.get('finished_at'), str) and bool(event['finished_at'])
           and type(event.get('exit_code')) is int), 'invalid completion boundary')
    check(event['status'] != 'passed' or event['exit_code'] == 0, 'passed stage has nonzero exit code')
    check(type(event.get('recovery_count')) is int and event['recovery_count'] >= 0
          and isinstance(event.get('cleanup'), str), 'missing recovery or cleanup state')
    check(isinstance(event.get('artifacts'), list), 'missing journal artifact references')
    for artifact in event['artifacts']:
        relative_path(artifact.get('path'))
        check(isinstance(artifact.get('sha256'), str) and len(artifact['sha256']) == 64,
              'missing journal artifact digest')


def append_event(root, event):
    """Serialize and fsync one chained event. Refuse appends after a torn record."""
    root = local_root(root)
    with locked(root, '.journal.lock'):
        _, manifest, _ = load_manifest(root)
        _validate_event(event, identity_for(manifest))
        journal = read_journal(root)
        check(not journal['errors'] and not journal['truncated'], 'journal requires manual review before append')
        events = journal['events']
        record = {**event, 'sequence': len(events) + 1,
                  'previous_sha256': events[-1]['event_sha256'] if events else '0' * 64}
        record['event_sha256'] = digest(canonical(record))
        with open_local(root, 'stages.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND) as descriptor:
            raw = canonical(record) + b'\n'
            check(os.write(descriptor, raw) == len(raw), 'short journal append')
            os.fsync(descriptor)
        return record


def _stage_history(events, identity, *, early_cleanup=False):
    completed, active, starts = {}, None, []
    for event in events:
        _validate_event(event, identity)
        stage, attempt, status = event['stage'], event['stage_attempt'], event['status']
        if status == 'running':
            check(active is None, 'overlapping stage order')
            if (early_cleanup and stage == 'cleanup' and stage not in completed and attempt == 1
                    and any(e['status'] != 'passed' for e in completed.values())):
                starts = list(STAGES)
            elif stage == 'cleanup' and stage in completed:
                check(attempt == completed[stage]['stage_attempt'] + 1, 'cleanup attempt order mismatch')
            else:
                check(len(starts) < len(STAGES) and stage == STAGES[len(starts)] and attempt == 1,
                      'stage order or duplicate business attempt mismatch')
                starts.append(stage)
            active = event
        else:
            check(active is not None and (active['stage'], active['stage_attempt'], active['started_at'], active['pid']) ==
                  (stage, attempt, event['started_at'], event['pid']), 'terminal event lacks matching start')
            completed[stage] = event
            active = None
    return completed, active


def _cleanup(value):
    fields = ('schema_absent', 'fixture_files_absent', 'processes_stopped', 'device_lock_released')
    return (value.get('status') == 'passed' and value.get('independent') is True
            and all(value.get(field) is True for field in fields))


def _observation(root, relative, identity, label):
    raw = read_local(root, relative)
    value = parse_json(raw)
    match_identity(value.get('identity'), identity, label)
    return value, {'path': relative, 'sha256': digest(raw), 'size': len(raw)}


def _business_checks(root, index, report):
    """Cross-check receipts, independent verifier, JUnit and the final write count."""
    by_stage = {}
    by_kind = {}
    for entry in index['files']:
        by_kind.setdefault(entry['kind'], []).append(entry)
        if entry['kind'] == 'json':
            check(entry['stage'] not in by_stage, 'ambiguous stage receipt: ' + entry['stage'])
            by_stage[entry['stage']] = parse_json(read_local(root, entry['path']))
    missing = set(STAGES[:-1]) - by_stage.keys()
    if missing:
        report['missing'].extend('receipt:' + stage for stage in sorted(missing))
        return
    for stage, receipt in by_stage.items():
        check(receipt.get('status') == 'passed', 'stage receipt is not passed: ' + stage)
    for kind in ('junit', 'verify', 'result', 'intent'):
        if len(by_kind.get(kind, [])) != 1:
            report['missing'].append('unique ' + kind)
    if report['missing']:
        return
    verify = parse_json(read_local(root, by_kind['verify'][0]['path']))
    result = parse_json(read_local(root, by_kind['result'][0]['path']))
    intent = parse_json(read_local(root, by_kind['intent'][0]['path']))
    check(intent.get('outcome') == 'unknown' and intent.get('stage') == 'a-send', 'invalid pre-write intent')
    check(verify.get('status') == result.get('status') == 'passed', 'failed verifier/result receipt')
    send, verifier = by_stage['a-send'], by_stage['verifier']
    message_id = send.get('message_id')
    check(isinstance(message_id, str) and message_id, 'missing unique message ID')
    check(send.get('preflight_found') is False and type(send.get('write_attempts')) is int
          and send['write_attempts'] == 1 and send.get('http_result') == 'confirmed_success',
          'send count, preflight or HTTP result mismatch')
    for label, receipt in (('verify.log', verify), ('verifier receipt', verifier)):
        check(receipt.get('database_read_only') is True and type(receipt.get('count')) is int
              and receipt['count'] == 1 and receipt.get('message_id') == message_id
              and receipt.get('sent_status') == 'sent' and 'deleted_at' in receipt
              and receipt['deleted_at'] is None, label + ' business result mismatch')
    check(result.get('verified') is True and result.get('ui') == 'passed'
          and result.get('message_id') == message_id and type(result.get('write_count')) is int
          and result['write_count'] == 1, 'result.json disagrees with verifier or write count')
    report.update(business='passed', ui='passed', write_count=1, message_id=message_id)
    if 'cleanup' in by_stage:
        cleanup = by_stage['cleanup']
        report['cleanup_details'] = cleanup
        report['cleanup'] = 'passed' if _cleanup(cleanup) else 'failed'
        check(type(cleanup.get('write_count')) is int and cleanup['write_count'] == 1,
              'cleanup final business write count mismatch')


def _evaluate(root, lookup_receipt, cleanup_observation, prior_observation_paths=(), previous=None):
    report = {'recovery_version': 1, 'status': 'evidence_incomplete', 'replay_allowed': False,
              'next_action': 'read_only_review', 'ui': 'unknown', 'business': 'unknown',
              'cleanup': 'unknown', 'evidence': 'incomplete', 'errors': [], 'missing': [],
              'observations': {}, 'original_events': [], 'temporary_files': []}
    try:
        name, manifest, manifest_hash = load_manifest(root)
        report.update(run_id=manifest.get('run_id'), request_id=manifest.get('request_id'),
                      manifest=name, manifest_sha256=manifest_hash, original_status=manifest.get('status'),
                      original_failure=manifest.get('failure'))
        if 'recovery_contract' not in manifest:
            report['missing'].append('legacy manifest lacks sealed recovery contract and cleanup dimensions')
            return report
        identity = identity_for(manifest)
        report['identity'] = identity
        report['evidence_level'] = manifest['recovery_contract']['evidence_level']
    except (ValueError, OSError, TypeError, KeyError) as error:
        report.update(status='manual_review_required', errors=[str(error)])
        return report
    message_run = manifest.get('flow_revision') == 'recovery-message-v1'
    if message_run and previous:
        observations = previous['observations']
        lookup_receipt = lookup_receipt or observations.get('lookup', {}).get('path')
        cleanup_observation = cleanup_observation or observations.get('cleanup', {}).get('path')
    extras = [*prior_observation_paths, *[ref for ref in (lookup_receipt, cleanup_observation) if ref]]
    try:
        files = scan_files(root)
        report['temporary_files'] = sorted(name for name in files if name.startswith('.') and name.endswith('.tmp'))
        journal = read_journal(root)
        report['original_events'] = journal['events']
        if journal['errors'] or journal['truncated']:
            report.update(status='manual_review_required', errors=journal['errors'])
            return report
        completed, active = _stage_history(journal['events'], identity, early_cleanup=message_run)
        original_failed = (any(event['status'] == 'failed' for event in journal['events'])
                           or manifest.get('status') in {'failed', 'inconclusive'} or bool(manifest.get('failure')))
        original_unknown = (any(event['status'] == 'unknown' for event in journal['events'])
                            or manifest.get('send_outcome') in {'unknown', 'response_unknown'}
                            or manifest.get('status') == 'unknown')
        send_uncertain = original_unknown or bool(active and active['stage'] == 'a-send')
        report['original_outcome'] = 'failed' if original_failed else 'unknown' if send_uncertain else 'incomplete'
        if 'intent.json' in files:
            intent, source = _observation(root, 'intent.json', identity, 'pre-write intent')
            check(intent.get('outcome') == 'unknown' and intent.get('stage') == 'a-send', 'invalid pre-write intent')
            report['observations']['intent'] = {**source, 'result': intent}
        try:
            if message_run and 'artifact-index.json' not in files:
                index = build_index(root, extra_files=extras)
                report['missing'].append('unsealed artifact index')
            else:
                index = validate_index(root, extra_files=extras)
                report['evidence'] = 'passed'
                report['index_sha256'] = digest(read_local(root, 'artifact-index.json'))
            indexed = {entry['path']: entry['sha256'] for entry in index['files']}
            for event in journal['events']:
                for artifact in event['artifacts']:
                    check(indexed.get(artifact['path']) == artifact['sha256'], 'journal artifact disagrees with index')
                if event['status'] == 'passed':
                    stage_receipts = [entry for entry in index['files']
                                      if entry['kind'] == 'json' and entry['stage'] == event['stage']]
                    check(len(stage_receipts) == 1 and {'path': stage_receipts[0]['path'],
                          'sha256': stage_receipts[0]['sha256']} in event['artifacts'],
                          'completed stage lacks its original receipt digest: ' + event['stage'])
            if message_run:
                from scripts.recovery_message_evidence import check_message
                check_message(root, index, report, completed, manifest)
            else:
                _business_checks(root, index, report)
            if report['missing']:
                report['evidence'] = 'incomplete'
        except FileNotFoundError as error:
            report['evidence'] = 'incomplete'
            report['missing'].append('missing evidence file: ' + str(error.filename))
        except ValueError as error:
            report.update(status='failed', evidence='failed')
            report['errors'].append(str(error))
        lookup_found = None
        if lookup_receipt:
            lookup, source = _observation(root, lookup_receipt, identity, 'read-only lookup')
            report['observations']['lookup'] = {**source, 'result': lookup}
            check(lookup.get('read_only') is True, 'lookup must attest a bounded read-only query')
            if lookup.get('lookup_status') != 'unavailable':
                check(type(lookup.get('found')) is bool and type(lookup.get('count')) is int,
                      'lookup must contain a unique query result')
                lookup_found = lookup['found']
                check(lookup['count'] == int(lookup_found), 'lookup unique count mismatch')
                if lookup_found:
                    check(isinstance(lookup.get('message_id'), str) and lookup['message_id']
                          and lookup.get('sent_status') == 'sent' and 'deleted_at' in lookup
                          and lookup['deleted_at'] is None, 'lookup business result mismatch')
                    check(not report.get('message_id') or report['message_id'] == lookup['message_id'],
                          'lookup message ID disagrees with original')
                    report['message_id'] = lookup['message_id']
                    if message_run:
                        report['api_lookup'] = 'found'
                    if report['business'] != 'failed':
                        report['business'] = 'passed'
                else:
                    check(report['business'] != 'passed', 'read-only lookup contradicts original verifier')
        if cleanup_observation:
            cleanup, source = _observation(root, cleanup_observation, identity, 'cleanup observation')
            check(cleanup.get('stage') == 'cleanup', 'wrong cleanup observation stage')
            cleanup_ok = _cleanup(cleanup)
            if message_run:
                from scripts.recovery_message_evidence import cleanup_matches
                cleanup_ok = cleanup.get('status') == 'passed' and cleanup_matches(
                    cleanup, identity, report.get('write_count', cleanup.get('write_count')))
            report['cleanup'] = 'passed' if cleanup_ok else 'failed'
            report['cleanup_details'] = cleanup
            report['observations']['cleanup'] = {**source, 'result': cleanup}
            valid_counts = {1}
            if message_run and not report.get('message_id') and completed.get('a-send', {}).get('status') != 'passed':
                valid_counts.add(0)
            check(type(cleanup.get('write_count')) is int and cleanup['write_count'] in valid_counts,
                  'cleanup observation duplicate business writes')
        if report['status'] == 'failed':
            return report
        if message_run and (report.get('lookup_absent') or lookup_found is False):
            report['status'] = 'manual_review_required'
        elif original_failed:
            cleanup_failed = completed.get('cleanup', {}).get('status') == 'failed'
            report['status'] = 'cleanup_failed' if cleanup_failed else 'failed'
        elif send_uncertain:
            report['status'] = 'manual_review_required' if lookup_found is False else 'unknown'
        elif report['cleanup'] == 'failed':
            report['status'] = 'cleanup_failed'
        elif report['business'] == report['ui'] == 'passed' and report.get('business_verifier', 'passed') == 'passed':
            if set(completed) == set(STAGES) and not active and not report['missing'] and not report['temporary_files']:
                report['status'] = 'passed' if report['cleanup'] == 'passed' else 'verified_pending_cleanup'
            elif report['temporary_files']:
                report['status'] = 'evidence_incomplete'
            else:
                report['status'] = 'verified_pending_cleanup' if not (set(STAGES[:-1]) - completed.keys()) else 'evidence_incomplete'
        if report['status'] == 'passed':
            report['original_outcome'] = 'passed'
        return report
    except (ValueError, OSError, TypeError, KeyError) as error:
        report.update(status='failed', evidence='failed')
        report['errors'].append(str(error))
        return report


def _check_history(previous, report):
    for receipt in previous:
        if receipt.get('identity') and report.get('identity'):
            match_identity(receipt['identity'], report['identity'], 'prior recovery receipt')
            if (receipt.get('message_id') and report.get('message_id')
                    and receipt['message_id'] != report['message_id']):
                report.update(status='failed', evidence='failed')
                report['errors'].append('message ID changed between recoveries')
    # Keep a prior unknown or failure visible even when new observations become available.
    if report['status'] == 'passed' and any(p['status'] in {'unknown', 'failed', 'cleanup_failed', 'manual_review_required'}
                                          for p in previous):
        report['status'] = 'manual_review_required'
        report['errors'].append('prior recovery was incomplete or uncertain, review immutable history')


def inspect_recovery(root):
    """Verify an archived snapshot without adding a receipt or creating lock files."""
    root = local_root(root)
    previous, paths = recovery_history(root)
    report = _evaluate(root, None, None, paths, previous[-1] if previous else None)
    if previous:
        last = previous[-1]
        match_identity(last.get('identity'), report.get('identity'), 'archived recovery')
        check(last.get('manifest_sha256') == report.get('manifest_sha256')
              and last.get('original_events') == report.get('original_events'), 'original snapshot changed')
    _check_history(previous, report)
    report['recovery_count'] = len(previous)
    return report


def recover(root, *, lookup_receipt=None, cleanup_observation=None, lookup=None):
    """Append one immutable report under a process lock. Inputs are only read."""
    root = local_root(root)
    with locked(root, '.recovery.lock'), locked(root, '.journal.lock'):
        directory = root / '.recovery'
        if not directory.exists():
            directory.mkdir(mode=0o700)
        local_root(directory)
        previous, prior_observation_paths = recovery_history(root)
        if lookup is not None:
            check(lookup_receipt is None, 'ambiguous lookup')
            identity = identity_for(load_manifest(root)[1])
            match_identity(lookup.get('identity'), identity, 'lookup')
            lookup_receipt = f'lookup-{len(previous) + 1:06d}.json'
            write_exclusive(root, lookup_receipt, lookup)
        report = _evaluate(root, lookup_receipt, cleanup_observation, prior_observation_paths,
                           previous[-1] if previous else None)
        _check_history(previous, report)
        report.update(recovery_count=len(previous) + 1, recovered_at=now(), pid=os.getpid(),
                      previous_receipt_sha256=digest(canonical(previous[-1])) if previous else None)
        report['exit_code'] = 0 if report['status'] == 'passed' else 1
        write_exclusive(root, f'.recovery/{len(previous) + 1:06d}.json', report)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_dir', type=Path)
    parser.add_argument('--lookup-receipt', help='Run-local receipt from an independently executed read-only lookup')
    parser.add_argument('--cleanup-observation', help='Run-local independent cleanup observation')
    args = parser.parse_args()
    try:
        report = recover(args.run_dir, lookup_receipt=args.lookup_receipt, cleanup_observation=args.cleanup_observation)
        print(json.dumps(report, sort_keys=True))
        return report['exit_code']
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(json.dumps({'status': 'manual_review_required', 'replay_allowed': False, 'errors': [str(error)]}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
