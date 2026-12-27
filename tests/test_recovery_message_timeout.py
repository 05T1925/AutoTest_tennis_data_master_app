import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_recovery_message as runner


class FakeParent:
    def __init__(self, events):
        self.events = list(events)
        self.poll_timeouts = []

    def poll(self, timeout):
        self.poll_timeouts.append(timeout)
        return bool(self.events)

    def recv(self):
        if not self.events:
            raise EOFError
        return self.events.pop(0)

    def send(self, value):
        raise AssertionError(f'unexpected parent send: {value!r}')

    def close(self):
        return None


class FakeChild:
    def close(self):
        return None


class FakeProcess:
    pid = 4321

    def __init__(self, alive=True, exitcode=None):
        self.alive = alive
        self.exitcode = exitcode
        self.killed = False

    def start(self):
        return None

    def is_alive(self):
        return self.alive

    def kill(self):
        self.killed = True
        self.alive = False
        self.exitcode = -9

    def join(self, timeout=None):
        return None


class FakeContext:
    def __init__(self, parent, child, process):
        self.parent = parent
        self.child = child
        self.process = process

    def Pipe(self):
        return self.parent, self.child

    def Process(self, target, args):
        return self.process


class RecoveryMessageTimeoutTest(unittest.TestCase):
    def test_stage_budget_includes_maestro_hierarchy_and_margin(self):
        self.assertEqual(runner.device_stage_timeout_seconds({}), 660)
        self.assertEqual(runner.device_stage_timeout_seconds({
            'MAESTRO_DRIVER_STARTUP_TIMEOUT': '240000',
        }), 780)
        for value in ('0', 'not-a-number', '600001'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'invalid_driver_startup_timeout'):
                runner.device_stage_timeout_seconds({'MAESTRO_DRIVER_STARTUP_TIMEOUT': value})

    def test_supervisor_refreshes_deadline_for_each_stage_and_cleanup(self):
        parent = FakeParent([
            ('stage_start', {'stage': 'b-ready', 'timeout_seconds': 12}),
            ('stage_done', 'b-ready'),
            ('stage_start', {'stage': 'cleanup', 'timeout_seconds': 14}),
            ('stage_done', 'cleanup'),
        ])
        process = FakeProcess()
        context = FakeContext(parent, FakeChild(), process)
        with tempfile.TemporaryDirectory() as directory, patch.object(runner.multiprocessing, 'get_context', return_value=context):
            directory = str(Path(directory).resolve())
            runner.local_root(Path(directory))
            diagnostics = {'run_id': 'run'}
            runner.supervise(Path(directory), Path(directory), Path(directory), object(), 'none', 'DEVICE', diagnostics)
            self.assertTrue(process.killed)
            self.assertAlmostEqual(parent.poll_timeouts[1], 12, places=2)
            self.assertAlmostEqual(parent.poll_timeouts[2], runner.PIPE_IDLE_TIMEOUT_SECONDS, places=2)
            self.assertAlmostEqual(parent.poll_timeouts[3], 14, places=2)
            self.assertEqual(diagnostics['timeout_stage'], None)
            self.assertEqual(diagnostics['timeout_reason'], 'worker_pipe_idle')
            self.assertEqual(json.loads((Path(directory) / 'child.json').read_text())['exit_code'], -9)

    def test_supervisor_records_worker_exit_without_killing_finished_process(self):
        parent = FakeParent([])
        process = FakeProcess(alive=False, exitcode=17)
        context = FakeContext(parent, FakeChild(), process)
        with tempfile.TemporaryDirectory() as directory, patch.object(runner.multiprocessing, 'get_context', return_value=context):
            directory = str(Path(directory).resolve())
            runner.local_root(Path(directory))
            diagnostics = {'run_id': 'run'}
            runner.supervise(Path(directory), Path(directory), Path(directory), object(), 'none', None, diagnostics)
            self.assertFalse(process.killed)
            self.assertEqual(diagnostics['timeout_reason'], 'worker_exit_without_event')
            self.assertEqual(diagnostics['exit_code'], 17)
            self.assertTrue(diagnostics['reaped'])
