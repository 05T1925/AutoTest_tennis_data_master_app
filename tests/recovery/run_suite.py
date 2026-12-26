"""Run recovery counterexamples once in a new private artifact directory."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.artifact_index import now, write_exclusive


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.scenarios = []
        self.subtest_index = 0

    def startTest(self, test):
        super().startTest(test)
        self.subtest_index = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.scenarios.append({'test': test.id(), 'status': 'passed', 'exit_code': 0})

    def addFailure(self, test, error):
        super().addFailure(test, error)
        self.scenarios.append({'test': test.id(), 'status': 'failed', 'exit_code': 1})

    def addError(self, test, error):
        super().addError(test, error)
        self.scenarios.append({'test': test.id(), 'status': 'error', 'exit_code': 1})

    def addSubTest(self, test, subtest, error):
        super().addSubTest(test, subtest, error)
        self.subtest_index += 1
        self.scenarios.append({'test': test.id(), 'subtest': self.subtest_index,
                               'status': 'passed' if error is None else 'failed',
                               'exit_code': int(error is not None)})


def git_head(path):
    return subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    output = args.output.absolute()
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    os.environ['AUTOTEST_RECOVERY_ARTIFACTS'] = str(output)
    suite = unittest.defaultTestLoader.loadTestsFromNames(['tests.test_artifact_index', 'tests.test_process_recovery'])
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=RecordedResult).run(suite)
    exit_code = int(not result.wasSuccessful())
    write_exclusive(output, 'results.json', {'started_from': git_head(ROOT), 'recorded_at': now(),
                    'evidence_level': 'substitute', 'tests': result.testsRun, 'failures': len(result.failures),
                    'errors': len(result.errors), 'exit_code': exit_code, 'scenarios': result.scenarios,
                    'command': [sys.executable, *sys.argv],
                    'sources': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in [ROOT / 'scripts/artifact_index.py', ROOT / 'scripts/process_recovery.py',
                                          *sorted((ROOT / 'tests/recovery').glob('*.py')),
                                          ROOT / 'tests/test_artifact_index.py', ROOT / 'tests/test_process_recovery.py']}})
    log = output / 'unittest.log'
    log.write_text(stream.getvalue())
    log.chmod(0o600)
    junit = ET.Element('testsuite', name='offline-process-recovery', tests=str(len(result.scenarios)),
                       failures=str(sum(s['exit_code'] for s in result.scenarios)), errors='0')
    for scenario in result.scenarios:
        case = ET.SubElement(junit, 'testcase', name=scenario['test'], classname='substitute')
        if scenario['status'] != 'passed':
            ET.SubElement(case, 'failure').text = scenario['status']
    path = output / 'junit.xml'
    path.write_bytes(ET.tostring(junit, encoding='utf-8', xml_declaration=True))
    path.chmod(0o600)
    print(json.dumps({'output': str(output), 'tests': result.testsRun, 'exit_code': exit_code}))
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
