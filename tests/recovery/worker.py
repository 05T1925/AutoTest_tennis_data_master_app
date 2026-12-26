"""Local file-backed service substitute with deterministic SIGKILL barriers."""
import json
import os
from pathlib import Path
import signal
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.recovery.support import RecoveryCase, STAGES, write
from scripts.artifact_index import identity_for, write_exclusive


def barrier():
    print('READY', flush=True)
    signal.pause()
    raise RuntimeError('barrier unexpectedly resumed')


def cleanup_substitute(folder, boundary):
    """Only touch disposable sentinel files created by this recovery test."""
    identity = identity_for(json.loads((folder / 'run/manifest.json').read_bytes()))
    resources = folder / 'synthetic-resources'
    names = ('schema', 'fixture-files', 'process', 'device-lock')
    if boundary == 'cleanup-after-schema':
        resources.mkdir(mode=0o700)
        for name in names:
            write(resources / name, {'synthetic': True})
    for name in names:
        (resources / name).unlink(missing_ok=True)
        if name == 'schema' and boundary == 'cleanup-after-schema':
            barrier()
    receipt = {'identity': identity, 'stage': 'cleanup', 'status': 'passed', 'independent': True,
               'schema_absent': not (resources / 'schema').exists(),
               'fixture_files_absent': not (resources / 'fixture-files').exists(),
               'processes_stopped': not (resources / 'process').exists(),
               'device_lock_released': not (resources / 'device-lock').exists(), 'write_count': 1}
    write_exclusive(folder / 'run', 'cleanup-' + boundary + '.json', receipt)


def main():
    folder, boundary = Path(sys.argv[1]).resolve(), sys.argv[2]
    if boundary.startswith('cleanup-'):
        cleanup_substitute(folder, boundary)
        return
    case = RecoveryCase()
    # Reuse the real manifest/journal entry points, with an isolated synthetic service.
    os.environ['AUTOTEST_RECOVERY_ARTIFACTS'] = str(folder)
    case.setUp()
    case.run.rename(folder / 'run')
    case.run = folder / 'run'
    write(folder / 'service.json', {'posts': []})
    for stage in STAGES:
        case.event(stage, 'running')
        if boundary == stage:
            barrier()
        if stage == 'a-send':
            write_exclusive(case.run, 'intent.json', {'identity': case.identity(), 'stage': 'a-send', 'outcome': 'unknown'})
            if boundary == 'before-post':
                barrier()
            # This is the only simulated business write. Recovery has no service write API.
            write(folder / 'service.json', {'posts': [{'client_message_id': case.identity()['business']['client_message_id'],
                                                     'message_id': 'offline-message'}]})
            if boundary == 'response-lost':
                case.event(stage, 'unknown')
                barrier()
            if boundary == 'after-post':
                barrier()
        case.event(stage)
    raise RuntimeError('unknown interruption boundary')


if __name__ == '__main__':
    main()
