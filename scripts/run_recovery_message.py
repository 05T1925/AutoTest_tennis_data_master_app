"""Start one owned loopback fixture and one foreground sender. Never resume a write."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import fcntl
import json
import multiprocessing
import os
import re
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'adapters/tennis_backend'))
from mobile_message_fixture import check_cleanup, cleanup_scope_sha256, local_database
from probe_message_api import FIXTURE, await_fixture, resolve_network
from scripts.artifact_index import (
    check, device_stage_evidence, digest, identity_for, local_root, parse_json, read_local, write_exclusive,
)
from scripts.device_lock import claim_devices, lock_path, validate
from scripts.process_recovery import recover
from scripts.recovery_message_adapter import RecoveryMessageAdapter, manifest_for_message, record_read_only_lookup
from scripts.recovery_message_evidence import cleanup_matches, verifier_matches
from scripts.send_foreground_fixture_message import (
    api_request, fixture_lifecycle_directory, message_matches, read_fixture, validate_fixture,
)
from scripts.verify_foreground_fixture_message import VerifyError, verify

FAULTS = ('none', 'before_post', 'after_post', 'response_lost', 'before_receive', 'after_receive',
          'verifier_running', 'cleanup_running')
MAESTRO_STAGE_TIMEOUT_SECONDS = 420
PIPE_IDLE_TIMEOUT_SECONDS = 60
STAGE_MARGIN_SECONDS = 60


def hierarchy_timeout_seconds(env=None):
    env = os.environ if env is None else env
    raw = env.get('MAESTRO_DRIVER_STARTUP_TIMEOUT')
    if raw is None:
        return 180
    if not isinstance(raw, str) or not raw.isdecimal():
        raise ValueError('invalid_driver_startup_timeout')
    startup_ms = int(raw)
    if not 1000 <= startup_ms <= 600000:
        raise ValueError('invalid_driver_startup_timeout')
    return (startup_ms + 999) // 1000 + 60


def device_stage_timeout_seconds(env=None):
    """Bound one UI stage by its Maestro and hierarchy budgets plus a margin."""
    return MAESTRO_STAGE_TIMEOUT_SECONDS + hierarchy_timeout_seconds(env) + STAGE_MARGIN_SECONDS


def head(repo):
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, timeout=5, text=True).strip()


def history(fixture, token, message_id):
    origin, run, conversation, sender = validate_fixture(fixture)
    status, data = api_request(origin, 'GET', f'/api/v1/messages/conversations/{conversation}/messages', token=token)
    items = data.get('items')
    check(status == 200 and isinstance(items, list) and len(items) == int(bool(message_id)), 'B history count')
    if message_id:
        check(items[0]['message_id'] == message_id and message_matches(
            items[0], run_id=run, conversation_id=conversation, sender_id=sender), 'B message mismatch')
    return dict(history_count=len(items), message_id=message_id, status='passed')


def device_observer(stack, app, fixture, device, output, pipe):
    """Keep the same device claim through both registered Maestro stages and the send."""
    from scripts import run_ios_expo_go_fixture_flow as ios
    from scripts.inspect_single_run import FOREGROUND
    from scripts.run_single_experiment import RunRecorder

    env = os.environ.copy()
    env.pop('TENNIS_MOBILE_TEST_DSN', None)
    port = int(env.get('IOS_METRO_PORT', '8003'))
    version = subprocess.check_output([env['MAESTRO_BIN'], '--version'], text=True, env=env, timeout=20)
    check(version.strip() == '2.14.0', 'Maestro version')
    target = subprocess.check_output(['node', str(ROOT / 'scripts/ios-target.cjs'), str(app), 'expo-go', str(port)],
                                     text=True, env=env, timeout=20)
    check(target.strip() == 'host.exp.Exponent', 'Expo Go target')
    stack.enter_context(claim_devices('ios', [device], request_id=fixture['run_id']))
    installed = ios.simulator_identity(device, env)
    metro = ios.metro_identity(app, port, fixture['api_origin'], env)
    manifest = manifest_for_message(fixture=fixture, product_commit=head(app), autotest_commit=head(ROOT),
                                    build_id=metro['bundle_sha256'], device=device, level='device')
    identity = identity_for(manifest)
    recorder = None

    def observe(stage):
        nonlocal recorder
        stage_timeout = device_stage_timeout_seconds(env)
        pipe.send(('stage_start', {'stage': stage, 'timeout_seconds': stage_timeout}))
        current = ios.metro_identity(app, port, fixture['api_origin'], env)
        check(current['bundle_sha256'] == manifest['build_id'] and ios.simulator_identity(device, env) == installed,
              'device or bundle changed')
        if recorder is None:
            recorder = RunRecorder.start(output / 'ui', task=FOREGROUND, fixture=fixture, device=device,
                alias=installed['name'], metro=metro, product_commit=manifest['product_commit'],
                autotest_commit=manifest['autotest_commit'], request_id=identity['request_id'], simulator=installed)
        metadata = dict(run_id=fixture['run_id'], schema=fixture['schema'], simulator=installed, device_id=device,
                        device_alias=installed['name'], app_id=manifest['app_id'], metro=current,
                        api_origin=fixture['api_origin'], product_commit=head(app), autotest_commit=head(ROOT))
        name = 'message-' + stage
        try:
            code, folder = ios.execute_stage(recorder, name, fixture, env, metadata, None, None, None)
            receipt = parse_json(read_local(folder, 'receipt.json'))
            check(code == 0 and receipt['status'] == 'passed' and receipt['request_id'] == identity['request_id']
                  and receipt['stage'] == name and all(receipt[k] == v for k, v in metadata.items()), 'UI receipt')
            paths = [folder / 'receipt.json', folder / 'junit.xml', folder / 'hierarchy.json', *folder.rglob('*.png')]
            return device_stage_evidence(output, stage, identity, [str(p.relative_to(output)) for p in paths])
        finally:
            pipe.send(('stage_done', stage))

    return manifest, observe


def probe_cleanup(fixture, output, device, process_exit):
    lifecycle = fixture_lifecycle_directory(fixture, allow_ended=True)
    dsn, database = local_database()
    run_id = fixture['run_id']
    check(fixture['database'] == database and lifecycle == ROOT / 'artifacts/backend/fixture-lifecycle' / run_id,
          'cleanup scope changed')
    events = [parse_json(line) for line in read_local(lifecycle, 'fixture.log').splitlines()]
    check(events[-1]['stage'] == 'teardown_verified', 'missing teardown')
    observed = check_cleanup(dsn, database, run_id, output)
    check(observed['cleanup_scope_sha256'] == cleanup_scope_sha256(run_id, fixture['schema'], database),
          'wrong cleanup scope')
    count = observed['message_post_count']
    if count:
        arrivals = read_local(lifecycle, 'message-posts.jsonl')
        check(digest(arrivals) == observed['message_posts_sha256'] and all(
            parse_json(line) == dict(stage='message_post', run_id=run_id, conversation_id=fixture['conversation_id'])
            for line in arrivals.splitlines()), 'foreign POST arrival')
    released = 'not_applicable'
    if device and lock_path('ios', device).exists():
        with lock_path('ios', device).open('rb') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            released = True
    return dict(observed, independent=True, processes_stopped=process_exit in (0, 130),
                fixture_exit=process_exit, device_lock_released=released, write_count=count)


def worker(pipe, output, app, path, fault, device):
    os.umask(0o077)
    for fd, name in [(1, 'worker.stdout'), (2, 'worker.stderr')]:
        with (output / name).open('xb') as stream:
            os.dup2(stream.fileno(), fd)
    fixture = read_fixture(path)
    origin, _, conversation, sender = validate_fixture(fixture)
    endpoint = f'/api/v1/messages/conversations/{conversation}/messages'
    tokens = {}

    def checkpoint(name):
        if name == fault:
            pipe.send(('interrupt', name))
            pipe.recv()  # Only the supervisor may terminate this blocked worker.
            raise RuntimeError('unexpected resume')

    def request(host, method, url, **options):
        if method == 'GET':
            pipe.send(('get', 'by_client_id'))
        if method == 'POST' and url == endpoint:
            check(read_fixture(path) == fixture, 'fixture changed')
        status, data = api_request(host, method, url, **options)
        if url == '/api/v1/auth/phone-login' and status == 200 and data['user']['user_id'] == sender:
            pipe.send(('A', data['access_token']))
        if method == 'POST' and url == endpoint and fault == 'response_lost' and status == 201:
            # Discard the completed response at the transport/sender boundary.
            raise TimeoutError('injected lost response')
        return status, data

    with ExitStack() as stack:
        if device:
            manifest, observe = device_observer(stack, app, fixture, device, output, pipe)
        else:
            build = digest((app / 'backend/app/messages/service.py').read_bytes())
            manifest = manifest_for_message(fixture=fixture, product_commit=head(app), autotest_commit=head(ROOT),
                                            build_id=build, device=None, level='api')
        adapter = RecoveryMessageAdapter(output / 'run', manifest)

        def observe_b(send=None):
            if send is None:
                actor = fixture['accounts']['B']
                code, login = api_request(origin, 'POST', '/api/v1/auth/phone-login',
                                          payload={'phone': actor['phone'], 'code': fixture['code']})
                check(code == 200 and login['user']['user_id'] == actor['user_id'], 'B login')
                tokens['B'] = login['access_token']
                pipe.send(('B', tokens['B']))
            pipe.send(('get', 'b_history'))
            value = history(fixture, tokens['B'], send['message_id'] if send else None)
            if device:
                value.update(observe('b-receive' if send else 'b-ready'))
            return dict(value, identity=adapter.identity)

        def cleanup():
            if device:
                pipe.send(('stage_start', {'stage': 'cleanup', 'timeout_seconds': device_stage_timeout_seconds()}))
            try:
                stack.close()
                pipe.send(('stop', fixture['run_id']))
                process_exit = pipe.recv()
                checkpoint('cleanup_running')
                return probe_cleanup(fixture, output, device, process_exit)
            finally:
                if device:
                    pipe.send(('stage_done', 'cleanup'))

        def verifier(message_id):
            return verify(path, expected_message_id=message_id, on_read=lambda: checkpoint('verifier_running'))

        result = adapter.run(fixture, request=request, b_ready=observe_b, b_receive=observe_b,
                             verifier=verifier, cleanup=cleanup, checkpoint=checkpoint)
        pipe.send(('done', result['recovery']['status']))


def stop_owned(process):
    if process.poll() is None:
        process.terminate()
    try:
        return process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
        raise


def supervise(output, app, fixture_path, fixture_process, fault, device, diagnostics):
    ctx = multiprocessing.get_context('spawn')
    parent, child = ctx.Pipe()
    process = ctx.Process(target=worker, args=(child, output, app, fixture_path, fault, device))
    process.start()
    child.close()
    tokens = {}
    deadline = time.monotonic() + (PIPE_IDLE_TIMEOUT_SECONDS if device else PIPE_IDLE_TIMEOUT_SECONDS)
    active_stage = None
    last_event = None
    try:
        while True:
            remaining = max(0.0, deadline - time.monotonic())
            if not parent.poll(remaining):
                diagnostics.update(timeout_stage=active_stage, timeout_seconds=(
                    device_stage_timeout_seconds() if active_stage else PIPE_IDLE_TIMEOUT_SECONDS),
                    last_event=last_event, timeout_reason=(
                        'worker_pipe_idle' if process.is_alive() else 'worker_exit_without_event'))
                break
            try:
                event, value = parent.recv()
            except EOFError:
                diagnostics.update(last_event=last_event, timeout_reason='worker_pipe_closed')
                break
            last_event = event
            if event in ('A', 'B'):
                tokens[event] = value
            elif event == 'get':
                diagnostics['queries'].append(value)
            elif event == 'stop':
                check(value == diagnostics['run_id'], 'fixture owner mismatch')
                parent.send(stop_owned(fixture_process))
            elif event == 'interrupt':
                check(value == fault, 'wrong fault barrier')
                diagnostics['signal'] = 'SIGKILL'
                process.kill()
                break
            elif event == 'stage_start':
                if not device or not isinstance(value, dict) or not isinstance(value.get('stage'), str):
                    raise RuntimeError('invalid_stage_start')
                active_stage = value['stage']
                timeout = value.get('timeout_seconds', device_stage_timeout_seconds())
                if not isinstance(timeout, (int, float)) or timeout <= 0:
                    raise RuntimeError('invalid_stage_timeout')
                deadline = time.monotonic() + timeout
                diagnostics['stage'] = active_stage
                diagnostics['stage_timeout_seconds'] = timeout
            elif event == 'stage_done':
                active_stage = None
                deadline = time.monotonic() + PIPE_IDLE_TIMEOUT_SECONDS
            elif event == 'done':
                diagnostics['worker_result'] = value
                break
        process.join(10)
    finally:
        if process.is_alive():
            diagnostics['signal'] = 'timeout_kill'
            process.kill()
            process.join(10)
        parent.close()
        diagnostics.update(pid=process.pid, reaped=not process.is_alive(), exit_code=process.exitcode)
        write_exclusive(output, 'child.json', diagnostics)
    return tokens


def read_after_exit(output, path, fixture, tokens, record):
    root = output / 'run'
    lookup = record_read_only_lookup(root, fixture, tokens['A'])['lookup']
    record['queries'].append('recovery_by_client_id')
    if lookup.get('found') is None:
        return
    message_id = lookup.get('message_id')
    record['queries'].append('recovery_b_history')
    received = history(fixture, tokens['B'], message_id)
    identity = lookup['identity']
    write_exclusive(output, 'recovery-history.json', dict(received, identity=identity))
    try:
        value = verify(path, expected_message_id=message_id)
    except VerifyError as error:
        check(not lookup['found'] and str(error) == 'message_absent', 'unexpected database result')
        value = dict(status='absent', count=0, database_transaction='read_only')
    else:
        value['body_sha256'] = digest(value.pop('text_content').encode())
        value['sent_status'] = 'sent' if value['status'] == 'message_present_once' else None
        check(verifier_matches(value, identity, message_id), 'recovery database mismatch')
    write_exclusive(output, 'recovery-db.json', dict(value, identity=identity))
    record.update(read_only_verifier=value['status'], b_history=received['history_count'], message_id=message_id)


def experiment(app, output, fault, device):
    check(os.environ.get('TENNIS_API_ENV') == 'development', 'development fixture required')
    local_database()
    port, _ = resolve_network(app, 'ios')
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    local_root(output)
    log = output / 'fixture.log'
    env = dict(os.environ, TMPDIR=str(output), PYTHONDONTWRITEBYTECODE='1')
    command = [sys.executable, str(FIXTURE), '--app-repo', str(app), 'serve', '--platform', 'ios']
    sources = [Path(__file__), ROOT / 'scripts/recovery_message_adapter.py', ROOT / 'scripts/recovery_message_evidence.py',
               ROOT / 'scripts/send_foreground_fixture_message.py', ROOT / 'scripts/verify_foreground_fixture_message.py',
               ROOT / 'scripts/process_recovery.py', ROOT / 'scripts/artifact_index.py', FIXTURE,
               app / 'backend/app/messages/service.py']
    record = dict(fault=fault, queries=[], signal=None, ui='not_run' if not device else 'unknown',
                  source_sha256={source.name: digest(source.read_bytes()) for source in sources},
                  product_commit=head(app), autotest_commit=head(ROOT), cleanup='unknown')
    fixture = None
    originals = {}
    root = output / 'run'
    with log.open('xb') as stream:
        server = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT)
    try:
        path, run_id = await_fixture(server, log, output, port)
        fixture = read_fixture(path)
        check(fixture['run_id'] == run_id, 'foreign fixture')
        record.update(run_id=run_id, fixture_pid=server.pid, client_message_id='autotest-ios-foreground-' + run_id)
        tokens = supervise(output, app, path, server, fault, device, record)
        if root.is_dir():
            originals = {p: digest(p.read_bytes()) for p in root.iterdir() if p.is_file() and not p.name.startswith('.')}
        if server.poll() is None and 'A' in tokens and 'B' in tokens:
            read_after_exit(output, path, fixture, tokens, record)
    except Exception as error:
        record['failure'] = type(error).__name__
        raise
    finally:
        try:
            exit_code = stop_owned(server)
            record['fixture_exit'] = exit_code
            if fixture is None:
                prepared = re.search(r'^Preparing run_id=([0-9a-f]{12}) ', log.read_text(), re.MULTILINE)
                if prepared:
                    dsn, database = local_database()
                    partial = check_cleanup(dsn, database, prepared[1], output)
                    write_exclusive(output, 'partial-cleanup.json', partial)
                    record.update(run_id=prepared[1], post_count=partial['message_post_count'])
            else:
                cleanup = probe_cleanup(fixture, output, device, exit_code)
                write_exclusive(output, 'independent-cleanup.json', cleanup)
                record['post_count'] = cleanup['write_count']
                if not (root / 'manifest.json').exists():
                    record['cleanup'] = 'passed' if cleanup['processes_stopped'] else 'failed'
                    raise RuntimeError('worker stopped before manifest')
                identity = identity_for(parse_json(read_local(root, 'manifest.json')))
                expected = int(fault != 'before_post')
                cleaned = cleanup_matches(cleanup, identity, cleanup['write_count'])
                record['cleanup'] = 'passed' if cleaned else 'failed'
                name = 'cleanup-observation.json'
                write_exclusive(root, name, dict(cleanup, identity=identity, status=record['cleanup'], stage='cleanup'))
                report = recover(root, cleanup_observation=name)
                repeated = recover(root, cleanup_observation=name)
                record.update(recovery=repeated['status'], recovery_count=repeated['recovery_count'],
                              ui=repeated['ui'], api=repeated.get('api', 'unknown'),
                              business_verifier=repeated.get('business_verifier', 'unknown'),
                              artifact_index='passed' if repeated.get('index_sha256') else repeated['evidence'],
                              index_sha256=repeated.get('index_sha256'),
                              message_id=repeated.get('message_id') or record.get('message_id'))
                record['originals_unchanged'] = all(digest(p.read_bytes()) == sha for p, sha in originals.items())
                check(record['originals_unchanged'], 'original evidence changed')
                check(report['status'] == repeated['status'] and not repeated['replay_allowed'], 'unstable recovery')
                check(cleaned and cleanup['write_count'] == expected, 'unexpected arrival count or cleanup')
        finally:
            write_exclusive(output, 'experiment.json', record)
    expected_exit = 0 if fault in ('none', 'response_lost') else -9
    check(record['reaped'] and record['exit_code'] == expected_exit, 'worker exit mismatch')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app-repo', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path, help='Fresh private directory')
    parser.add_argument('--fault', choices=FAULTS, default='none')
    parser.add_argument('--device', help='Optional dedicated iOS Simulator UDID for the fixed CLI')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        device = validate('ios', args.device) if args.device else None
        result = experiment(args.app_repo.resolve(), args.output.absolute(), args.fault, device)
    except Exception as error:
        print('Experiment stopped (' + type(error).__name__ + '). Inspect the private run.', file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result['recovery'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
