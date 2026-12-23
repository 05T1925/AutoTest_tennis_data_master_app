"""Run two-device message flows from AutoTest against an explicit product checkout."""

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from uuid import UUID, uuid4


ROOT = Path(__file__).resolve().parents[1]
FLOWS = ROOT / "maestro" / "message"
FIXTURE = ROOT / "adapters" / "tennis_backend" / "mobile_message_fixture.py"
DEFAULT_MAESTRO_STAGE_TIMEOUT_SECONDS = 420
MAX_MAESTRO_STAGE_TIMEOUT_SECONDS = 900
sys.path.insert(0, str(FIXTURE.parent))
sys.path.insert(0, str(ROOT / "scripts"))
from artifact_hash import sha256_path  # noqa: E402
from build_manifest import android_artifact_manifest, BuildIdentityError  # noqa: E402
from local_network import HOST, NetworkError, matching_network  # noqa: E402
from run_manifest import add_evidence, create_run_manifest, write_manifest  # noqa: E402


class RunError(Exception):
    pass


class StageFailure(RunError):
    def __init__(self, stage, record, reason):
        super().__init__(f"{stage} failed: {reason}")
        self.stage = stage
        self.record = record
        self.reason = reason


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def atomic_json(path, value):
    path = Path(path)
    require(not path.is_symlink(), "Refusing to overwrite a symlinked run result.")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def read_private_json(path, label):
    path = Path(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 1024 * 1024,
                f"Expected a private, current-user {label} JSON file (mode 0600).")
        try:
            return json.loads(stream.read())
        except json.JSONDecodeError:
            raise RunError(f"The previous {label} JSON is corrupt.") from None


def validate_junit(path, stage, exit_code):
    if exit_code != 0:
        return "maestro_nonzero_exit", None
    if not path.is_file():
        return "junit_missing", None
    try:
        if path.stat().st_size > 1024 * 1024:
            return "junit_oversized", None
        data = path.read_bytes()
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            return "junit_unsafe_xml", None
        root = ET.fromstring(data)
    except (ET.ParseError, OSError, ValueError):
        return "junit_invalid_xml", None
    if root.tag not in {"testsuite", "testsuites"}:
        return "junit_invalid_root", None

    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    if not suites:
        return "junit_zero_tests", None
    cases = [case for suite in suites for case in suite.findall("testcase")]
    if not cases:
        return "junit_zero_tests", None
    for suite in suites:
        try:
            declared = int(suite.attrib.get("tests", "-1"))
            failures = int(suite.attrib.get("failures", "0"))
            errors = int(suite.attrib.get("errors", "0"))
            skipped = int(suite.attrib.get("skipped", "0"))
        except ValueError:
            return "junit_invalid_counts", None
        actual = len(suite.findall("testcase"))
        if declared != actual or declared < 1:
            return "junit_count_mismatch", None
        if failures or errors or skipped:
            return "junit_not_successful", None

    if len(cases) != 1:
        return "junit_unexpected_case_count", None
    if root.tag == "testsuites":
        totals = {"tests": "1", "failures": "0", "errors": "0", "skipped": "0"}
        if any(root.get(key, value) != value for key, value in totals.items()):
            return "junit_count_mismatch", None
    case = cases[0]
    expected_file = f"maestro/message/{stage}.yaml"
    actual_file = case.attrib.get("file", "").replace("\\", "/")
    if actual_file not in {expected_file, (FLOWS / f"{stage}.yaml").as_posix()}:
        return "junit_wrong_flow", None
    if case.find("failure") is not None or case.find("error") is not None or case.find("skipped") is not None:
        return "junit_not_successful", None
    if case.attrib.get("status", "").upper() != "SUCCESS":
        return "junit_not_successful", None
    return None, {"tests": len(cases), "failures": 0, "errors": 0, "skipped": 0}


def require(condition, message):
    if not condition:
        raise RunError(message)


def maestro_stage_timeout_seconds(env):
    raw = env.get("AUTOTEST_MAESTRO_STAGE_TIMEOUT_SECONDS", str(DEFAULT_MAESTRO_STAGE_TIMEOUT_SECONDS))
    try:
        seconds = int(raw)
    except (TypeError, ValueError):
        raise RunError("AUTOTEST_MAESTRO_STAGE_TIMEOUT_SECONDS must be an integer.") from None
    require(60 <= seconds <= MAX_MAESTRO_STAGE_TIMEOUT_SECONDS,
            "Maestro stage timeout must be between 60 and 900 seconds.")
    startup_raw = env.get("MAESTRO_DRIVER_STARTUP_TIMEOUT")
    if startup_raw:
        try:
            startup_ms = int(startup_raw)
        except (TypeError, ValueError):
            raise RunError("MAESTRO_DRIVER_STARTUP_TIMEOUT must be milliseconds.") from None
        require(0 < startup_ms <= seconds * 1000 - 30_000,
                "Maestro driver startup budget must leave 30 seconds for the stage flow and cleanup.")
    return seconds


def read_fixture(path):
    # Only consume the private regular file emitted by the existing fixture entry point.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 4096,
                "Expected a private, current-user fixture.json (mode 0600).")
        data = json.load(stream)
    run_id = data["run_id"]
    require(re.fullmatch(r"[0-9a-f]{12}", run_id) and data["schema"] == f"test_mobile_{run_id}",
            "The fixture run and schema do not match.")
    require(re.fullmatch(r"[0-9]{6}", data["code"]), "Invalid fixture login code.")
    require(isinstance(data.get("fixture_log"), str) and Path(data["fixture_log"]).is_absolute(),
            "The fixture must include its private AutoTest lifecycle evidence path.")
    for role in ("A", "B"):
        account = data["accounts"][role]
        require(re.fullmatch(r"120255501[0-9]{2}", account["phone"])
                and account["nickname"] == f"Mobile {role} {run_id}",
                "Expected synthetic A/B accounts from this fixture run.")
    require(data["accounts"]["A"]["phone"] != data["accounts"]["B"]["phone"]
            and data["accounts"]["A"]["user_id"] != data["accounts"]["B"]["user_id"],
            "The fixture accounts must be distinct.")
    return data


def capture(args, *, cwd=ROOT, timeout=30, env=None):
    # Raw output can contain private configuration or device details.
    return subprocess.run(args, cwd=cwd, env=env, check=True, capture_output=True,
                          text=True, timeout=timeout).stdout.strip()


def resolve_app(env, app_repo, platform):
    path = Path(env.get("TENNIS_APP_NETWORK_CONFIG", ""))
    require(path.is_absolute() and path.is_file(),
            "Set TENNIS_APP_NETWORK_CONFIG to the absolute file used by Metro and the build.")
    config = json.loads(capture(["./node_modules/.bin/expo", "config", "--type", "public", "--json"],
                                cwd=app_repo / "app", env=env))
    key = "bundleIdentifier" if platform == "ios" else "package"
    app_id = config.get(platform, {}).get(key, "")
    pattern = (r"[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9-]+)+" if platform == "ios"
               else r"([A-Za-z][A-Za-z0-9_]*\.)+[A-Za-z][A-Za-z0-9_]*")
    require(isinstance(app_id, str) and re.fullmatch(pattern, app_id) and app_id != "host.exp.Exponent",
            f"Expo must resolve {platform}.{key} from a confirmed product build configuration.")
    port, origin = matching_network(app_repo, path, platform)
    require(config.get("extra", {}).get("network", {}).get("public", {}).get("apiBaseUrl") == origin,
            "Expo and the fixture must agree on the platform's local API origin.")
    connection = http.client.HTTPConnection(HOST, port, timeout=5)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        require(response.status == 200 and json.loads(response.read(4096)) ==
                {"status": "ok", "environment": "development", "database": "ok"},
                "Start the local development fixture and wait for /health to show database=ok.")
    finally:
        connection.close()
    return app_id, origin


def device_build(serial, app_id):
    adb = ["adb", "-s", serial]
    require(capture([*adb, "get-state"], timeout=10) == "device" and
            capture([*adb, "shell", "getprop", "sys.boot_completed"], timeout=10) == "1",
            "Both dedicated Android emulators must be booted.")
    paths = capture([*adb, "shell", "pm", "path", app_id], timeout=10).splitlines()
    require(paths and all(re.fullmatch(r"package:/[A-Za-z0-9._~/=+-]+\.apk", line) for line in paths),
            "Install the confirmed build on both emulators.")
    hashes = {}
    for line in paths:
        path = line.removeprefix("package:")
        checksum = capture([*adb, "shell", "sha256sum", path], timeout=30).split(maxsplit=1)
        require(checksum and re.fullmatch(r"[0-9a-f]{64}", checksum[0]), "Could not identify the installed APK.")
        hashes[Path(path).name] = checksum[0]
    android = capture([*adb, "shell", "getprop", "ro.build.version.release"], timeout=10)
    package = capture([*adb, "shell", "dumpsys", "package", app_id], timeout=10)
    version_name = re.search(r"^\s*versionName=(\S+)", package, re.MULTILINE)
    version_code = re.search(r"^\s*versionCode=(\d+)", package, re.MULTILINE)
    require(version_name and version_code, "The installed package did not report a build version.")
    return {"android": android, "version_name": version_name[1],
            "version_code": version_code[1], "apk_sha256": dict(sorted(hashes.items()))}


def simulator_devices():
    try:
        data = json.loads(capture(["xcrun", "simctl", "list", "devices", "--json"], timeout=30))
    except (json.JSONDecodeError, subprocess.SubprocessError):
        raise RunError("Could not read the iOS Simulator inventory.") from None
    devices = {}
    for runtime, entries in data.get("devices", {}).items():
        if "iOS-" not in runtime:
            continue
        for entry in entries:
            devices[entry.get("udid", "").upper()] = {"runtime": runtime, **entry}
    return devices


def ios_udid(value):
    try:
        parsed = str(UUID(value)).upper()
    except ValueError:
        raise RunError("Provide a valid iOS Simulator UDID.") from None
    require(parsed == value.upper(), "Provide each iOS Simulator UDID in hyphenated form.")
    return parsed


def bundle_build(container, app_id):
    require(container.is_dir() and container.suffix == ".app", "Expected a product Simulator .app bundle.")
    with (container / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    version, build = info.get("CFBundleShortVersionString"), info.get("CFBundleVersion")
    require(info.get("CFBundleIdentifier") == app_id and version and build
            and "iPhoneSimulator" in info.get("CFBundleSupportedPlatforms", []),
            "Expected the confirmed product Simulator bundle with both version fields.")
    require((container / "main.jsbundle").is_file(),
            "Use a self-contained iOS Simulator build with an embedded main.jsbundle.")
    try:
        digest = sha256_path(container)
    except (OSError, ValueError):
        raise RunError("Could not hash the installed Simulator app contents.") from None
    return {"version": version, "build": build, "app_sha256": digest}


def ios_device_build(udid, app_id, devices):
    info = devices.get(udid)
    require(info and info.get("isAvailable") is True and info.get("state") == "Booted",
            "Both dedicated iOS Simulators must be available and booted.")
    try:
        capture(["xcrun", "simctl", "bootstatus", udid], timeout=30)
        container = capture(["xcrun", "simctl", "get_app_container", udid, app_id, "app"], timeout=20)
    except subprocess.SubprocessError:
        raise RunError("Wait for both iOS Simulators to finish booting and install the confirmed .app on each.") from None
    return {"runtime": info["runtime"], "name": info.get("name", ""),
            **bundle_build(Path(container), app_id)}


def matched_builds(args, platform, serials, app_id):
    if platform == "ios":
        reference = bundle_build(args.build_app.expanduser().resolve(), app_id)
        devices = simulator_devices()
        builds = {role: ios_device_build(udid, app_id, devices) for role, udid in serials.items()}
        require(builds["A"]["runtime"] == builds["B"]["runtime"] and
                all(all(build[key] == value for key, value in reference.items()) for build in builds.values()),
                "A and B must use the same iOS runtime and match the supplied Simulator .app.")
        build_id = reference["app_sha256"]
    else:
        try:
            reference = android_artifact_manifest(args.build_apk.expanduser().resolve(), app_id)
        except BuildIdentityError as error:
            raise RunError(str(error)) from None
        builds = {role: device_build(serial, app_id) for role, serial in serials.items()}
        require(builds["A"]["apk_sha256"] == builds["B"]["apk_sha256"],
                "A and B must have byte-identical installed APKs.")
        require(builds["A"]["android"] == builds["B"]["android"],
                "A and B must use the same Android runtime.")
        require(builds["A"]["apk_sha256"] == {"base.apk": reference["artifact_sha256"]},
                "Both installed Android builds must match the supplied trusted APK SHA-256.")
        build_id = reference["artifact_sha256"]
    return build_id, {role: {"serial_alias": role, "device_id": serials[role], **build}
                      for role, build in builds.items()}


@contextmanager
def claim_devices(platform, serials):
    locks = ROOT / "artifacts/maestro/device-locks"
    locks.mkdir(parents=True, exist_ok=True, mode=0o700)
    with ExitStack() as stack:
        for serial in sorted(serials):
            stream = stack.enter_context((locks / f"{platform}-{serial}.lock").open("a"))
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RunError("A device is already owned by another message runner in this checkout.") from None
        yield


def run_flow(artifacts, stage, serial, env):
    output = artifacts / stage
    output.mkdir(mode=0o700)
    print(f"Running {stage}", flush=True)
    junit = output / "junit.xml"
    record = {
        "stage": stage,
        "device_alias": next((alias for alias, value in json.loads(env.get("MAESTRO_DEVICE_MAP", "{}")).items()
                               if value == serial), "selected-device"),
        "started_at": utc_now(),
        "status": "running",
        "exit_code": None,
        "duration_ms": None,
        "junit": str(junit.relative_to(artifacts)),
        "maestro_log": f"{stage}/maestro.log",
        "debug": f"{stage}/debug",
        "screenshots": f"{stage}/screenshots",
        "failure_code": None,
    }
    result_path = output / "stage-result.json"
    atomic_json(result_path, record)
    stage_timeout = maestro_stage_timeout_seconds(env)
    started = time.monotonic()
    with (output / "maestro.log").open("wb") as log:
        try:
            result = subprocess.run([
                env.get("MAESTRO_BIN") or "maestro", "test", "--device", serial,
                "--debug-output", str(output / "debug"), "--flatten-debug-output",
                "--test-output-dir", str(output / "screenshots"),
                "--format", "junit", "--output", str(junit), str(FLOWS / f"{stage}.yaml"),
            ], env=env, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=stage_timeout)
        except (OSError, subprocess.SubprocessError) as error:
            reason = "maestro_timeout" if isinstance(error, subprocess.TimeoutExpired) else "maestro_execution_error"
            record.update(status="failed", failure_code=reason,
                          failure_type=type(error).__name__, ended_at=utc_now(),
                          duration_ms=round((time.monotonic() - started) * 1000))
            atomic_json(result_path, record)
            raise StageFailure(stage, record, "Maestro could not complete the stage.") from None
    record["exit_code"] = result.returncode
    record["duration_ms"] = round((time.monotonic() - started) * 1000)
    record["ended_at"] = utc_now()
    failure, summary = validate_junit(junit, stage, result.returncode)
    if failure:
        record.update(status="failed", failure_code=failure, junit_summary=summary)
        atomic_json(result_path, record)
        raise StageFailure(stage, record, f"{failure}; see the preserved JUnit and maestro.log.")
    record.update(status="passed", junit_summary=summary)
    atomic_json(result_path, record)
    return record


def snapshot_fixture_log(fixture, artifacts, manifest):
    source_value = fixture.get("fixture_log")
    if not source_value:
        return
    source = Path(source_value)
    expected = ROOT / "artifacts/backend/fixture-lifecycle" / fixture["run_id"] / "fixture.log"
    require(source.is_absolute() and source == expected,
            "Fixture lifecycle log must be the private AutoTest record for this run_id.")
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 65536,
                "Fixture lifecycle evidence must be private, regular and bounded.")
        contents = stream.read()
    target = artifacts / "fixture.log"
    temporary = artifacts / ".fixture.log.tmp"
    temporary.write_bytes(contents)
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)
    manifest.setdefault("evidence", {})["fixture_log"] = "fixture.log"


def require_empty_fixture(args, env):
    result = subprocess.run(
        [sys.executable, str(FIXTURE), "--app-repo", str(args.app_repo), "verify", str(args.fixture)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    require(result.returncode == 1 and not result.stdout and "Expected one persisted run message; found 0." in result.stderr,
            "The private DSN and empty run schema must pass the read-only fixture preflight.")


def verify_message_once(args, env, artifacts, run_id):
    output_path = artifacts / "verify-diagnostic.json"
    started = time.monotonic()
    command = [sys.executable, str(FIXTURE), "--app-repo", str(args.app_repo),
               "verify", str(args.fixture)]
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                                text=True, timeout=15)
    except subprocess.TimeoutExpired:
        diagnostic = {"classification": "unavailable", "reason": "timeout",
                      "duration_ms": round((time.monotonic() - started) * 1000),
                      "return_code": None}
        atomic_json(output_path, diagnostic)
        return diagnostic
    except (OSError, subprocess.SubprocessError) as error:
        diagnostic = {"classification": "unavailable", "reason": type(error).__name__,
                      "duration_ms": round((time.monotonic() - started) * 1000),
                      "return_code": None}
        atomic_json(output_path, diagnostic)
        return diagnostic

    stdout = result.stdout or ""
    stderr = result.stderr or ""
    diagnostic = {
        "classification": "unavailable",
        "return_code": result.returncode,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "stdout": stdout[:8192],
        "stderr": stderr[:8192],
    }
    if result.returncode == 0:
        try:
            receipt = json.loads(stdout)
        except json.JSONDecodeError:
            diagnostic["reason"] = "invalid_verifier_json"
        else:
            if (isinstance(receipt, dict) and receipt.get("run_id") == run_id
                    and type(receipt.get("count")) is int and receipt["count"] == 1
                    and all(isinstance(receipt.get(key), str) and receipt[key]
                            for key in ("message_id", "client_message_id"))):
                diagnostic.update(classification="unique_message", receipt=receipt)
            else:
                diagnostic["reason"] = "verifier_identity_or_count_mismatch"
    elif result.returncode == 1 and "Expected one persisted run message; found 0." in stderr:
        diagnostic.update(classification="zero_messages")
    elif result.returncode == 1 and "Expected one persisted run message; found at least 2." in stderr:
        diagnostic.update(classification="duplicate_messages")
    elif result.returncode == 1 and any(message in stderr for message in (
        "Active conversation members do not match A/B.",
        "Persisted message sender, conversation, type, status or client ID differs.",
    )):
        diagnostic.update(classification="ownership_mismatch")
    else:
        diagnostic["reason"] = "verifier_rejected_or_unavailable"
    atomic_json(output_path, diagnostic)
    return diagnostic


def foreground_gate(path, run_id):
    result = read_private_json(path / "result.json", "foreground result")
    manifest = read_private_json(path / "manifest.json", "foreground manifest")
    require(result.get("gate") == "foreground" and result.get("verified") is True
            and manifest.get("status") == "passed"
            and manifest.get("fixture", {}).get("run_id") == result.get("run_id")
            and re.fullmatch(r"[0-9a-f]{12}", result.get("run_id", ""))
            and result["run_id"] != run_id,
            "The background gate requires a successful, separate foreground fixture run.")
    return result["run_id"]


def verify_previous_foreground(args, fixture, platform, app_id, build_id, env, artifacts, manifest):
    run_id = fixture["run_id"]
    prior_id = foreground_gate(args.foreground_evidence, run_id)
    expected_root = (ROOT / "artifacts/maestro" / f"{platform}-message-{prior_id}").resolve()
    evidence_root = args.foreground_evidence.expanduser().resolve()
    require(evidence_root == expected_root,
            "Foreground evidence must be the AutoTest run directory for its own run_id and platform.")
    prior_manifest = read_private_json(evidence_root / "manifest.json", "foreground manifest")
    prior_run = read_private_json(evidence_root / "run.json", "foreground run receipt")
    prior_result = read_private_json(evidence_root / "result.json", "foreground result")
    identity = {
        "run_id": prior_id,
        "platform": platform,
        "app_id": app_id,
        "build_id": build_id,
        "database": fixture["database"],
        "fixture_dir": prior_manifest.get("fixture", {}).get("fixture_dir"),
    }
    require(identity["fixture_dir"] and Path(identity["fixture_dir"]).is_absolute(),
            "Foreground receipt is missing its original temporary fixture directory.")
    for label, item in (("manifest", prior_manifest), ("run.json", prior_run), ("result.json", prior_result)):
        actual = {
            "run_id": item.get("run_id") if label == "result.json" else
                item.get("fixture", {}).get("run_id") if label == "manifest" else
                item.get("fixture", {}).get("run_id"),
            "platform": item.get("platform"),
            "app_id": item.get("app_id"),
            "build_id": item.get("build_id"),
            "database": item.get("database") if label == "result.json" else
                item.get("fixture", {}).get("database"),
            "fixture_dir": item.get("fixture_dir") if label == "result.json" else
                item.get("fixture", {}).get("fixture_dir"),
        }
        require(actual == identity, f"Foreground {label} identity does not match the completed run.")
    require(all(item.get("run_id") == prior_id and item.get("status") == "passed"
                and item.get("fixture", {}).get("schema") == f"test_mobile_{prior_id}"
                for item in (prior_manifest, prior_run)),
            "Foreground UI, database and cleanup must all be passed for the same run.")
    prior_fixture_dir = Path(identity["fixture_dir"])
    require(prior_fixture_dir.name.startswith(f"tennis-mobile-{prior_id}-"),
            "Foreground fixture directory does not match its run_id.")
    cleanup_path = artifacts / "prior-cleanup-recheck.json"
    command = [sys.executable, str(FIXTURE), "--app-repo", str(args.app_repo),
               "check-cleanup", prior_id, "--tmp-root", str(prior_fixture_dir.parent),
               "--output", str(cleanup_path)]
    started = time.monotonic()
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                                text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        raise RunError("Foreground cleanup recheck could not run before background UI.") from None
    require(result.returncode == 0, "Foreground schema or temporary fixture cleanup is still present.")
    receipt = read_private_json(cleanup_path, "foreground cleanup recheck")
    require(receipt.get("run_id") == prior_id
            and receipt.get("schema") == f"test_mobile_{prior_id}"
            and receipt.get("schema_absent") is True
            and receipt.get("fixture_files_absent") is True,
            "Foreground cleanup recheck did not confirm this run's schema and temporary directory.")
    manifest["prior_cleanup_recheck"] = {
        "status": "passed",
        "run_id": prior_id,
        "receipt": cleanup_path.name,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }


def run(args, background, platform="android"):
    if platform == "ios":
        serials = {"A": ios_udid(args.a), "B": ios_udid(args.b)}
    else:
        serials = {"A": args.a, "B": args.b}
        require(all(re.fullmatch(r"emulator-[0-9]+", serial) for serial in serials.values()),
                "Provide two dedicated Android emulator serials.")
    require(serials["A"] != serials["B"], "Provide two distinct dedicated devices.")
    env = dict(os.environ, EXPO_NO_TELEMETRY="1", MAESTRO_CLI_NO_ANALYTICS="1")
    app_id, origin = resolve_app(env, args.app_repo, platform)
    fixture = read_fixture(args.fixture)
    run_id = fixture["run_id"]
    require(fixture.get("platform") == platform and fixture.get("api_origin") == origin,
            "Start a fresh fixture with the matching platform and API origin.")
    fixture_dir = args.fixture.parent.resolve()
    require(fixture_dir.name.startswith(f"tennis-mobile-{run_id}-"),
            "Use the original directory printed by fixture serve.")
    with claim_devices(platform, serials.values()):
        run_locked(args, env, fixture, fixture_dir, serials, app_id, origin, platform,
                   background=background)


def run_locked(args, env, fixture, fixture_dir, serials, app_id, origin, platform, background=False):
    run_id = fixture["run_id"]
    require_empty_fixture(args, env)
    require("2.14.0" in capture([env.get("MAESTRO_BIN") or "maestro", "--version"], env=env).splitlines(),
            "Use Maestro 2.14.0 with JDK 17.")
    build_id, builds = matched_builds(args, platform, serials, app_id)
    product_head = capture(["git", "rev-parse", "HEAD"], cwd=args.app_repo)
    autotest_head = capture(["git", "rev-parse", "HEAD"])
    manifest = create_run_manifest(
        request_id=str(uuid4()), run_id=run_id, platform=platform,
        task="two-account-message-background" if background else "two-account-message-foreground",
        app_id=app_id, api_origin=origin, product_commit=product_head,
        autotest_commit=autotest_head, build_id=build_id,
        build_source=args.build_source,
        fixture={"run_id": run_id, "schema": fixture["schema"],
                 "database": fixture["database"], "fixture_dir": str(fixture_dir)},
        devices=builds, flow_revision=autotest_head,
        owner=os.environ.get("AUTOTEST_DEVICE_OWNER", "local-message-runner"),
    )
    # Claim the run before touching either device; a failed send never triggers an implicit resend.
    artifacts = ROOT / "artifacts" / "maestro" / f"{platform}-message-{run_id}"
    artifacts.parent.mkdir(parents=True, exist_ok=True)
    try:
        artifacts.mkdir(mode=0o700)
    except FileExistsError:
        raise RunError("This fixture run was already attempted. Start a fresh fixture.") from None
    manifest_path = artifacts / "manifest.json"
    def save():
        write_manifest(manifest_path, manifest)
        # Keep the historical filename for existing consumers.
        write_manifest(artifacts / "run.json", manifest)

    manifest["status"] = "running"
    manifest["stage_results"] = []
    manifest["send_outcome"] = "not_attempted"
    manifest["diagnostics"] = {"business_verify": {"classification": "not_run", "calls": 0}}
    save()
    try:
        print(f"Private artifacts: {artifacts}", flush=True)
        snapshot_fixture_log(fixture, artifacts, manifest)
        save()
        if background:
            try:
                verify_previous_foreground(args, fixture, platform, app_id, build_id, env, artifacts, manifest)
            except (RunError, OSError, TypeError, ValueError, AttributeError) as error:
                reason = str(error) if isinstance(error, RunError) else "Missing or invalid foreground evidence."
                manifest["failure"] = {"stage": "foreground_cleanup", "code": "prior_gate_failed",
                                       "reason": reason}
                atomic_json(artifacts / "preflight-result.json", {
                    "status": "failed", "stage": "foreground_cleanup", "reason": reason,
                })
                raise RunError(reason) from None
            save()
        stages = [("B", "b-ready", "A")]
        if background:
            stages.append(("B", "b-background", "A"))
        stages.append(("A", "a-send", "B"))
        stages.append(("B", "b-restore" if background else "b-receive", "A"))
        for index, (role, stage, peer) in enumerate(stages):
            needs_login = stage in {"b-ready", "a-send"}
            flow_env = dict(
                env, MAESTRO_APP_ID=app_id,
                MAESTRO_FIXTURE_PEER=fixture["accounts"][peer]["nickname"],
                MAESTRO_FIXTURE_PHONE=fixture["accounts"][role]["phone"] if needs_login else "",
                MAESTRO_FIXTURE_CODE=fixture["code"] if needs_login else "",
                MAESTRO_FIXTURE_MESSAGE=f"mobile-e2e-{run_id}",
                MAESTRO_DEVICE_MAP=json.dumps(serials),
            )
            if stage == "a-send":
                manifest["send_outcome"] = "unknown"
                save()
            try:
                stage_record = run_flow(artifacts, stage, serials[role], flow_env)
            except StageFailure as error:
                manifest["stage_results"].append(error.record)
                for later_role, later_stage, _ in stages[index + 1:]:
                    manifest["stage_results"].append({
                        "stage": later_stage, "device_alias": later_role,
                        "status": "skipped", "failure_code": "prior_stage_failed",
                    })
                manifest["failure"] = {"stage": stage, "code": error.record["failure_code"],
                                       "reason": str(error)}
                manifest["status"] = "failed"
                if stage in {"a-send", "b-receive", "b-restore"}:
                    manifest["diagnostics"]["business_verify"] = {"classification": "running", "calls": 1}
                    save()
                    try:
                        diagnostic = verify_message_once(args, env, artifacts, run_id)
                    except (OSError, ValueError) as diagnostic_error:
                        diagnostic = {"classification": "unavailable", "reason": type(diagnostic_error).__name__}
                    diagnostic["calls"] = 1
                    manifest["diagnostics"]["business_verify"] = diagnostic
                raise
            if stage == "a-send":
                manifest["send_outcome"] = "ui_stage_passed"
            manifest["stage_results"].append(stage_record)
            add_evidence(manifest, "junit", f"{stage}/junit.xml")
            add_evidence(manifest, "screenshots", f"{stage}/screenshots")
            add_evidence(manifest, "page_trees", f"{stage}/debug/screen-hierarchy")
            save()

        print("Running read-only database verification", flush=True)
        diagnostic = verify_message_once(args, env, artifacts, run_id)
        diagnostic["calls"] = 1
        manifest["diagnostics"]["business_verify"] = diagnostic
        if diagnostic["classification"] != "unique_message":
            manifest["failure"] = {"stage": "database_verify", "code": diagnostic["classification"]}
            raise RunError(f"Read-only verifier classification: {diagnostic['classification']}.")
        receipt = diagnostic["receipt"]
        prefix = f"app-{fixture['accounts']['A']['user_id']}-{fixture['conversation_id']}-"
        require(receipt["client_message_id"].startswith(prefix),
                "The client message ID does not match the current App convention. Inspect UI evidence separately.")
        gate = "background" if background else "foreground"
        # Cleanup runs after the fixture process exits. The final status stays
        # verified until finalize_run.py consumes the independent cleanup receipt.
        manifest["status"] = "verified"
        manifest["evidence"]["verify"] = "verify.log"
        snapshot_fixture_log(fixture, artifacts, manifest)
        atomic_json(artifacts / "verify.log", receipt)
        save()
        atomic_json(artifacts / "result.json", {
            "run_id": run_id, "gate": gate, "verified": True,
            "platform": platform, "app_id": app_id, "build_id": build_id,
            "database": fixture["database"], "schema": fixture["schema"],
            "fixture_dir": str(fixture_dir), "message_id": receipt["message_id"],
            "client_message_id": receipt["client_message_id"],
        })
        print(f"{gate.title()} UI stages and read-only verification passed. Stop the fixture and confirm teardown.")
    except BaseException as error:
        manifest["status"] = "inconclusive" if isinstance(
            error, (KeyboardInterrupt, TimeoutError, subprocess.TimeoutExpired)
        ) else "failed"
        if "failure" not in manifest:
            manifest["failure"] = {"type": type(error).__name__}
        if isinstance(error, RunError):
            manifest["failure"].setdefault("reason", str(error))
        if isinstance(error, StageFailure):
            manifest["failure"]["stage"] = error.stage
            manifest["failure"]["code"] = error.record.get("failure_code")
        try:
            snapshot_fixture_log(fixture, artifacts, manifest)
        except (RunError, OSError) as evidence_error:
            manifest["diagnostics"]["fixture_log"] = {"classification": "unavailable",
                                                        "reason": type(evidence_error).__name__}
        save()
        raise


def main(platform):
    label = "iOS" if platform == "ios" else "Android"
    parser = argparse.ArgumentParser(description=f"Run the {label} two-device message gate.")
    parser.add_argument("--app-repo", required=True, type=Path, help="Product checkout with app/ and backend/")
    parser.add_argument("fixture", type=Path, help="Private fixture.json path printed by serve")
    parser.add_argument("--a", required=True, help="Sender device ID")
    parser.add_argument("--b", required=True, help="Recipient device ID")
    parser.add_argument("--background", action="store_true", help="Run the separate B background/resume gate")
    parser.add_argument("--foreground-evidence", type=Path,
                        help="Successful foreground run directory, required with --background")
    if platform == "ios":
        parser.add_argument("--build-app", type=Path, required=True,
                            help="Confirmed self-contained Simulator .app built for the local API")
    else:
        parser.add_argument("--build-apk", type=Path, required=True,
                            help="Confirmed debug APK whose identity and SHA-256 match both installed devices")
    parser.add_argument("--build-source", required=True,
                        help="Verified product build provenance: CI URL or exact local build command")
    try:
        os.umask(0o077)
        args = parser.parse_args()
        args.app_repo = args.app_repo.expanduser().resolve()
        require((args.app_repo / "app/app.config.ts").is_file()
                and (args.app_repo / "backend/tests/postgres_test_support.py").is_file(),
                "--app-repo must point to the tennis product checkout.")
        if args.background:
            require(args.foreground_evidence is not None,
                    "Pass --foreground-evidence from a successful separate run.")
        elif args.foreground_evidence is not None:
            raise RunError("--foreground-evidence requires --background.")
        run(args, args.background, platform)
        return 0
    except KeyboardInterrupt:
        return 130
    except (RunError, NetworkError) as error:
        print(f"{label} message: {error}", file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, http.client.HTTPException) as error:
        # Avoid rendering exception arguments, which may include paths or subprocess output.
        print(f"{label} message stopped ({type(error).__name__}); inspect the local fixture, toolchain and artifacts.",
              file=sys.stderr)
    return 1
