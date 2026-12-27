"""Validate run-local evidence against an explicit recovery contract and sealed index."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.inspect_single_run import validate_chat_ui
from scripts.run_manifest import ManifestError, create_run_manifest, validate_junit_case

STATUSES = {'passed', 'failed', 'unknown', 'verified_pending_cleanup', 'cleanup_failed',
            'evidence_incomplete', 'manual_review_required'}
STAGES = ('fixture', 'a-preflight', 'b-ready', 'a-send', 'b-receive', 'verifier', 'cleanup')
MESSAGE_FLOWS = {'b-ready': 'maestro/ios-message-b-ready.yaml', 'b-receive': 'maestro/message/b-receive.yaml'}
CONTROL = {'manifest.json', 'run.json', 'stages.jsonl', '.journal.lock',
           'artifact-index.json', '.recovery.lock'}
LIMIT = 4 * 1024 * 1024


class EvidenceError(ManifestError):
    """Evidence contradicts the declared run or violates the local-file contract."""


def check(condition, reason):
    if not condition:
        raise EvidenceError(reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, 'duplicate JSON key ' + key)
        result[key] = value
    return result


def parse_json(data):
    try:
        value = json.loads(data, object_pairs_hook=_pairs,
                           parse_constant=_nonfinite)
        check(isinstance(value, dict), 'JSON receipt must be an object')
        return value
    except (ValueError, UnicodeError) as error:
        raise EvidenceError('malformed JSON: ' + str(error)) from None


def _nonfinite(value):
    raise EvidenceError('nonfinite JSON')


def local_root(root):
    root = Path(root).absolute()
    check(root.resolve() == root and root.is_dir(), 'run root contains a symlink or is missing')
    info = root.stat()
    check(info.st_uid == os.getuid() and not info.st_mode & 0o077, 'run root must be private')
    return root


def relative_path(value):
    check(isinstance(value, str) and value and '\\' not in value, 'invalid artifact path')
    path = Path(value)
    check(not path.is_absolute() and '..' not in path.parts and path.as_posix() == value
          and value != '.', 'artifact path must be canonical and run-local')
    return path


@contextmanager
def open_local(root, relative, flags=os.O_RDONLY, mode=0o600):
    """Walk every component with O_NOFOLLOW, including ancestor directories."""
    root = local_root(root)
    path = relative_path(relative)
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    descriptor = None
    try:
        for part in path.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        open_flags = flags | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            descriptor = os.open(path.name, open_flags, mode, dir_fd=directory)
        except FileNotFoundError:
            # A concurrent first open can report ENOENT on macOS. Retry only
            # lock creation, once, relative to the same private directory fd.
            if not flags & os.O_CREAT or relative not in {'.journal.lock', '.recovery.lock'}:
                raise
            descriptor = os.open(path.name, open_flags, mode, dir_fd=directory)
        info = os.fstat(descriptor)
        check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
              and stat.S_IMODE(info.st_mode) == 0o600, 'evidence must be a private regular file: ' + relative)
        check(info.st_nlink == 1, 'hardlink or shared evidence: ' + relative)
        yield descriptor
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(directory)


def read_local(root, relative, *, allow_empty=False):
    try:
        with open_local(root, relative) as descriptor:
            before = os.fstat(descriptor)
            check(before.st_size <= LIMIT, 'oversized evidence: ' + relative)
            chunks = []
            remaining = LIMIT + 1
            while remaining:
                block = os.read(descriptor, min(65536, remaining))
                if not block:
                    break
                chunks.append(block)
                remaining -= len(block)
            data = b''.join(chunks)
            after = os.fstat(descriptor)
            check((before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                  (after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                  and len(data) == before.st_size, 'evidence changed during read: ' + relative)
            check(allow_empty or data, 'empty evidence: ' + relative)
            return data
    except OSError as error:
        if isinstance(error, FileNotFoundError):
            raise
        raise EvidenceError('unsafe or unreadable evidence: ' + relative) from None


@contextmanager
def locked(root, name):
    with open_local(root, name, os.O_CREAT | os.O_RDWR) as descriptor:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)


def write_exclusive(root, relative, value):
    """Publish a complete receipt atomically without overwriting any existing receipt."""
    root = local_root(root)
    relative_path(relative)
    destination = root / relative
    temporary = destination.with_name('.' + destination.name + '.' + str(os.getpid()) + '.tmp')
    with open_local(root, str(temporary.relative_to(root)), os.O_WRONLY | os.O_CREAT | os.O_EXCL) as descriptor:
        raw = value if isinstance(value, bytes) else canonical(value) + b'\n'
        with os.fdopen(os.dup(descriptor), 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    # link is an atomic no-replace publish. A crash leaves an explicitly detectable temp file.
    try:
        os.link(temporary, destination, follow_symlinks=False)
        temporary.unlink()
        directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        # Preserve partial publication for diagnosis. Recovery never overwrites it.
        raise


def load_manifest(root):
    values = []
    for name in ('manifest.json', 'run.json'):
        try:
            raw = read_local(root, name)
        except FileNotFoundError:
            continue
        values.append((name, parse_json(raw), digest(raw)))
    check(values, 'manifest.json and compatible run.json are missing')
    if len(values) == 2:
        check(canonical(values[0][1]) == canonical(values[1][1]), 'manifest.json and run.json conflict')
    return values[0]


def identity_for(manifest):
    check(manifest.get('manifest_version') == 1, 'unsupported manifest version')
    keys = ('request_id', 'run_id', 'platform', 'task', 'app_id', 'api_origin', 'product_commit',
            'autotest_commit', 'build_id', 'build_source', 'fixture', 'devices', 'flow_revision', 'owner')
    try:
        create_run_manifest(**{key: manifest[key] for key in keys})
        contract = manifest['recovery_contract']
        check(contract['version'] == 1, 'unsupported recovery contract')
        api_only = contract['evidence_level'] == 'api' and manifest['task'] == 'message.api.foreground'
        check(api_only or contract['evidence_level'] in {'substitute', 'device'}, 'missing evidence level')
        check(type(contract['expected_writes']) is int and contract['expected_writes'] == 1,
              'recovery v1 requires exactly one expected write')
        business = contract['business']
        check(isinstance(business, dict) and all(isinstance(v, str) and v for v in business.values())
              and {'client_message_id', 'sender', 'conversation'} <= business.keys(), 'missing business identity')
        fixture = manifest['fixture']
        run_id = manifest['run_id']
        check(fixture['run_id'] == run_id and fixture['schema'] == 'test_mobile_' + run_id
              and isinstance(fixture['fixture_id'], str) and fixture['fixture_id'], 'fixture identity mismatch')
        devices = {role: device['device'] for role, device in manifest['devices'].items()}
        if api_only:
            check(not devices and manifest['flow_revision'] == 'recovery-message-v1', 'API must omit UI devices')
        else:
            check(devices and all(isinstance(d, str) and d for d in devices.values())
                  and len(set(devices.values())) == len(devices), 'device identity mismatch')
        return {**{key: manifest[key] for key in ('run_id', 'request_id', 'app_id', 'build_id', 'product_commit')},
                'device_ids': devices, 'schema': fixture['schema'], 'fixture_id': fixture['fixture_id'],
                'business': business}
    except (KeyError, TypeError, AttributeError):
        raise EvidenceError('missing recovery identity fields') from None


def match_identity(value, identity, label):
    check(canonical(value) == canonical(identity), label + ' identity mismatch')


def device_stage_evidence(output, stage, identity, paths):
    """Use the same original Maestro files before dispatch and during offline review."""
    run_id = identity['run_id']
    device = identity['device_ids']['B']
    paths = [relative_path(name) for name in paths]
    folders = {path.parts[:2] for path in paths}
    check(len(folders) == 1, 'expected a single UI attempt')
    folder, = folders
    check(len(folder) == 2 and folder[0] == 'ui' and folder[1].startswith(f'{run_id}-message-{stage}.'),
          'foreign UI source')
    expected_shot = 'b-chat-ready.png' if stage == 'b-ready' else 'b-chat-received.png'
    sources = {}
    originals = {}
    shots = 0
    for path in paths:
        name = path.as_posix()
        parts = path.parts[2:]
        data = read_local(output, name)
        sources[name] = digest(data)
        if len(parts) == 1 and parts[0] in {'receipt.json', 'junit.xml', 'hierarchy.json'}:
            originals[parts[0]] = data
        elif len(parts) == 4 and parts[0] == 'debug' and parts[2:] == ('takeScreenshot', expected_shot):
            check(data.startswith(b'\x89PNG\r\n\x1a\n') and data.endswith(b'IEND\xaeB\x60\x82'),
                  'missing or truncated chat screenshot')
            shots += 1
    check(len(originals) == 3 and shots == 1, 'missing or ambiguous UI evidence for ' + stage)
    receipt = parse_json(originals['receipt.json'])
    check(all(receipt[key] == identity[key] for key in ('run_id', 'request_id', 'schema', 'app_id', 'product_commit'))
          and receipt['device_id'] == device and receipt['metro']['bundle_sha256'] == identity['build_id']
          and receipt['stage'] == 'message-' + stage and receipt['status'] == 'passed'
          and receipt['junit_summary']['exit_code'] == 0, 'UI receipt mismatch')
    validate_chat_ui(json.loads(originals['hierarchy.json']), run_id, empty=stage == 'b-ready')
    raw = originals['junit.xml']
    # A repository-relative expectation also accepts Maestro's exact absolute checkout path.
    validate_junit_case(raw, stage, MESSAGE_FLOWS[stage], device=device)
    xml = ET.fromstring(raw)
    props = ET.SubElement(xml, 'properties')
    for key, value in dict(identity, stage=stage, identity_sha256=digest(canonical(identity))).items():
        if isinstance(value, str):
            ET.SubElement(props, 'property', name=key, value=value)
    return dict(junit=ET.tostring(xml), sources=sources)


def validate_artifact(data, spec, identity, *, passed=True):
    if spec['kind'] == 'junit':
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise EvidenceError('malformed JUnit: ' + spec['path']) from None
        properties = root.findall('./properties/property')
        mapping = {p.get('name'): p.get('value') for p in properties}
        check(len(mapping) == len(properties) and mapping.get('identity_sha256') == digest(canonical(identity))
              and all(mapping.get(key) == value for key, value in identity.items() if isinstance(value, str))
              and mapping.get('stage') == spec['stage'],
              'JUnit identity mismatch: ' + spec['path'])
        check(spec['stage'] in MESSAGE_FLOWS, 'wrong JUnit stage')
        check(len(identity['device_ids']) == 1, 'recovery v1 requires one UI device')
        validate_junit_case(data, spec['stage'], MESSAGE_FLOWS[spec['stage']],
                            device=next(iter(identity['device_ids'].values())), passed=passed)
    else:
        value = parse_json(data)
        match_identity(value.get('identity'), identity, spec['path'])
        check(value.get('stage') == spec['stage'], 'artifact stage mismatch: ' + spec['path'])


def scan_files(root):
    files = set()
    for folder, directories, names in os.walk(root, followlinks=False):
        for name in directories + names:
            path = Path(folder) / name
            check(not path.is_symlink(), 'symlink in run directory: ' + str(path.relative_to(root)))
        if Path(folder) == root:
            directories[:] = [name for name in directories if name != '.recovery']
        for name in names:
            files.add(str((Path(folder) / name).relative_to(root)))
    return files


def build_index(root, *, extra_files=()):
    root = local_root(root)
    name, manifest, manifest_sha = load_manifest(root)
    identity = identity_for(manifest)
    specs = manifest['recovery_contract'].get('artifacts')
    check(isinstance(specs, list), 'missing manifest artifact list')
    entries, paths = [], set()
    for spec in specs:
        check(isinstance(spec, dict), 'invalid artifact specification')
        path = spec.get('path')
        relative_path(path)
        check(path not in paths and path not in CONTROL and not path.startswith('.'), 'duplicate or reserved artifact path')
        paths.add(path)
        check(spec.get('kind') in {'json', 'junit', 'verify', 'result', 'intent'} and spec.get('stage') in STAGES
              and type(spec.get('required')) is bool and spec['required'] is True, 'invalid artifact type or stage')
        expected_stage = {'junit': 'b-receive', 'verify': 'verifier', 'result': 'verifier', 'intent': 'a-send'}
        if manifest.get('flow_revision') == 'recovery-message-v1' and spec['stage'] == 'b-ready':
            expected_stage['junit'] = 'b-ready'
        check(spec['kind'] == 'json' or spec['stage'] == expected_stage[spec['kind']], 'artifact kind/stage mismatch')
        check(isinstance(spec.get('generated_at'), str) and spec['generated_at'], 'missing generation timestamp')
        check(type(spec.get('size')) is int and spec['size'] > 0
              and re.fullmatch('[0-9a-f]{64}', str(spec.get('sha256'))), 'missing artifact digest')
        raw = read_local(root, path)
        # Validate semantic identity before accepting a re-recorded digest.
        passed = True
        if manifest.get('flow_revision') == 'recovery-message-v1' and spec['kind'] == 'junit':
            stage = parse_json(read_local(root, spec['stage'] + '.json'))
            passed = stage.get('status') != 'failed'
            if passed and manifest['recovery_contract']['evidence_level'] == 'device':
                original = device_stage_evidence(root.parent, spec['stage'], identity, stage['sources'])
                check(original['sources'] == stage['sources'] and original['junit'] == raw,
                      'UI evidence changed: ' + spec['stage'])
        validate_artifact(raw, spec, identity, passed=passed)
        check(spec['size'] == len(raw) and spec['sha256'] == digest(raw), 'artifact digest mismatch: ' + path)
        entries.append({**spec, 'referenced_by_other_run': False})
    files = scan_files(root)
    temporary = {name for name in files if name.startswith('.') and name.endswith('.tmp')}
    check(files <= paths | CONTROL | temporary | set(extra_files),
          'unlisted evidence: ' + ', '.join(sorted(files - paths - CONTROL - temporary - set(extra_files))))
    journal = read_local(root, 'stages.jsonl', allow_empty=True) if 'stages.jsonl' in files else b''
    return {'index_version': 1, 'identity': identity, 'manifest': name, 'manifest_sha256': manifest_sha,
            'journal_sha256': digest(journal), 'files': entries}


def save_index(root, index):
    write_exclusive(root, 'artifact-index.json', index)


def recovery_history(root):
    """Only validated, chain-bound observations may live outside the original seal."""
    directory = local_root(root) / '.recovery'
    if not directory.exists():
        return [], set()
    local_root(directory)
    previous = []
    prior_observation_paths = set()
    for path in sorted(directory.iterdir()):
        check(path.name.endswith('.json') and path.stem.isdigit(), 'incomplete recovery publication requires manual review')
        receipt = parse_json(read_local(root, '.recovery/' + path.name))
        check(path.name == f'{len(previous) + 1:06d}.json'
              and receipt.get('recovery_count') == len(previous) + 1, 'recovery receipt sequence mismatch')
        check(receipt.get('previous_receipt_sha256') == (digest(canonical(previous[-1])) if previous else None)
              and receipt.get('replay_allowed') is False and receipt.get('status') in STATUSES,
              'recovery receipt chain mismatch')
        for key, source in receipt.get('observations', {}).items():
            check(key in {'lookup', 'cleanup', 'intent'}, 'unknown recovery observation')
            raw = read_local(root, source['path'])
            check(digest(raw) == source['sha256'] and parse_json(raw) == source['result'],
                  'prior recovery observation changed: ' + source['path'])
            match_identity(source['result'].get('identity'), receipt.get('identity'), 'prior observation')
            prior_observation_paths.add(source['path'])
        previous.append(receipt)
    return previous, prior_observation_paths


def validate_index(root, *, extra_files=None):
    if extra_files is None:
        previous, extra_files = recovery_history(root)
        if previous:
            identity = identity_for(load_manifest(root)[1])
            for receipt in previous:
                if receipt.get('identity'):
                    match_identity(receipt['identity'], identity, 'recovery history')
    recorded = parse_json(read_local(root, 'artifact-index.json'))
    observed = build_index(root, extra_files=extra_files)
    check(canonical(recorded) == canonical(observed), 'artifact index and manifest disagree')
    return recorded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_dir', type=Path)
    parser.add_argument('--create', action='store_true', help='Seal once without overwriting an existing index')
    args = parser.parse_args()
    try:
        if args.create:
            save_index(args.run_dir, build_index(args.run_dir))
        result = validate_index(args.run_dir)
        print(json.dumps({'status': 'indexed', 'files': len(result['files']), 'run_id': result['identity']['run_id']}))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(json.dumps({'status': 'rejected', 'reason': str(error)}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
