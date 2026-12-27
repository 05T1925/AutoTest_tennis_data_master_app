"""Message-specific v1 checks, shared by the recorder and offline recovery."""
from uuid import UUID

from scripts.artifact_index import STAGES, check, digest, parse_json, read_local, relative_path


def verifier_matches(value, identity, message_id):
    business = identity['business']
    expected = dict(run_id=identity['run_id'], schema=identity['schema'], count=1,
                    sender_user_id=business['sender'], conversation_id=business['conversation'],
                    client_message_id=business['client_message_id'], body_sha256=business['body_sha256'],
                    database_transaction='read_only', message_id_checked=True, message_id=message_id,
                    deleted_at=None, sent_status='sent')
    return bool(message_id) and all(key in value and type(value[key]) is type(item) and value[key] == item
                                    for key, item in expected.items())


def cleanup_matches(value, identity, expected_count):
    flags = ('independent', 'schema_absent', 'fixture_files_absent', 'processes_stopped')
    if identity['device_ids']:
        flags += ('device_lock_released',)
    elif value.get('device_lock_released') != 'not_applicable':
        return False
    return (all(value.get(key) is True for key in flags) and value.get('run_id') == identity['run_id']
            and value.get('schema') == identity['schema'] and type(value.get('write_count')) is int
            and value['write_count'] == expected_count)


def check_message(root, index, report, completed, manifest):
    """An intact prefix can prove individual outcomes, never a missing terminal stage."""
    identity = index['identity']
    business = identity['business']
    run_id = identity['run_id']
    api_only = report['evidence_level'] == 'api'
    check(business['client_message_id'] == 'autotest-ios-foreground-' + run_id
          and business['body_sha256'] == digest(('ios-foreground-' + run_id).encode())
          and business['sender'] != business['recipient'], 'wrong message binding')
    check(api_only == (manifest['task'] == 'message.api.foreground'), 'task evidence level mismatch')
    expected_app = {'api': 'tennis.backend', 'device': 'host.exp.Exponent', 'substitute': 'offline.test'}
    check(identity['app_id'] == expected_app[report['evidence_level']], 'application identity mismatch')
    report.update(api='unknown', business_verifier='unknown', ui='not_run' if api_only else 'unknown')
    entries = {item['path']: item for item in index['files']}
    expected = {stage + '.json': 'json' for stage in STAGES}
    expected.update({'intent.json': 'intent', 'result.json': 'result', 'verify.log': 'verify'})
    if not api_only:
        expected.update({'b-ready.junit.xml': 'junit', 'b-receive.junit.xml': 'junit'})
    check(all(expected.get(path) == spec['kind'] for path, spec in entries.items()), 'unexpected message artifact')
    receipts = {}
    for stage in STAGES:
        if stage not in completed:
            report['missing'].append('terminal:' + stage)
            continue
        path = stage + '.json'
        event = completed[stage]
        check(entries[path]['kind'] == 'json' and entries[path]['stage'] == stage, 'wrong stage receipt')
        receipt = parse_json(read_local(root, path))
        check(receipt['status'] == event['status'], 'receipt contradicts journal: ' + stage)
        bound = {item['path'] for item in event['artifacts']}
        check(bound == {name for name, spec in entries.items() if spec['stage'] == stage},
              'incomplete journal binding: ' + stage)
        receipts[stage] = receipt
        if stage == 'fixture' and receipt['status'] == 'passed':
            check(receipt['lifecycle_sha256'] == identity['fixture_id'], 'lifecycle digest mismatch')
        if stage in ('b-ready', 'b-receive') and receipt['status'] == 'passed':
            if api_only:
                check(receipt['ui'] == 'not_run' and receipt['history_count'] == int(stage == 'b-receive'),
                      'B API observation mismatch')
            else:
                junit = entries[stage + '.junit.xml']
                check(receipt['ui'] == 'passed' and junit['kind'] == 'junit'
                      and receipt['junit_sha256'] == junit['sha256'], 'B JUnit mismatch')
                if report['evidence_level'] == 'device':
                    sources = receipt['sources']
                    names = {relative_path(path).name for path in sources}
                    check({'receipt.json', 'junit.xml', 'hierarchy.json'} <= names
                          and any(name.endswith('.png') for name in names), 'missing original UI evidence')
                    for name, expected in sources.items():
                        path = relative_path(name)
                        check(len(path.parts) >= 3 and path.parts[0] == 'ui' and path.parts[1].startswith(run_id + '-message-' + stage + '.')
                              and digest(read_local(root.parent, name)) == expected, 'foreign UI source')
    if 'cleanup' in receipts:
        cleanup = receipts['cleanup']
        count = receipts.get('a-send', {}).get('write_attempts', 0)
        ok = cleanup_matches(cleanup, identity, count)
        check(ok == (cleanup['status'] == 'passed'), 'cleanup contradicts readback')
        report.update(cleanup='passed' if ok else 'failed', cleanup_details=cleanup,
                      write_count=cleanup.get('write_count'))
    if 'a-preflight' in receipts and receipts['a-preflight']['status'] == 'passed':
        preflight = receipts['a-preflight']
        check(preflight['found'] is False and preflight['http_status'] == 200, 'invalid preflight')
    if 'a-send' not in receipts:
        return
    send = receipts['a-send']
    if send['status'] == 'failed':
        report['api'] = 'failed'
        return
    check(entries['intent.json']['kind'] == 'intent' and send['preflight_found'] is False
          and type(send['write_attempts']) is int and send['write_attempts'] == 1, 'invalid write boundary')
    if send['status'] == 'passed':
        check(send['http_result'] == 'confirmed_success' and send['http_status'] == 201
              and send['response_validation'] == 'matched' and send['business_result'] == 'message_present_once',
              'unconfirmed message response')
        report['api'] = 'passed'
    else:
        check(send['http_result'] == 'response_unknown' and send['response_validation'] == 'not_observed',
              'inconsistent unknown response')
        if send['business_result'] != 'message_present_once':
            report['lookup_absent'] = send['business_result'] == 'message_absent'
            return
    message_id = send['message_id']
    check(str(UUID(str(message_id))) == message_id and send['readback'] == {
        'http_status': 200, 'found': True, 'message_id': message_id}, 'post-write ID mismatch')
    report['message_id'] = message_id
    received = receipts.get('b-receive', {})
    if received.get('status') != 'passed':
        return
    check(received['message_id'] == message_id, 'B received another message')
    report['ui'] = received['ui']
    if 'verifier' not in receipts:
        return
    verify = receipts['verifier']
    result = parse_json(read_local(root, 'result.json'))
    ok = verifier_matches(verify, identity, message_id)
    check(verify['status'] != 'passed' or verify.get('database_read_only') is True, 'missing read-only transaction')
    check(entries['verify.log']['kind'] == 'verify' and entries['result.json']['kind'] == 'result'
          and parse_json(read_local(root, 'verify.log')) == verify and ok == (verify['status'] == 'passed'),
          'verifier receipt mismatch')
    check(result['status'] == verify['status'] and result['verified'] is ok and result['ui'] == report['ui']
          and result['api'] == report['api'] and result['message_id'] == message_id
          and type(result['write_count']) is int and result['write_count'] == 1, 'inconsistent result')
    report.update(business=verify['status'], business_verifier=verify['status'])
    if api_only:
        report['missing'].append('UI not run')
