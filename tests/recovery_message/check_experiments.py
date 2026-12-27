"""Read-only acceptance for eight distinct API fixtures. A green matrix is a fault-test verdict."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.artifact_index import check, digest, parse_json, read_local, validate_index
from scripts.process_recovery import inspect_recovery
from scripts.recovery_message_evidence import cleanup_matches, verifier_matches


# fault: (worker exit, message POST arrivals, business GET calls, last durable stage, recovery)
EXPECTED = {
    'none': (0, 1, 4, 'cleanup', 'evidence_incomplete'),
    'before_post': (-9, 0, 4, 'a-send', 'manual_review_required'),
    'after_post': (-9, 1, 4, 'a-send', 'unknown'),
    'response_lost': (0, 1, 4, 'cleanup', 'unknown'),
    'before_receive': (-9, 1, 5, 'b-receive', 'evidence_incomplete'),
    'after_receive': (-9, 1, 6, 'b-receive', 'evidence_incomplete'),
    'verifier_running': (-9, 1, 6, 'verifier', 'evidence_incomplete'),
    'cleanup_running': (-9, 1, 4, 'cleanup', 'evidence_incomplete'),
}


def audit(folder):
    root = folder / 'run'
    record = parse_json(read_local(folder, 'experiment.json'))
    child = parse_json(read_local(folder, 'child.json'))
    fault = record['fault']
    exit_code, posts, gets, stage, status = EXPECTED[fault]
    report = inspect_recovery(root)
    identity = report['identity']
    last = report['original_events'][-1]
    check(record['run_id'] == identity['run_id'] and record['client_message_id'] == identity['business']['client_message_id']
          and record['product_commit'] == identity['product_commit'], 'run identity')
    check(child['pid'] == last['pid'] == record['pid'] and child['reaped'] and last['stage'] == stage
          and child['exit_code'] == exit_code and child['signal'] == ('SIGKILL' if exit_code else None), 'worker')
    check(not report['errors'] and not report['replay_allowed'] and report['ui'] == 'not_run'
          and report['status'] == status == record['recovery'] and report['recovery_count'] == record['recovery_count']
          and report['recovery_count'] >= 2 and record.get('originals_unchanged', True), 'recovery verdict')
    check(record['post_count'] == posts and len(record['queries']) == gets, 'dispatch or read count')
    cleanup = parse_json(read_local(folder, 'independent-cleanup.json'))
    check(cleanup_matches(cleanup, identity, posts) and report['cleanup'] == 'passed'
          and dict(cleanup, identity=identity, stage='cleanup', status='passed') == report['cleanup_details'], 'cleanup')
    if exit_code == 0:
        validate_index(root)
        check(record['index_sha256'] == digest(read_local(root, 'artifact-index.json')), 'seal')
    else:
        check(not record['index_sha256'] and 'unsealed artifact index' in report['missing'], 'unexpected seal')
    message_id = record.get('message_id')
    check(bool(message_id) == bool(posts) and message_id == report.get('message_id'), 'message ID')
    if exit_code and fault != 'cleanup_running':
        lookup = report['observations']['lookup']['result']
        history = parse_json(read_local(folder, 'recovery-history.json'))
        db = parse_json(read_local(folder, 'recovery-db.json'))
        check(lookup['found'] is bool(posts) and lookup['http_status'] == 200 and history['status'] == 'passed'
              and db['identity'] == history['identity'] == identity and history['history_count'] == posts
              and history['message_id'] == message_id and db['database_transaction'] == 'read_only', 'GET recovery')
        check(verifier_matches(db, identity, message_id) if posts else db['count'] == 0 and db['status'] == 'absent',
              'recovery database result')
    else:
        check(report['business_verifier'] == 'passed', 'original database result')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders', nargs='+', type=Path, help='Parent directories containing one folder per experiment')
    args = parser.parse_args()
    records = [audit(file.parent.resolve()) for folder in args.folders for file in sorted(folder.glob('*/experiment.json'))]
    check(len(records) == len(EXPECTED) and {r['fault'] for r in records} == set(EXPECTED)
          and len({r['run_id'] for r in records}) == len(records), 'incomplete or reused fixtures')
    print(json.dumps({'matrix': 'passed', 'ui': 'not_run', 'experiments': records}, indent=2))


if __name__ == '__main__':
    main()
