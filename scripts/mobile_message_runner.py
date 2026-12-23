"""Run two-device message flows from AutoTest against an explicit product checkout."""

import argparse
from contextlib import ExitStack, contextmanager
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
from uuid import UUID, uuid4


ROOT = Path(__file__).resolve().parents[1]
FLOWS = ROOT / "maestro" / "message"
FIXTURE = ROOT / "adapters" / "tennis_backend" / "mobile_message_fixture.py"
sys.path.insert(0, str(FIXTURE.parent))
sys.path.insert(0, str(ROOT / "scripts"))
from artifact_hash import sha256_path  # noqa: E402
from build_manifest import android_artifact_manifest, BuildIdentityError  # noqa: E402
from local_network import HOST, NetworkError, matching_network  # noqa: E402
from run_manifest import add_evidence, create_run_manifest, write_manifest  # noqa: E402


class RunError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise RunError(message)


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
    with (output / "maestro.log").open("wb") as log:
        result = subprocess.run([
            env.get("MAESTRO_BIN") or "maestro", "test", "--device", serial, "--debug-output", str(output / "debug"),
            "--flatten-debug-output", "--test-output-dir", str(output / "screenshots"),
            "--format", "junit", "--output", str(output / "junit.xml"), str(FLOWS / f"{stage}.yaml"),
        ], env=env, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    require(result.returncode == 0 and (output / "junit.xml").is_file(),
            f"{stage} did not pass with a JUnit report. See its private artifacts.")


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


def foreground_gate(path, run_id):
    with (path / "result.json").open(encoding="utf-8") as stream:
        result = json.load(stream)
    with (path / "manifest.json").open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    require(result.get("gate") == "foreground" and result.get("verified") is True
            and manifest.get("status") == "passed"
            and manifest.get("fixture", {}).get("run_id") == result.get("run_id")
            and re.fullmatch(r"[0-9a-f]{12}", result.get("run_id", ""))
            and result["run_id"] != run_id,
            "The background gate requires a successful, separate foreground fixture run.")
    return result["run_id"]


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
    prior_id = foreground_gate(args.foreground_evidence, run_id) if background else None
    with claim_devices(platform, serials.values()):
        run_locked(args, env, fixture, fixture_dir, serials, app_id, origin, platform, prior_id)


def run_locked(args, env, fixture, fixture_dir, serials, app_id, origin, platform, prior_id):
    run_id = fixture["run_id"]
    background = prior_id is not None
    require_empty_fixture(args, env)
    require("2.14.0" in capture([env.get("MAESTRO_BIN") or "maestro", "--version"], env=env).splitlines(),
            "Use Maestro 2.14.0 with JDK 17.")
    build_id, builds = matched_builds(args, platform, serials, app_id)
    if background:
        with (args.foreground_evidence / "run.json").open(encoding="utf-8") as stream:
            prior_run = json.load(stream)
        require(prior_run.get("platform", "android") == platform and prior_run.get("app_id") == app_id
                and prior_run.get("build_id") == build_id,
                "The background run must reuse the foreground run's platform and confirmed app build.")
        if platform == "ios":
            prior_fixture = Path(prior_run.get("fixture_dir", ""))
            require(prior_run.get("run_id") == prior_id and prior_run.get("database") == fixture["database"]
                    and prior_fixture.is_absolute() and prior_fixture.name.startswith(f"tennis-mobile-{prior_id}-"),
                    "The foreground fixture location is missing or does not match its run.")
            result = capture([sys.executable, str(FIXTURE), "--app-repo", str(args.app_repo),
                              "check-cleanup", prior_id, "--tmp-root", str(prior_fixture.parent)], env=env)
            (args.foreground_evidence / "cleanup.json").write_text(result + "\n", encoding="utf-8")

    # Claim the run before touching either device; a failed send never triggers an implicit resend.
    artifacts = ROOT / "artifacts" / "maestro" / f"{platform}-message-{run_id}"
    artifacts.parent.mkdir(parents=True, exist_ok=True)
    try:
        artifacts.mkdir(mode=0o700)
    except FileExistsError:
        raise RunError("This fixture run was already attempted. Start a fresh fixture.") from None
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
    manifest_path = artifacts / "manifest.json"
    manifest["status"] = "running"
    snapshot_fixture_log(fixture, artifacts, manifest)
    write_manifest(manifest_path, manifest)
    # Keep the historical filename for existing consumers while using one schema.
    write_manifest(artifacts / "run.json", manifest)
    try:
        print(f"Private artifacts: {artifacts}", flush=True)
        stages = [("B", "b-ready", "A")]
        if background:
            stages.append(("B", "b-background", "A"))
        stages.append(("A", "a-send", "B"))
        stages.append(("B", "b-restore" if background else "b-receive", "A"))
        for role, stage, peer in stages:
            needs_login = stage in {"b-ready", "a-send"}
            run_flow(artifacts, stage, serials[role], dict(
                env, MAESTRO_APP_ID=app_id, MAESTRO_FIXTURE_PEER=fixture["accounts"][peer]["nickname"],
                MAESTRO_FIXTURE_PHONE=fixture["accounts"][role]["phone"] if needs_login else "",
                MAESTRO_FIXTURE_CODE=fixture["code"] if needs_login else "",
                MAESTRO_FIXTURE_MESSAGE=f"mobile-e2e-{run_id}",
            ))
            add_evidence(manifest, "junit", f"{stage}/junit.xml")
            add_evidence(manifest, "screenshots", f"{stage}/screenshots")
            add_evidence(manifest, "page_trees", f"{stage}/debug/screen-hierarchy")
            snapshot_fixture_log(fixture, artifacts, manifest)
            write_manifest(manifest_path, manifest)
            write_manifest(artifacts / "run.json", manifest)

        print("Running read-only database verification", flush=True)
        with (artifacts / "verify.log").open("w+", encoding="utf-8") as verify_log:
            result = subprocess.run([sys.executable, str(FIXTURE), "--app-repo", str(args.app_repo),
                                     "verify", str(args.fixture)], cwd=ROOT, env=env, stdout=verify_log,
                                    stderr=subprocess.STDOUT, timeout=30)
            require(result.returncode == 0, "Read-only verification failed. See verify.log.")
            verify_log.seek(0)
            receipt = json.load(verify_log)
        prefix = f"app-{fixture['accounts']['A']['user_id']}-{fixture['conversation_id']}-"
        require(receipt["client_message_id"].startswith(prefix),
                "The client message ID does not match the current App convention. Inspect UI evidence separately.")
        gate = "background" if background else "foreground"
        # Cleanup runs after the fixture process exits. The final status stays
        # verified until finalize_run.py consumes the independent cleanup receipt.
        manifest["status"] = "verified"
        manifest["evidence"]["verify"] = "verify.log"
        snapshot_fixture_log(fixture, artifacts, manifest)
        write_manifest(manifest_path, manifest)
        write_manifest(artifacts / "run.json", manifest)
        (artifacts / "result.json").write_text(json.dumps({
            "run_id": run_id, "gate": gate, "verified": True,
            "message_id": receipt["message_id"],
        }) + "\n", encoding="utf-8")
        print(f"{gate.title()} UI stages and read-only verification passed. Stop the fixture and confirm teardown.")
    except BaseException as error:
        manifest["status"] = "inconclusive" if isinstance(
            error, (KeyboardInterrupt, TimeoutError, subprocess.TimeoutExpired)
        ) else "failed"
        manifest["failure"] = {"type": type(error).__name__}
        if isinstance(error, RunError):
            manifest["failure"]["reason"] = str(error)
        snapshot_fixture_log(fixture, artifacts, manifest)
        write_manifest(manifest_path, manifest)
        write_manifest(artifacts / "run.json", manifest)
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
