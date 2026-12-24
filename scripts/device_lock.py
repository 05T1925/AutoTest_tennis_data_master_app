"""Machine-wide nonblocking locks shared by every AutoTest device runner."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from uuid import uuid4


_device_fds = ContextVar("device_lock_fds", default=())


def device_fds():
    """Pass only these descriptors to subprocesses which operate the device."""
    return _device_fds.get()


class DeviceBusy(RuntimeError):
    pass


def lock_root():
    # Stable across checkouts and artifact directories. Do not use TMPDIR here.
    root = Path("/private/tmp" if sys.platform == "darwin" else "/tmp") / f"tennis-autotest-device-locks-{os.getuid()}"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not root.is_dir() or root.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("unsafe_device_lock_directory")
    return root


def validate(platform, device):
    if platform not in {"ios", "android"} or not isinstance(device, str):
        raise ValueError("invalid_device_identity")
    valid = re.fullmatch(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", device) if platform == "ios" else re.fullmatch(r"(?:emulator-[0-9]+|[A-Za-z0-9._:-]{1,128})", device)
    if not valid:
        raise ValueError("invalid_device_identity")
    return device.upper() if platform == "ios" else device


def lock_path(platform, device):
    device = validate(platform, device)
    identity = hashlib.sha256(f"{platform}:{device}".encode()).hexdigest()
    return lock_root() / f"{identity}.lock"


@contextmanager
def claim_devices(platform, devices, *, request_id=None):
    unique = sorted({validate(platform, device) for device in devices})
    fds = []
    with ExitStack() as stack:
        for device in unique:
            path = lock_path(platform, device)
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            stream = stack.enter_context(os.fdopen(fd, "r+"))
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise DeviceBusy(f"device_busy:{platform}") from None
            stream.seek(0)
            stream.truncate()
            stream.write(json.dumps({"platform": platform, "device_sha256": hashlib.sha256(device.encode()).hexdigest(),
                                     "pid": os.getpid(), "request_id": request_id or str(uuid4()),
                                     "claimed_at": time.time()}))
            stream.flush()
            os.fsync(stream.fileno())
            fds.append(stream.fileno())
        token = _device_fds.set((*device_fds(), *fds))
        try:
            yield
        finally:
            _device_fds.reset(token)


def run_command(platform, devices, command):
    if not command:
        raise ValueError("command_required")
    child = None
    with claim_devices(platform, devices, request_id=str(uuid4())):
        old_handlers = {}
        def forward(signum, frame):
            if child is not None and child.poll() is None:
                child.send_signal(signum)
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            old_handlers[sig] = signal.signal(sig, forward)
        try:
            child = subprocess.Popen(command, pass_fds=device_fds())
            status = child.wait()
            return status if status >= 0 else 128 - status
        finally:
            if child is not None and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("ios", "android"), required=True)
    parser.add_argument("--device", action="append", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    try:
        return run_command(args.platform, args.device, command)
    except (DeviceBusy, ValueError, OSError) as error:
        print(f"device lock: {error}", file=sys.stderr)
        return 75 if isinstance(error, DeviceBusy) else 2


if __name__ == "__main__":
    raise SystemExit(main())
