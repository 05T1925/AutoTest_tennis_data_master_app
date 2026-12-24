"""Cross-process checks for the stable machine-wide device lock namespace."""
import multiprocessing
from pathlib import Path
import select
import subprocess
import sys
from pathlib import Path
import select
import subprocess
import sys
import unittest

from scripts import device_lock

DEVICE_A = '00000000-0000-4000-8000-000000000001'
DEVICE_B = '00000000-0000-4000-8000-000000000002'
try:
    PROCESS_CONTEXT = multiprocessing.get_context('fork')
except ValueError:
    PROCESS_CONTEXT = multiprocessing.get_context()


def hold_device(device, acquired, release):
    with device_lock.claim_devices('ios', [device], request_id='lock-test'):
        acquired.set()
        release.wait(10)


class DeviceLockTest(unittest.TestCase):
    def test_same_device_is_exclusive_and_other_device_can_run(self):
        acquired, release = PROCESS_CONTEXT.Event(), PROCESS_CONTEXT.Event()
        process = PROCESS_CONTEXT.Process(target=hold_device, args=(DEVICE_A, acquired, release))
        process.start()
        try:
            self.assertTrue(acquired.wait(5), 'first process did not acquire the device')
            with self.assertRaises(device_lock.DeviceBusy):
                with device_lock.claim_devices('ios', [DEVICE_A.lower()], request_id='second-run'):
                    self.fail('same device was concurrently claimed')
            with device_lock.claim_devices('ios', [DEVICE_B], request_id='parallel-run'):
                self.assertTrue(True)
        finally:
            release.set()
            process.join(5)
            if process.is_alive():
                process.terminate()
                process.join(5)
        self.assertEqual(process.exitcode, 0)

    def test_process_crash_releases_kernel_lock_without_deleting_lock_file(self):
        acquired, release = PROCESS_CONTEXT.Event(), PROCESS_CONTEXT.Event()
        process = PROCESS_CONTEXT.Process(target=hold_device, args=(DEVICE_A, acquired, release))
        process.start()
        self.assertTrue(acquired.wait(5))
        path = device_lock.lock_path('ios', DEVICE_A)
        self.assertTrue(path.is_file())
        process.terminate()
        process.join(5)
        self.assertNotEqual(process.exitcode, 0)
        with device_lock.claim_devices('ios', [DEVICE_A], request_id='recovered-run'):
            self.assertTrue(path.is_file())

    def test_live_driver_keeps_lock_after_wrapper_is_killed(self):
        driver = "import sys; print('ready', flush=True); sys.stdin.readline()"
        command = [sys.executable, str(Path(device_lock.__file__).resolve()), '--platform', 'ios',
                   '--device', DEVICE_A, '--', sys.executable, '-c', driver]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0], 'driver did not start')
                self.assertEqual(process.stdout.readline(), b'ready\n')
                process.kill()
                process.wait(timeout=5)
                with self.assertRaises(device_lock.DeviceBusy):
                    with device_lock.claim_devices('ios', [DEVICE_A]):
                        self.fail('live driver lost the lock when wrapper exited')
            finally:
                process.stdin.close()
                # EOF confirms the surviving device child has exited and closed the inherited descriptor.
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                self.assertEqual(process.stdout.read(), b'')
        with device_lock.claim_devices('ios', [DEVICE_A]):
            self.assertTrue(device_lock.device_fds())

    def test_live_driver_keeps_lock_after_wrapper_is_killed(self):
        driver = "import sys; print('ready', flush=True); sys.stdin.readline()"
        command = [sys.executable, str(Path(device_lock.__file__).resolve()), '--platform', 'ios',
                   '--device', DEVICE_A, '--', sys.executable, '-c', driver]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0], 'driver did not start')
                self.assertEqual(process.stdout.readline(), b'ready\n')
                process.kill()
                process.wait(timeout=5)
                with self.assertRaises(device_lock.DeviceBusy):
                    with device_lock.claim_devices('ios', [DEVICE_A]):
                        self.fail('live driver lost the lock when wrapper exited')
            finally:
                process.stdin.close()
                # EOF confirms the surviving device child has exited and closed the inherited descriptor.
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                self.assertEqual(process.stdout.read(), b'')
        with device_lock.claim_devices('ios', [DEVICE_A]):
            self.assertTrue(device_lock.device_fds())

    def test_lock_identity_uses_platform_and_device_not_artifact_path(self):
        self.assertNotEqual(device_lock.lock_path('ios', DEVICE_A), device_lock.lock_path('ios', DEVICE_B))
        self.assertNotEqual(device_lock.lock_path('ios', DEVICE_A), device_lock.lock_path('android', 'emulator-5554'))


if __name__ == '__main__':
    unittest.main()
