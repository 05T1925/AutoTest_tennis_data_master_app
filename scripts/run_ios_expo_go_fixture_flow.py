"""Run one allow-listed Expo Go fixture flow with private fixture inputs."""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
from multiprocessing.connection import Connection
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import psycopg
from typing import Optional
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.activity_delete import FlowError, require_activity_dialog, require_activity_row, require_profile_training_tab
from scripts.agent_cli_step import AgentStepError, capture_hierarchy, capture_screenshot, require_single_booted_simulator
from scripts.device_lock import DeviceBusy, claim_devices, device_fds, validate as validate_device
from scripts.inspect_single_run import (
    ACTIVITY, FOREGROUND, UNREAD, UNREAD_STAGES, validate_chat_ui, validate_unread_ui,
)
from scripts.run_manifest import ManifestError, validate_junit_case
from scripts.run_single_experiment import RunRecorder
from scripts.send_foreground_fixture_message import (
    AlreadyPublished, SendError, fixture_lifecycle_directory, send_once, validate_fixture, write_receipt,
)
from scripts.verify_activity_state import FixtureError, local_database, require_same_activity, verify_fixture_state
from scripts.verify_foreground_fixture_message import VerifyError, verify as verify_message
from scripts.verify_message_read_state import STAGES as READ_POINTS, verify as verify_read
from probe_activity_api import ProbeFailure, read_activity_state, request, verify_profile_activity

FLOWS = {
    "activity-prepare": (ROOT / "maestro/ios-activity-prepare.yaml", "A", None),
    "activity-save-detail": (ROOT / "maestro/ios-activity-save-detail.yaml", None, None),
    "activity-open-profile": (ROOT / "maestro/ios-activity-open-profile.yaml", None, None),
    "activity-profile-login": (ROOT / "maestro/ios-activity-profile-login.yaml", "A", None),
    "activity-open-training": (ROOT / "maestro/ios-activity-open-training.yaml", None, None),
    "activity-delete": (ROOT / "maestro/ios-activity-delete.yaml", None, None),
    "message-b-ready": (ROOT / "maestro/ios-message-b-ready.yaml", "B", "A"),
    "message-b-receive": (ROOT / "maestro/message/b-receive.yaml", None, "A"),
    **{name: (ROOT / f"maestro/ios-{name}.yaml", "B" if name == "message-list-ready" else None, "A")
       for name in UNREAD_STAGES},
}

MAESTRO_TIMEOUTS = {
    "expo-go-readiness-bootstrap": 180,
    "expo-go-readiness-profile": 120,
    "activity-prepare": 420,
    "activity-save-detail": 420,
    "activity-open-profile": 180,
    "activity-profile-login": 180,
    "activity-open-training": 180,
    "activity-delete-prompt": 240,
    "activity-delete-confirm": 240,
}


def read_fixture(path: Path) -> dict:
    original = path.expanduser()
    if original.is_symlink():
        raise FlowError("fixture_symlink_rejected")
    with original.resolve().open(encoding="utf-8") as stream:
        if os.fstat(stream.fileno()).st_mode & 0o077:
            raise FlowError("fixture_permissions_must_be_0600")
        value = json.load(stream)
    if not isinstance(value, dict):
        raise FlowError("fixture_json_invalid")
    try:
        validate_fixture(value)
    except SendError as error:
        raise FlowError(str(error)) from None
    return value


def flow_environment(fixture: dict, stage: str, base: dict[str, str]) -> dict[str, str]:
    if stage not in FLOWS:
        raise FlowError("flow_not_allowlisted")
    _, login_role, peer_role = FLOWS[stage]
    env = dict(base)
    env.pop("TENNIS_MOBILE_TEST_DSN", None)
    env.update({
        "MAESTRO_APP_ID": "host.exp.Exponent",
        "MAESTRO_IOS_APP_ID": "host.exp.Exponent",
        "MAESTRO_RUN_ID": fixture["run_id"],
        "MAESTRO_API_PORT": str(urlsplit(fixture["api_origin"]).port),
        "MAESTRO_FIXTURE_PHONE": fixture["accounts"][login_role]["phone"] if login_role else "",
        "MAESTRO_FIXTURE_CODE": fixture["code"] if login_role else "",
        "MAESTRO_FIXTURE_PEER": fixture["accounts"][peer_role]["nickname"] if peer_role else "",
        "MAESTRO_FIXTURE_MESSAGE": f"ios-foreground-{fixture['run_id']}",
    })
    return env


def metro_identity(app_repo: Path, port: int, api_origin: str, env: dict[str, str]) -> dict:
    app_root = (app_repo / "app").resolve()
    endpoint = f"http://127.0.0.1:{port}/"
    request = Request(endpoint, headers={
        "expo-platform": "ios", "accept": "application/expo+json",
    })
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            manifest_bytes = response.read(1024 * 1024)
        manifest = json.loads(manifest_bytes)
    except Exception:
        raise FlowError("metro_manifest_unavailable_or_invalid") from None
    extra = manifest.get("extra", {})
    sdk = extra.get("expoClient", {}).get("sdkVersion") if isinstance(extra, dict) else None
    project_root = extra.get("expoGo", {}).get("developer", {}).get("projectRoot") if isinstance(extra, dict) else None
    asset_url = manifest.get("launchAsset", {}).get("url")
    parsed = urlsplit(asset_url) if isinstance(asset_url, str) else None
    if (project_root != str(app_root) or not isinstance(sdk, str) or not sdk.startswith("54.")
            or extra.get("expoClient", {}).get("extra", {}).get("network", {}).get("public", {}).get("apiBaseUrl") != api_origin
            or parsed is None or parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
            or parsed.port != port or parsed.query == ""):
        raise FlowError("metro_project_sdk_or_api_mismatch")
    if parsed.query and "platform=ios" not in parsed.query.split("&"):
        raise FlowError("metro_platform_mismatch")
    if parsed.query and "dev=false" not in parsed.query.split("&"):
        raise FlowError("metro_dev_bundle_required")
    digest = hashlib.sha256()
    total = 0
    try:
        with opener.open(Request(asset_url), timeout=30) as response:
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 100 * 1024 * 1024:
                    raise FlowError("metro_bundle_too_large")
                digest.update(chunk)
    except FlowError:
        raise
    except Exception:
        raise FlowError("metro_bundle_unavailable") from None
    return {"sdk_version": sdk, "project_root": project_root,
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "bundle_sha256": digest.hexdigest(), "bundle_bytes": total}


def junit_summary(path: Path, exit_code: int) -> dict:
    if not path.is_file():
        return {"status": "failed", "reason": "junit_missing", "exit_code": exit_code}
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return {"status": "failed", "reason": "junit_invalid", "exit_code": exit_code}
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    cases = list(root.iter("testcase"))
    try:
        counts = {
            name: sum(int(suite.attrib.get(name, "0")) for suite in suites)
            for name in ("tests", "failures", "errors", "skipped")
        }
    except (TypeError, ValueError):
        return {"status": "failed", "reason": "junit_malformed_counts", "exit_code": exit_code}
    if any(value < 0 for value in counts.values()):
        return {"status": "failed", "reason": "junit_malformed_counts", "exit_code": exit_code}
    tests = counts["tests"]
    failures = counts["failures"]
    errors = counts["errors"]
    skipped = counts["skipped"]
    passed = (exit_code == 0 and tests == 1 and len(cases) == 1 and failures == errors == skipped == 0
              and cases[0].get("status", "SUCCESS") == "SUCCESS"
              and not any(node.tag in {"failure", "error", "skipped"} for node in cases[0].iter()))
    return {"status": "passed" if passed else "failed", "tests": tests,
            "failures": failures, "errors": errors, "skipped": skipped, "exit_code": exit_code}


def artifact_reference(path: Path) -> str:
    """Keep receipts readable for in-repo and explicitly external artifacts."""
    resolved = path.expanduser().resolve()
    try:
        return str(resolved.relative_to(ROOT))
    except ValueError:
        return str(resolved)


def write_private(path: Path, value: dict) -> None:
    try:
        write_receipt(path, value)
    except AlreadyPublished:
        raise FlowError("receipt_already_exists") from None


def activity_intent_path(fixture, action):
    if action not in {"save", "delete"}:
        raise FlowError("invalid_activity_action")
    try:
        directory = fixture_lifecycle_directory(fixture)
    except SendError as error:
        raise FlowError(str(error)) from None
    return directory / f"activity-{action}-intent.json"


def check_save_proof(folder, metadata, created):
    prior = json.loads((folder / "receipt.json").read_text())
    proof = json.loads((folder / "create-receipt.json").read_text())
    junit = folder / "junit.xml"
    if (proof != created or prior.get("stage") != "activity-save-detail" or prior.get("status") != "passed"
            or any(prior.get(key) != metadata[key] for key in (
                "run_id", "schema", "device_id", "app_id", "api_origin", "product_commit"))
            or any(prior.get("metro", {}).get(key) != metadata["metro"][key] for key in (
                "project_root", "sdk_version", "bundle_sha256"))
            or prior.get("junit") != artifact_reference(junit)
            or junit_summary(junit, prior.get("junit_summary", {}).get("exit_code"))["status"] != "passed"):
        raise FlowError("activity_save_evidence_mismatch")
    require_junit_identity(junit, FLOWS["activity-save-detail"][0], metadata["device_id"])


def require_junit_identity(path, flow, device):
    root = ET.parse(path).getroot()
    suite = next(root.iter("testsuite"))
    case = next(root.iter("testcase"))
    if (not suite.get("device", "").endswith(" - " + device)
            or (ROOT / case.get("file", "")).resolve() != flow.resolve()):
        raise FlowError("junit_device_or_flow_mismatch")


def run_maestro(flow, output_dir, env, device, stage=None):
    if stage is None:
        stage = next((name for name, paths in FLOWS.items() if flow in paths), None)
    output_dir.mkdir(exist_ok=True, mode=0o700)
    junit = output_dir / "junit.xml"
    command = [env["MAESTRO_BIN"], "test", "--device", device,
               "--debug-output", str(output_dir / "debug"), "--flatten-debug-output",
               "--test-output-dir", str(output_dir / "screenshots"),
               "--format", "junit", "--output", str(junit), str(flow)]
    timeout_seconds = MAESTRO_TIMEOUTS.get(stage, 420)
    timed_out = False
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                                timeout=timeout_seconds, pass_fds=device_fds())
        output = result.stdout + result.stderr
        exit_code = result.returncode
    except subprocess.TimeoutExpired as error:
        output = (error.stdout or b"") + (error.stderr or b"")
        exit_code = 124
        timed_out = True
    result_path = output_dir / "maestro.log"
    result_path.write_bytes(output[-131072:])
    os.chmod(result_path, 0o600)
    if timed_out:
        write_private(output_dir / "timeout-diagnostic.json", {
            "stage": stage, "flow": str(flow.relative_to(ROOT)), "budget_seconds": timeout_seconds,
            "exit_code": exit_code, "maestro_log": artifact_reference(result_path),
        })
    summary = junit_summary(junit, exit_code)
    summary["budget_seconds"] = timeout_seconds
    summary["timed_out"] = timed_out
    if summary["status"] == "passed":
        require_junit_identity(junit, flow, device)
    return summary


def check_empty_before_save(fixture, run_dir, metadata=None):
    dsn, database = local_database()
    if fixture.get("database") != database:
        raise FlowError("fixture_database_mismatch")
    title = f"AutoTest private practice {fixture['run_id']}"
    rows, _ = read_activity_state(dsn, fixture["schema"], title=title)
    if rows:
        raise FlowError("activity_already_recorded")
    path = activity_intent_path(fixture, "save")
    if any(os.path.lexists(item) for item in (path.parent / "activity-arrivals.jsonl", run_dir.parent / "save-intent.json")):
        raise FlowError("activity_save_requires_read_only_recovery")
    intent = {
        "run_id": fixture["run_id"], "schema": fixture["schema"], "title": title,
        "stage_dir": artifact_reference(run_dir), "outcome": "unknown",
        "action": "create", "activity_id": None, "owner_user_id": fixture["accounts"]["A"]["user_id"],
        "replay_allowed": False,
    }
    if metadata:
        intent.update({key: metadata[key] for key in (
            "owner_user_id", "device_id", "device_alias", "app_id",
            "api_origin", "product_commit", "autotest_commit") if key in metadata})
        intent.update(contract_version=1, request_id=metadata.get("request_id"),
                      attempt_id=metadata.get("attempt_id"))
        intent["bundle_sha256"] = metadata["metro"]["bundle_sha256"]
    write_private(path, intent)


def check_open_prompt(folder, metadata, before):
    prior = json.loads((folder / "receipt.json").read_text())
    prompt = folder / "prompt"
    prompt_summary = json.loads((prompt / "summary.json").read_text())
    prompt_junit = junit_summary(prompt / "junit.xml", 0)
    if (prior.get("stage") != "activity-delete" or prior.get("status") != "failed"
            or prior.get("reason") != "wrong_activity_dialog" or (folder / "junit.xml").exists()
            or prior.get("activity_id") != before["activity_id"]
            or any(prior.get(key) != metadata[key] for key in (
                "run_id", "schema", "device_id", "app_id", "api_origin", "product_commit"))
            or prior.get("metro", {}).get("bundle_sha256") != metadata["metro"]["bundle_sha256"]
            or json.loads((folder / "database-before.json").read_text()) != before
            or any(prompt_summary.get(key) != value for key, value in prompt_junit.items())
            or prompt_junit["status"] != "passed"):
        raise FlowError("invalid_open_prompt_evidence")
    require_junit_identity(prompt / "junit.xml", FLOWS["activity-delete"][0], metadata["device_id"])
    require_activity_row(json.loads((folder / "row.json").read_text()), before["run_id"])
    require_activity_dialog(json.loads((folder / "dialog.json").read_text()), before["run_id"])


def wait_after_confirmation(run_dir, metadata, activity_id, env, token):
    junit = (run_dir / "junit.xml").read_bytes()
    validate_junit_case(junit, "activity-confirm-delete", "maestro/ios-activity-confirm-delete.yaml",
                        device=metadata["device_id"])
    # The supervisor uses the existing session only for GETs after the worker exits.
    with Connection(int(env["ACTIVITY_RECOVERY_TOKEN_FD"]), readable=False) as channel:
        payload = token.encode("utf-8")
        if not 0 < len(payload) <= 4096:
            raise FlowError("invalid_recovery_session")
        channel.send_bytes(payload)
    barrier_path = Path(env["ACTIVITY_RECOVERY_BARRIER"]).expanduser().absolute()
    write_private(barrier_path, {
        "stage": "after_confirm_before_verify", "run_id": metadata["run_id"], "activity_id": activity_id,
        "request_id": metadata["request_id"], "attempt_id": metadata["attempt_id"], "worker_pid": os.getpid(),
        "device_id": metadata["device_id"], "junit_sha256": hashlib.sha256(junit).hexdigest(), "replay_allowed": False,
    })
    deadline = time.monotonic() + int(env["ACTIVITY_RECOVERY_BARRIER_TIMEOUT"])
    while time.monotonic() < deadline:
        time.sleep(0.2)
    raise FlowError("activity_recovery_barrier_timeout")


def delete_activity(fixture, save_dir, activity_id, metadata, env, run_dir, open_prompt=None):
    if not save_dir or not activity_id:
        raise FlowError("save_dir_and_activity_id_required")
    intent = activity_intent_path(fixture, "delete")
    if intent.exists() or intent.is_symlink():
        raise FlowError("activity_delete_already_attempted")
    device = metadata["device_id"]
    dsn, database = local_database()
    title = f"AutoTest private practice {fixture['run_id']}"

    def database_receipt(expected):
        receipt = verify_fixture_state(dsn, database, fixture, title, expected)
        require_same_activity(receipt, activity_id)
        return receipt

    before = database_receipt("activity_exists_private")
    check_save_proof(save_dir, metadata, before)
    if open_prompt:
        check_open_prompt(open_prompt, metadata, before)
        metadata["open_prompt"] = artifact_reference(open_prompt)
    write_private(run_dir / "database-before.json", before)
    port = urlsplit(fixture["api_origin"]).port
    owner = fixture["accounts"]["A"]
    login = request(port, "POST", "/api/v1/auth/phone-login", 200,
                    payload={"phone": owner["phone"], "code": fixture["code"]})
    if login.get("user", {}).get("user_id") != before["owner_user_id"]:
        raise FlowError("activity_owner_mismatch")
    token = login["access_token"]
    write_private(run_dir / "api-before.json", verify_profile_activity(port, token, before))
    require_single_booted_simulator(device, env)
    if not open_prompt:
        capture_screenshot(device, run_dir / "row.png", env)
        _, tree = capture_hierarchy(device, run_dir / "row.json", env)
        require_activity_row(tree, fixture["run_id"])
        prompt = run_maestro(FLOWS["activity-delete"][0], run_dir / "prompt", env, device,
                             "activity-delete-prompt")
        write_private(run_dir / "prompt/summary.json", prompt)
        if prompt["status"] != "passed":
            raise FlowError("delete_prompt_failed")
    capture_screenshot(device, run_dir / "dialog.png", env)
    _, dialog = capture_hierarchy(device, run_dir / "dialog.json", env)
    require_activity_dialog(dialog, fixture["run_id"])
    require_single_booted_simulator(device, env)
    current = database_receipt("activity_exists_private")
    write_private(run_dir / "api-at-dialog.json", verify_profile_activity(port, token, current))
    write_private(intent, {**current, "action": "delete", "contract_version": 1,
                           "request_id": metadata.get("request_id"),
                           "attempt_id": metadata.get("attempt_id"),
                           "owner_user_id": current["owner_user_id"], "device_id": device,
                           "device_alias": metadata.get("device_alias"), "app_id": metadata.get("app_id"),
                           "api_origin": metadata.get("api_origin"), "product_commit": metadata.get("product_commit"),
                           "autotest_commit": metadata.get("autotest_commit"),
                           "stage_dir": artifact_reference(run_dir),
                           "bundle_sha256": metadata["metro"]["bundle_sha256"],
                           "replay_allowed": False, "outcome": "unknown"})
    try:
        summary = run_maestro(ROOT / "maestro/ios-activity-confirm-delete.yaml", run_dir, env, device,
                              "activity-delete-confirm")
        metadata["junit_summary"] = summary
        if env.get("ACTIVITY_RECOVERY_BARRIER") and summary["status"] == "passed":
            wait_after_confirmation(run_dir, metadata, activity_id, env, token)
    finally:
        # Even a timeout can follow a committed deletion. Only read from here.
        try:
            after = database_receipt("activity_soft_deleted")
        except ProbeFailure as error:
            if str(error) != "activity_state_mismatch":
                raise
            after = database_receipt("activity_exists_private")
        write_private(run_dir / "database-after.json", after)
        write_private(run_dir / "api-after.json", verify_profile_activity(port, token, after))
    if after["status"] != "activity_soft_deleted":
        raise FlowError("activity_not_soft_deleted")
    capture_screenshot(device, run_dir / "after.png", env)
    capture_hierarchy(device, run_dir / "after.json", env)
    return summary


def simulator_identity(device, env):
    require_single_booted_simulator(device, env)
    def simctl(*args):
        return subprocess.check_output(["xcrun", "simctl", *args], env=env, timeout=30,
                                       pass_fds=device_fds(), text=True).strip()

    inventory = json.loads(simctl("list", "devices", "booted", "--json"))["devices"]
    matches = [(runtime, row) for runtime, rows in inventory.items() for row in rows
               if row["udid"].upper() == device and row["isAvailable"] and row["state"] == "Booted"]
    if len(matches) != 1 or ".iOS-" not in matches[0][0]:
        raise FlowError("simulator_identity_mismatch")
    runtime, row = matches[0]
    app_id = "host.exp.Exponent"
    bundle = Path(simctl("get_app_container", device, app_id, "app"))
    info = plistlib.loads((bundle / "Info.plist").read_bytes())
    version = info["CFBundleShortVersionString"]
    if info["CFBundleIdentifier"] != app_id or not version.startswith("54."):
        raise FlowError("expo_go_sdk_mismatch")
    return {"name": row["name"], "runtime": runtime, "version": version, "build": info["CFBundleVersion"],
            "maestro": "2.14.0", "container": bundle.parent.name}


def send_message(recorder, fixture, fixture_path, directory, env, device):
    require_single_booted_simulator(device, env)
    if read_fixture(fixture_path) != fixture:
        raise FlowError("fixture_changed")
    _, tree = capture_hierarchy(device, directory / "before-send.json", env)
    validate_unread_ui("message-list-ready", tree, fixture["run_id"])
    require_single_booted_simulator(device, env)
    intent = directory / "intent.json"
    result = send_once(fixture, intent_path=intent)
    write_private(directory / "send.json", result)
    recorder.collect()
    if result["overall"] != "passed" or result["send_attempts"] != 1:
        raise FlowError("message_outcome_requires_read_only_recovery")
    message_id = result["message_id"]
    proof = verify_message(fixture_path, expected_message_id=message_id)
    write_private(directory / "database.json", proof)
    recorder.collect()
    return message_id


def run_unread(stage, recorder, directory, fixture, fixture_path, env, device):
    message_id = None
    for name, point in zip(UNREAD_STAGES, READ_POINTS, strict=True):
        code, path = stage(name)
        if code:
            return code, path
        try:
            snapshot = verify_read(fixture_path, point, expected_message_id=message_id)
        except (VerifyError, FixtureError, psycopg.Error, SendError, OSError, ValueError) as error:
            write_private(directory / f"read-{point}.json", {
                "status": "failed", "run_id": fixture["run_id"], "stage": point,
                "error": str(error) if isinstance(error, VerifyError) else type(error).__name__,
            })
            recorder.collect()
            raise
        write_private(directory / f"read-{point}.json", snapshot)
        recorder.collect()
        if point == "baseline":
            message_id = send_message(recorder, fixture, fixture_path, directory, env, device)
            # The list polls every eight seconds and its accessible label can hide the preview.
            time.sleep(17)
    return 0, directory


def activity_proof(fixture, stage, folder, activity_id):
    dsn, database = local_database()
    title = f"AutoTest private practice {fixture['run_id']}"
    if stage == "activity-save-detail":
        proof = verify_fixture_state(dsn, database, fixture, title, "activity_exists_private")
        write_private(folder / "create-receipt.json", proof)
        intent_path = activity_intent_path(fixture, "save")
        write_private(folder.parent / "save-binding.json", {
            "run_id": fixture["run_id"], "schema": fixture["schema"],
            "owner_user_id": proof["owner_user_id"], "activity_id": proof["activity_id"],
            "request_id": json.loads(intent_path.read_text()).get("request_id"),
            "intent_sha256": hashlib.sha256(intent_path.read_bytes()).hexdigest(),
            "database_read_only": True, "status": proof["status"],
        })
        return proof["activity_id"]
    proof = verify_fixture_state(dsn, database, fixture, title, "activity_soft_deleted")
    require_same_activity(proof, activity_id)
    rows, videos = read_activity_state(dsn, fixture["schema"], activity_id=activity_id)
    if (len(rows) != 1 or videos or tuple(rows[0][:5]) != (
            activity_id, proof["owner_user_id"], "casual_hit", "private", title) or not rows[0][5]):
        raise FlowError("activity_by_id_mismatch")
    write_private(folder.parent / "verified-by-id.json", {**proof, "count": 1, "deleted_at": str(rows[0][5])})
    return activity_id


def execute_stage(recorder, stage, fixture, env, identity, save_dir, activity_id, open_prompt,
                  guest_receipt=None, guest_handoff=None):
    device = identity["device_id"]
    flow = FLOWS[stage][0]
    flow_env = flow_environment(fixture, stage, env)
    require_single_booted_simulator(device, flow_env)
    directory = Path(tempfile.mkdtemp(prefix=f"{fixture['run_id']}-{stage}.", dir=recorder.run_dir))
    receipt = {**identity, "stage": stage, "status": "failed", "junit": artifact_reference(directory / "junit.xml"),
               "maestro_log": artifact_reference(directory / "maestro.log")}
    receipt.update(recorder.begin_attempt(stage, flow, stage_dir=directory, identity=receipt))
    started = time.monotonic()
    try:
        if stage == "activity-prepare":
            if guest_receipt is None or guest_handoff is None:
                raise FlowError("guest_handoff_required")
            from scripts.expo_go_readiness import register_guest_handoff, update_guest_handoff_state
            registration = register_guest_handoff(
                Path(guest_receipt), guest_handoff, run_id=receipt["run_id"], stage=stage,
                request_id=receipt["request_id"], attempt_id=receipt["attempt_id"],
            )
            receipt["guest_handoff"] = registration
            write_private(recorder.run_dir / "guest-handoff.json", {
                "receipt_path": str(Path(guest_receipt).expanduser().resolve()),
                "receipt_sha256": hashlib.sha256(Path(guest_receipt).read_bytes()).hexdigest(),
                "recheck": guest_handoff, "registration": registration,
            })
            update_guest_handoff_state(Path(guest_receipt), registration["receipt_id"], state="dispatched")
        if stage == "activity-open-training":
            _, tree = capture_hierarchy(device, directory / "profile.json", flow_env)
            require_profile_training_tab(tree, fixture["run_id"])
        if stage == "activity-save-detail":
            check_empty_before_save(fixture, directory, receipt)
        if stage == "activity-delete":
            receipt["activity_id"] = activity_id
            summary = delete_activity(fixture, save_dir, activity_id, receipt, flow_env, directory, open_prompt)
        else:
            # Keep the four-argument call compatible with existing callers that
            # replace the Maestro runner. The runner derives the stage from the
            # allowlisted flow when no explicit stage is supplied.
            summary = run_maestro(flow, directory, flow_env, device)
            receipt["junit_summary"] = summary
            if stage == "activity-prepare" and summary["status"] == "passed":
                from scripts.expo_go_readiness import update_guest_handoff_state
                confirmed = update_guest_handoff_state(
                    Path(guest_receipt), guest_handoff["receipt_id"], state="confirmed",
                    extra={"junit": artifact_reference(directory / "junit.xml")})
                write_private(recorder.run_dir / "guest-handoff-state.json", confirmed)
        if stage == "activity-save-detail" or (stage == "activity-delete" and summary["status"] == "passed"):
            receipt["activity_id"] = activity_proof(fixture, stage, directory, activity_id)
        require_single_booted_simulator(device, flow_env)
        if stage == "activity-open-training" and summary["status"] == "passed":
            _, tree = capture_hierarchy(device, directory / "training.json", flow_env)
            require_activity_row(tree, fixture["run_id"])
        if stage.startswith("message-"):
            _, tree = capture_hierarchy(device, directory / "hierarchy.json", flow_env)
            if summary["status"] == "passed":
                if stage in UNREAD_STAGES:
                    receipt["observation"] = validate_unread_ui(stage, tree, fixture["run_id"])
                else:
                    validate_chat_ui(tree, fixture["run_id"], empty=stage == "message-b-ready")
        receipt["status"] = summary["status"]
    except (FlowError, AgentStepError, FixtureError, ManifestError, SendError, VerifyError) as error:
        receipt["reason"] = str(error)
        raise
    finally:
        receipt["duration_ms"] = round((time.monotonic() - started) * 1000)
        write_private(directory / "receipt.json", receipt)
        recorder.finish_attempt(receipt["attempt_id"])
    return (0 if receipt["status"] == "passed" else 1), directory


def run(app_repo: Path, fixture_path: Path, device: str, stage: str, artifacts_root: Path,
        *, fixture: Optional[dict] = None, save_dir=None, activity_id=None, open_prompt=None,
        guest_receipt=None) -> tuple[int, Path]:
    if stage not in FLOWS and stage != "message-unread":
        raise FlowError("flow_not_allowlisted")
    if stage == "activity-prepare" and guest_receipt is None:
        raise FlowError("guest_handoff_required")
    if guest_receipt is not None and stage != "activity-prepare":
        raise FlowError("guest_handoff_only_for_activity_prepare")
    device = validate_device("ios", device)
    if fixture is None:
        fixture = read_fixture(fixture_path)
    else:
        try:
            validate_fixture(fixture)
        except SendError as error:
            raise FlowError(str(error)) from None
    env = dict(os.environ)
    network_path = env.get("TENNIS_APP_NETWORK_CONFIG", "")
    if not Path(network_path).is_absolute() or not Path(network_path).is_file():
        raise FlowError("network_config_missing")
    from adapters.tennis_backend.local_network import matching_network
    try:
        _, origin = matching_network(app_repo, network_path, "ios")
    except Exception:
        raise FlowError("network_config_mismatch") from None
    if origin != fixture.get("api_origin"):
        raise FlowError("fixture_api_origin_mismatch")
    raw_metro_port = env.get("IOS_METRO_PORT", "8003")
    if not isinstance(raw_metro_port, str) or not raw_metro_port.isdecimal() or not 1 <= int(raw_metro_port) <= 65535:
        raise FlowError("metro_port_invalid")
    metro_port = int(raw_metro_port)
    app_repo = app_repo.expanduser().resolve()
    target = subprocess.run(["node", str(ROOT / "scripts/ios-target.cjs"), str(app_repo), "expo-go", str(metro_port)],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=20)
    if target.returncode:
        detail = (target.stderr.strip().splitlines() or ["no details"])[-1][:240]
        raise FlowError(f"metro_preflight_failed_exit_{target.returncode}:{detail}")
    if target.stdout.strip() != "host.exp.Exponent":
        raise FlowError("metro_app_id_mismatch")
    lifecycle = fixture_lifecycle_directory(fixture)
    artifacts_root = artifacts_root.expanduser().absolute()
    if artifacts_root.resolve() != artifacts_root:
        raise FlowError("unsafe_artifact_root")
    artifacts_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if stage == "message-unread" and (lifecycle / "single-run.json").exists():
        raise FlowError("existing_experiment_requires_inspection")
    maestro = env.get("MAESTRO_BIN")
    if not maestro or not Path(maestro).is_file():
        raise FlowError("maestro_bin_missing")
    version = subprocess.run([maestro, "--version"], env=env, capture_output=True, text=True, timeout=20)
    if version.returncode or version.stdout.strip() != "2.14.0":
        raise FlowError("maestro_2_14_0_required")
    env.pop("TENNIS_MOBILE_TEST_DSN", None)
    task = ACTIVITY if stage.startswith("activity-") else FOREGROUND
    if stage == "message-unread":
        task = UNREAD
    try:
        with claim_devices("ios", [device], request_id=f"{fixture['run_id']}:{stage}"):
            installed = simulator_identity(device, env)
            metro = metro_identity(app_repo, metro_port, origin, env)
            handoff = None
            if guest_receipt is not None:
                from scripts.expo_go_readiness import verify_guest_handoff
                handoff_dir = artifacts_root / "guest-handoff-recheck"
                handoff = verify_guest_handoff(Path(guest_receipt), app_repo, device, env, handoff_dir)
            elif stage == "activity-prepare":
                raise FlowError("guest_handoff_required")
            identity = {
                "run_id": fixture["run_id"], "schema": fixture["schema"], "simulator": installed,
                "device_alias": env.get("IOS_DEVICE_ALIAS", installed["name"]), "device_id": device,
                "app_id": "host.exp.Exponent", "metro": metro, "api_origin": origin,
                "product_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=app_repo, text=True, timeout=5).strip(),
                "autotest_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=5).strip(),
            }
            manifest = artifacts_root / "manifest.json"
            if manifest.exists():
                recorder = RunRecorder(manifest)
                if recorder.lifecycle != lifecycle or recorder.manifest["task"] != task:
                    raise FlowError("experiment_identity_mismatch")
                recorder.collect()
            else:
                recorder = RunRecorder.start(artifacts_root, task=task, fixture=fixture, device=device,
                    alias=identity["device_alias"], metro=metro, product_commit=identity["product_commit"],
                    autotest_commit=identity["autotest_commit"], reused_save=save_dir, simulator=installed)

            def run_stage(name):
                return execute_stage(recorder, name, fixture, env, identity, save_dir, activity_id, open_prompt,
                                     guest_receipt=guest_receipt, guest_handoff=handoff)

            if task == UNREAD:
                return run_unread(run_stage, recorder, artifacts_root, fixture, fixture_path, env, device)
            return run_stage(stage)
    except DeviceBusy:
        raise FlowError("device_busy") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--device", required=True)
    parser.add_argument("--stage", required=True, choices=tuple(s for s in FLOWS if s not in UNREAD_STAGES) + ("message-unread",))
    parser.add_argument("--save-dir", type=Path, help="Original UI save folder containing create-receipt.json")
    parser.add_argument("--activity-id", help="ID from the original read-only creation receipt")
    parser.add_argument("--open-prompt", type=Path, help="Prior stage directory for an unconfirmed, still-open alert")
    parser.add_argument("--artifacts", type=Path, help="One private directory per run, shared by all its stages")
    parser.add_argument("--guest-receipt", type=Path,
                        help="Immutable Expo Go guest-readiness receipt required by activity-prepare")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        fixture = read_fixture(args.fixture)
        directory = args.artifacts or ROOT / "artifacts/ios-run" / ("single-" + fixture["run_id"])
        code, path = run(args.app_repo, args.fixture, args.device, args.stage, directory,
                         fixture=fixture, save_dir=args.save_dir, activity_id=args.activity_id,
                         open_prompt=args.open_prompt, guest_receipt=args.guest_receipt)
    except (psycopg.Error, http.client.HTTPException, KeyError, TypeError) as error:
        print(f"Expo Go fixture flow stopped ({type(error).__name__}).", file=sys.stderr)
        return 1
    except (FlowError, AgentStepError, FixtureError, SendError, VerifyError, OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"Expo Go fixture flow stopped ({type(error).__name__}: {error}).", file=sys.stderr)
        return 1
    print(json.dumps({"stage": args.stage, "run_id": fixture["run_id"],
                      "artifact": str(path), "status": "passed" if code == 0 else "failed"}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
