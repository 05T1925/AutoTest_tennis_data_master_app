"""Retain two-round evidence for the recovery-message adapter substitute suite."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


class RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.successes = []

    def addSuccess(self, test):
        self.successes.append(test)
        super().addSuccess(test)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def summarize(case):
    root = case / 'worker/run' if (case / 'worker/run').exists() else case / 'artifacts/run'
    manifest = read(root / 'manifest.json')
    child = read(case / 'child.json')
    recoveries = sorted((root / '.recovery').glob('*.json'))
    latest = read(recoveries[-1]) if recoveries else {}
    journal = root / 'stages.jsonl'
    events = [json.loads(raw) for raw in journal.read_bytes().splitlines()] if journal.exists() else []
    index = root / 'artifact-index.json'
    cleanup = root / 'cleanup.json'
    business = manifest.get('recovery_contract', {}).get('business', {})
    arrivals = case.glob('product/artifacts/backend/fixture-lifecycle/*/message-posts.jsonl')
    return dict(scenario=case.name, run_id=manifest.get('run_id'), manifest_status=manifest.get('status'),
                client_message_id=business.get('client_message_id'), message_id=latest.get('message_id'),
                active_stage=events[-1]['stage'] if events and events[-1]['status'] == 'running' else None,
                checkpoint=child.get('checkpoint'), signal=child.get('signal'), child_exit=child.get('exit_code'),
                reaped=child.get('reaped'), post_count=sum(len(p.read_bytes().splitlines()) for p in arrivals),
                sender_gets=child.get('gets'), recovery_gets=len(list(root.glob('lookup-*.json'))),
                recovery_count=len(recoveries), recovery=latest.get('status'), recovery_exit=latest.get('exit_code'),
                ui=latest.get('ui'), api=latest.get('api'), verifier=latest.get('business_verifier'),
                artifact_index_sha256=sha256(index) if index.exists() else None,
                indexed_paths=[item['path'] for item in read(index).get('files', [])],
                cleanup_sha256=sha256(cleanup) if cleanup.exists() else None,
                cleanup={k: v for k, v in read(cleanup).items() if k not in {'identity', 'run_id', 'schema'}})


def compare(first, second):
    keys = ('source_sha256', 'scenarios', 'exit_code', 'test_count', 'passed', 'failed', 'errors')
    left, right = [read(path / 'summary.json') for path in (first, second)]
    matches = {key: left[key] == right[key] for key in keys}
    rows = []
    for a, b in zip(left['runs'], right['runs'], strict=True):
        variable = ('run_id', 'client_message_id', 'message_id', 'artifact_index_sha256', 'cleanup_sha256')
        changes = [k for k in a if (bool(a[k]) != bool(b[k]) if k in variable else a[k] != b[k])]
        hashes = {key: [a[key], b[key]] for key in ('artifact_index_sha256', 'cleanup_sha256')}
        for directory, record in ((first, a), (second, b)):
            case = directory / 'cases' / record['scenario']
            root = case / 'worker/run' if (case / 'worker/run').exists() else case / 'artifacts/run'
            for key, name in [('artifact_index_sha256', 'artifact-index.json'), ('cleanup_sha256', 'cleanup.json')]:
                if record[key] and sha256(root / name) != record[key]:
                    changes.append(name)
        if a['run_id'] == b['run_id'] or a['post_count'] > 1:
            changes.append('run identity or write count')
        rows.append(dict(scenario=a['scenario'], differences=changes, **hashes))
    ok = all(matches.values()) and left['exit_code'] == 0 and rows and not any(r['differences'] for r in rows)
    print(json.dumps(dict(matches=matches, passed=bool(ok), comparisons=rows), indent=2))
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--compare-with', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    output = args.directory.absolute()
    if args.compare_with:
        return compare(output, args.compare_with.absolute())
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.environ["AUTOTEST_RECOVERY_MESSAGE_ARTIFACTS"] = str(output / "cases")
    (output / "cases").mkdir(mode=0o700)

    suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_recovery_message_adapter")
    with (output / "unittest.log").open("w", encoding="utf-8") as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2, resultclass=RecordingResult).run(suite)
    exit_code = 0 if result.wasSuccessful() else 1
    outcomes = {case.id().rsplit(".", 1)[-1]: "passed" for case in result.successes}
    outcomes.update({case.id().rsplit(".", 1)[-1]: "failed" for case, _ in result.failures})
    outcomes.update({case.id().rsplit(".", 1)[-1]: "error" for case, _ in result.errors})

    run_records = [summarize(path) for path in sorted((output / "cases").iterdir())]

    testsuite = ET.Element("testsuite", {
        "tests": str(result.testsRun), "failures": str(len(result.failures)),
        "errors": str(len(result.errors)), "skipped": str(len(result.skipped)),
    })
    for name, status in sorted(outcomes.items()):
        case = ET.SubElement(testsuite, "testcase", {"name": name, "classname": "recovery_message_adapter"})
        if status == "failed":
            ET.SubElement(case, "failure", {"message": "substitute assertion failed"})
        elif status == "error":
            ET.SubElement(case, "error", {"message": "substitute test errored"})
    ET.ElementTree(testsuite).write(output / "junit.xml", encoding="utf-8", xml_declaration=True)

    sources = ["scripts/recovery_message_adapter.py", "scripts/send_foreground_fixture_message.py",
               "scripts/process_recovery.py", "scripts/artifact_index.py",
               "scripts/recovery_message_evidence.py", "scripts/run_recovery_message.py",
               "scripts/verify_foreground_fixture_message.py", "adapters/tennis_backend/mobile_message_fixture.py",
               "tests/recovery_message/run_suite.py", "tests/recovery_message/check_experiments.py",
               "tests/test_recovery_message_adapter.py"]
    summary = {
        "command": [sys.executable, *sys.argv],
        "suite": "recovery_message_adapter_substitute",
        "evidence_level": "substitute",
        "test_count": result.testsRun,
        "passed": len(result.successes),
        "failed": len(result.failures),
        "errors": len(result.errors),
        "exit_code": exit_code,
        "scenarios": outcomes,
        "runs": run_records,
        "source_sha256": {name: sha256(ROOT / name) for name in sources},
    }
    (output / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    (output / "summary.json").chmod(0o600)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
