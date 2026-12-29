"""Activity-specific recovery contract and read-only evidence checks."""
from __future__ import annotations

import json
import re
from pathlib import Path
from uuid import UUID

from scripts.activity_delete import FlowError, require_activity_dialog, require_activity_row
from scripts.artifact_index import canonical, digest, locked, local_root, now, parse_json, read_local, write_exclusive
from scripts.inspect_single_run import ACTIVITY, inspect_run
from scripts.run_manifest import validate_junit_case


class ActivityRecoveryError(ValueError):
    """The Activity archive is incomplete, contradictory, or unsafe to resume."""


ARRIVALS = "activity-arrivals.jsonl"
RECOVERY_DIRECTORY = ".activity-recovery"


def require(condition, reason):
    if not condition:
        raise ActivityRecoveryError(reason)


def _uuid(value, label, *, required=True):
    if value is None and not required:
        return None
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ActivityRecoveryError(label + " must be a UUID") from None


def _activity_id(value, label, *, required=True):
    if value is None and not required:
        return None
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{8,128}", value), label + " is invalid")
    return value


def _json(root, relative):
    return parse_json(read_local(root, relative))


def identity_for_activity(manifest):
    require(manifest.get("manifest_version") == 1, "unsupported manifest version")
    require(manifest.get("task") == ACTIVITY, "manifest is not an Activity run")
    fixture = manifest.get("fixture")
    contract = manifest.get("activity_recovery")
    require(isinstance(fixture, dict) and isinstance(contract, dict),
            "Activity recovery contract is missing")
    run_id = manifest.get("run_id")
    require(isinstance(run_id, str) and re.fullmatch(r"[0-9a-f]{12}", run_id), "invalid run_id")
    require(fixture.get("run_id") == run_id and fixture.get("schema") == "test_mobile_" + run_id,
            "fixture identity mismatch")
    accounts = fixture.get("accounts")
    owner_value = contract.get("owner_user_id")
    # Early task-B archives accidentally stored the complete account object.
    # Normalize that legacy shape for read-only review without mutating it.
    owner = owner_value.get("user_id") if isinstance(owner_value, dict) else owner_value
    require(isinstance(accounts, dict) and isinstance(accounts.get("A"), str), "owner identity missing")
    require(owner == accounts["A"], "owner identity mismatch")
    title = contract.get("title")
    require(title == f"AutoTest private practice {run_id}", "Activity title binding mismatch")
    devices = manifest.get("devices")
    device = devices.get("A") if isinstance(devices, dict) else None
    require(isinstance(device, dict) and isinstance(device.get("device"), str), "device identity missing")
    require(contract.get("version") == 1 and contract.get("replay_allowed") is False,
            "unsupported Activity recovery contract")
    expected = contract.get("expected_business_writes")
    require(type(expected) is int and expected in (1, 2), "invalid expected Activity write count")
    require(contract.get("arrivals") == ARRIVALS, "Activity arrival path mismatch")
    actions = contract.get("actions")
    require(isinstance(actions, dict), "Activity action contract missing")
    for action, operation in (("save", "create"), ("delete", "delete")):
        entry = actions.get(action)
        require(isinstance(entry, dict) and entry.get("intent") == action + "-intent.json"
                and entry.get("operation") == operation, "Activity action contract mismatch: " + action)
    return {
        "run_id": run_id,
        "request_id": manifest.get("request_id"),
        "schema": fixture["schema"],
        "database": fixture.get("database"),
        "owner_user_id": owner,
        "title": title,
        "device_id": device["device"],
        "device_alias": device.get("alias"),
        "app_id": manifest.get("app_id"),
        "api_origin": manifest.get("api_origin"),
        "build_id": manifest.get("build_id"),
        "product_commit": manifest.get("product_commit"),
        "autotest_commit": manifest.get("autotest_commit"),
        "expected_business_writes": expected,
    }


def load_activity_manifest(root):
    for name in ("manifest.json", "run.json"):
        try:
            raw = read_local(root, name)
            return name, parse_json(raw), digest(raw)
        except FileNotFoundError:
            continue
    raise ActivityRecoveryError("Activity manifest is missing")


def validate_intent(value, identity, action, activity_id=None, *, stages=None):
    require(value.get("run_id") == identity["run_id"] and value.get("schema") == identity["schema"],
            action + " intent identity mismatch")
    require(value.get("action") == ("create" if action == "save" else "delete"),
            action + " intent operation mismatch")
    require(value.get("outcome") == "unknown" and value.get("replay_allowed") is False,
            action + " intent must remain unknown and non-replayable")
    require(value.get("owner_user_id") == identity["owner_user_id"], action + " intent owner mismatch")
    require(isinstance(value.get("request_id"), str) and value["request_id"],
            action + " intent request ID missing")
    if "contract_version" in value or stages is not None:
        require(value.get("contract_version") == 1, action + " intent version mismatch")
        require(value.get("request_id") == identity["request_id"],
                action + " intent request ID mismatch")
        require(isinstance(value.get("attempt_id"), str) and value["attempt_id"],
                action + " intent attempt ID missing")
        stage = "activity-save-detail" if action == "save" else "activity-delete"
        attempts = [entry for entry in stages or [] if entry["stage"] == stage
                    and entry["attempt_id"] == value["attempt_id"]]
        require(len(attempts) == 1 and attempts[0]["request_id"] == identity["request_id"],
                action + " intent does not match a recorded attempt")
        require(all(value.get(k) == identity[k] for k in ("api_origin", "autotest_commit", "product_commit")),
                action + " intent source mismatch")
    require(value.get("device_id") == identity["device_id"] and value.get("app_id") == identity["app_id"],
            action + " intent device or app mismatch")
    require(value.get("bundle_sha256") == identity["build_id"], action + " intent bundle mismatch")
    if action == "save":
        require(value.get("title") == identity["title"] and value.get("activity_id") in (None, activity_id),
                "save intent Activity binding mismatch")
    else:
        require(_activity_id(value.get("activity_id"), "delete intent activity_id") == activity_id,
                "delete intent Activity binding mismatch")
    return value


def validate_save_binding(root, identity, activity_id):
    binding = _json(root, "save-binding.json")
    save_intent = read_local(root, "save-intent.json")
    require(binding.get("run_id") == identity["run_id"] and binding.get("schema") == identity["schema"]
            and binding.get("owner_user_id") == identity["owner_user_id"]
            and binding.get("activity_id") == activity_id and activity_id is not None
            and binding.get("request_id") == parse_json(save_intent).get("request_id")
            and binding.get("status") == "activity_exists_private"
            and binding.get("database_read_only") is True, "save binding mismatch")
    require(binding.get("intent_sha256") == digest(save_intent), "save binding intent digest mismatch")


def read_arrivals(root, identity, *, raw=None):
    if raw is None:
        try:
            raw = read_local(root, ARRIVALS)
        except FileNotFoundError:
            return {"present": False, "raw_sha256": digest(b""), "events": [], "arrivals": [],
                    "responses": [], "create_count": 0, "delete_count": 0, "response_count": 0,
                    "unpaired": []}
    events = []
    arrivals = []
    responses = []
    by_id = {}
    response_by_id = {}
    for line in raw.splitlines():
        event = parse_json(line)
        require(isinstance(event, dict) and event.get("run_id") == identity["run_id"], "foreign Activity arrival")
        stage = event.get("stage")
        require(stage in {"activity_arrival", "activity_response"}, "invalid Activity arrival stage")
        event_id = event.get("arrival_id")
        require(isinstance(event_id, str) and event_id, "Activity arrival ID missing")
        if stage == "activity_arrival":
            require(event_id not in by_id, "duplicate Activity arrival ID")
            by_id[event_id] = event
            operation = event.get("operation")
            require(operation in {"create", "delete"}, "invalid Activity arrival operation")
            expected_path = "/api/v1/tennis-activities" if operation == "create" else None
            require(event.get("method") == ("POST" if operation == "create" else "DELETE"),
                    "Activity arrival method mismatch")
            if operation == "create":
                require(event.get("endpoint") == expected_path and event.get("activity_id") is None,
                        "Activity create path mismatch")
            else:
                target = _activity_id(event.get("activity_id"), "Activity delete arrival activity_id")
                require(event.get("endpoint") == f"/api/v1/tennis-activities/{target}", "Activity delete path mismatch")
            arrivals.append(event)
        else:
            require(event_id in by_id, "Activity response has no arrival")
            require(event_id not in response_by_id, "duplicate Activity response")
            request = by_id[event_id]
            require(all(event.get(k) == request[k] for k in ("operation", "method", "endpoint")),
                    "Activity response does not match its request")
            require(type(event.get("http_status")) is int and 100 <= event["http_status"] <= 599,
                    "Activity response status missing")
            if event.get("activity_id") is not None:
                _activity_id(event.get("activity_id"), "Activity response activity_id")
            responses.append(event)
            response_by_id[event_id] = event
        events.append(event)
    unpaired = [event["arrival_id"] for event in arrivals if event["arrival_id"] not in response_by_id]
    create = [event for event in arrivals if event["operation"] == "create"]
    delete = [event for event in arrivals if event["operation"] == "delete"]
    return {"present": True, "raw_sha256": digest(raw), "events": events, "arrivals": arrivals,
            "responses": responses, "create_count": len(create), "delete_count": len(delete),
            "response_count": len(responses), "unpaired": unpaired,
            "create_responses": [response_by_id[event["arrival_id"]] for event in create
                                 if event["arrival_id"] in response_by_id],
            "delete_responses": [response_by_id[event["arrival_id"]] for event in delete
                                 if event["arrival_id"] in response_by_id]}


def _activity_id_from_manifest(manifest):
    creation = manifest.get("creation")
    return _activity_id(creation.get("activity_id"), "creation activity_id", required=False) if isinstance(creation, dict) else None


def _check_arrivals(summary, activity_id, *, complete):
    if not summary["present"]:
        return False if not complete else require(False, "Activity arrival receipt missing")
    require(summary["create_count"] <= 1 and summary["delete_count"] <= 1,
            "duplicate Activity business arrival")
    if summary["create_count"] == 1:
        responses = summary["create_responses"]
        if responses:
            response = responses[0]
            require(response.get("http_status") == 201, "Activity create HTTP status mismatch")
            if activity_id is not None:
                require(response.get("activity_id") == activity_id, "Activity create ID mismatch")
    if summary["delete_count"] == 1:
        require(summary["arrivals"][-1].get("activity_id") == activity_id and activity_id is not None,
                "Activity delete target or order mismatch")
        responses = summary["delete_responses"]
        if responses:
            response = responses[0]
            require(response.get("http_status") == 200, "Activity delete HTTP status mismatch")
            require(response.get("activity_id") == activity_id, "Activity delete ID mismatch")
    if complete:
        require(activity_id is not None, "missing Activity ID")
        require(summary["create_count"] == 1 and summary["delete_count"] == 1,
                "Activity create/delete arrival count mismatch")
        require(len(summary["create_responses"]) == len(summary["delete_responses"]) == 1,
                "Activity response receipt missing")
        require([event["stage"] for event in summary["events"]] == ["activity_arrival", "activity_response"] * 2,
                "Activity response order mismatch")
    return True


def _lookup_check(lookup, identity, activity_id):
    require(isinstance(lookup, dict), "Activity lookup must be read-only")
    legacy_database_receipt = lookup.get("database_read_only") is True
    require(lookup.get("read_only") is True or legacy_database_receipt,
            "Activity lookup must be read-only")
    require(lookup.get("run_id") == identity["run_id"] and lookup.get("schema") == identity["schema"],
            "Activity lookup identity mismatch")
    require(lookup.get("owner_user_id") == identity["owner_user_id"]
            and lookup.get("activity_id") == activity_id, "Activity lookup object mismatch")
    if not legacy_database_receipt:
        require(lookup.get("database_transaction") == "read_only",
                "Activity lookup database is not read-only")
    state = lookup.get("status") or lookup.get("db_status")
    if state == "activity_soft_deleted":
        if legacy_database_receipt:
            require(lookup.get("count") == 1 and lookup.get("video_count") == 0
                    and isinstance(lookup.get("deleted_at"), str) and lookup["deleted_at"],
                    "soft-deleted Activity database lookup mismatch")
        else:
            require(lookup.get("detail_status") == 404 and lookup.get("training_matches") == 0
                    and isinstance(lookup.get("deleted_at"), str) and lookup["deleted_at"],
                    "soft-deleted Activity lookup mismatch")
    elif state == "activity_exists_private":
        require(lookup.get("detail_status") == 200 and lookup.get("training_matches") == 1,
                "active Activity lookup mismatch")
    else:
        raise ActivityRecoveryError("Activity lookup state is unavailable")
    return state


def validate_confirmation(root, identity, barrier, worker_pid):
    """Check the same confirmation before SIGKILL and during offline review."""
    manifest = _json(root, "manifest.json")
    require(manifest.get("stages") and identity_for_activity(manifest) == identity, "confirmation run changed")
    attempt = manifest["stages"][-1]
    require(manifest.get("status") == "running" and type(worker_pid) is int and worker_pid > 1
            and attempt["stage"] == "activity-delete" and attempt["status"] == "started"
            and barrier.get("stage") == "after_confirm_before_verify" and barrier.get("replay_allowed") is False
            and barrier.get("worker_pid") == worker_pid and barrier.get("run_id") == identity["run_id"]
            and barrier.get("activity_id") == manifest["creation"]["activity_id"]
            and barrier.get("request_id") == identity["request_id"] == attempt["request_id"]
            and barrier.get("attempt_id") == attempt["attempt_id"]
            and barrier.get("device_id") == identity["device_id"], "wrong confirmation attempt")
    junit = read_local(root, attempt["junit"])
    require(digest(junit) == barrier.get("junit_sha256"), "confirmation JUnit changed")
    validate_junit_case(junit, "activity-confirm-delete", "maestro/ios-activity-confirm-delete.yaml",
                        device=identity["device_id"])
    folder = (root / attempt["junit"]).parent
    require(folder.parent == root and attempt["junit"] == f"{folder.name}/junit.xml"
            and attempt["receipt"] == f"{folder.name}/receipt.json"
            and _json(root, f"{folder.name}/attempt-start.json") == attempt, "wrong confirmation directory")
    validate_junit_case(read_local(root, f"{folder.name}/prompt/junit.xml"), "activity-delete",
                        "maestro/ios-activity-delete.yaml", device=identity["device_id"])
    try:
        require_activity_row(json.loads(read_local(root, f"{folder.name}/row.json")), identity["run_id"])
        require_activity_dialog(json.loads(read_local(root, f"{folder.name}/dialog.json")), identity["run_id"])
    except FlowError as error:
        raise ActivityRecoveryError(str(error)) from None
    require(_json(root, f"{folder.name}/database-before.json") == manifest["creation"], "wrong pre-delete row")
    for name in ("api-before.json", "api-at-dialog.json"):
        api = _json(root, f"{folder.name}/{name}")
        require(all(api[key] == manifest["creation"][key] for key in
                    ("run_id", "schema", "owner_user_id", "title", "activity_id", "status"))
                and api["detail_status"] == api["profile_status"] == 200 and api["training_matches"] == 1,
                "wrong pre-delete API evidence")
    require(not any((folder / name).exists() for name in ("receipt.json", "database-after.json", "api-after.json"))
            and not (root / "verified-by-id.json").exists(), "unexpected post-confirmation verifier")


def _interruption_lookup(root, identity, activity_id, summary, cleanup):
    start = _json(root, "activity-supervisor-start.json")
    stopped = _json(root, "activity-supervisor-exit.json")
    barrier = _json(root, "activity-barrier.json")
    before = _json(root, "activity-before-recovery.json")
    for receipt in (start, stopped, before):
        require(receipt["run_id"] == identity["run_id"] and receipt["activity_id"] == activity_id,
                "interruption identity mismatch")
    require(start["request_id"] == identity["request_id"] and start["device_id"] == identity["device_id"]
            and start["replay_allowed"] is False
            and stopped["barrier"] == barrier and stopped["worker_exit_code"] == -9 and stopped["signal"] == "SIGKILL",
            "interruption worker mismatch")
    validate_confirmation(root, identity, barrier, stopped["worker_pid"])
    _check_arrivals(summary, activity_id, complete=True)
    require(before["sha256"] == summary["raw_sha256"] and before["create_count"] == before["delete_count"] == 1,
            "Activity arrivals changed during recovery")
    require(cleanup and cleanup.get("independent") is True and cleanup.get("device_lock_released") is True
            and cleanup.get("write_count") == cleanup.get("activity_arrival_count") == 2
            and cleanup.get("activity_response_count") == 2
            and cleanup.get("processes_stopped") is True and cleanup.get("fixture_pid") == start["fixture_pid"],
            "unconfirmed supervisor cleanup")
    lookup = _json(root, "activity-recovery-lookup.json")
    db = _json(root, "activity-recovery-db.json")
    api = _json(root, "activity-recovery-api.json")
    require(all(db[key] == api[key] == lookup[key] for key in
                ("run_id", "schema", "owner_user_id", "activity_id", "status"))
            and db["status"] == "activity_soft_deleted" and db["database_read_only"] is True
            and db["title"] == api["title"] == identity["title"]
            and db["deleted_at"] == lookup["deleted_at"] and db["count"] == lookup["count"] == 1
            and db["video_count"] == lookup["video_count"] == 0
            and api["detail_error_code"] == lookup["detail_error_code"] == "TENNIS_ACTIVITY_NOT_FOUND"
            and api["profile_status"] == lookup["profile_status"] == 200
            and api["detail_status"] == 404 and api["training_matches"] == 0,
            "interruption readback mismatch")
    return lookup


def evaluate_activity(root, *, lookup=None, cleanup_observation=None):
    root = local_root(root)
    report = {"recovery_version": 1, "status": "evidence_incomplete", "replay_allowed": False,
              "next_action": "read_only_review", "ui": "unknown", "api": "unknown",
              "database": "unknown", "cleanup": "unknown", "evidence": "incomplete",
              "errors": [], "missing": [], "original_status": None, "write_count": 0}
    try:
        _name, manifest, manifest_sha256 = load_activity_manifest(root)
        identity = identity_for_activity(manifest)
        report.update(run_id=identity["run_id"], request_id=identity["request_id"], identity=identity,
                      manifest_sha256=manifest_sha256, original_status=manifest.get("status"))
        activity_id = _activity_id_from_manifest(manifest)
        report["activity_id"] = activity_id
        inspect = inspect_run(identity["run_id"], root=root.parent, manifest_path=root / "manifest.json")
        report["original_inspect"] = inspect
        report["ui"] = inspect.get("ui", "unknown")
        report["api"] = inspect.get("api", "unknown")
        report["database"] = inspect.get("database", "unknown")
        report["cleanup"] = inspect.get("cleanup", "unknown")
        summary = read_arrivals(root, identity)
        cleanup_file = root / "cleanup.json"
        cleanup_value = None
        if cleanup_file.is_file():
            cleanup_value = _json(root, "cleanup.json")
            require(cleanup_value.get("run_id") == identity["run_id"]
                    and cleanup_value.get("schema") == identity["schema"], "cleanup identity mismatch")
            require(cleanup_value.get("schema_absent") is True
                    and cleanup_value.get("fixture_files_absent") is True, "cleanup is not independent")
            if cleanup_value.get("activity_arrivals_sha256") != summary["raw_sha256"]:
                # A pre-fix archive may have captured arrivals after POST but
                # before DELETE. Read the immutable lifecycle source to review
                # that historical run without replacing its original snapshot.
                fixture_log = manifest.get("fixture", {}).get("fixture_log")
                lifecycle = Path(fixture_log).expanduser() if isinstance(fixture_log, str) else None
                if (summary["create_count"] == 1 and summary["delete_count"] == 0 and lifecycle
                        and lifecycle.is_absolute() and lifecycle.parts[-5:] == (
                            "artifacts", "backend", "fixture-lifecycle", identity["run_id"], "fixture.log")):
                    raw = read_local(lifecycle.parent, ARRIVALS)
                    require(raw.startswith(read_local(root, ARRIVALS)), "Activity arrival prefix changed")
                    external = read_arrivals(root, identity, raw=raw)
                    if external["raw_sha256"] == cleanup_value.get("activity_arrivals_sha256"):
                        summary = external
                        report["arrival_source"] = "fixture_lifecycle_legacy"
        elif manifest.get("status") == "passed":
            report["missing"].append("cleanup.json")
        report["arrivals"] = {key: summary[key] for key in
                              ("present", "raw_sha256", "create_count", "delete_count", "response_count", "unpaired")}
        report["write_count"] = summary["create_count"] + summary["delete_count"]
        _check_arrivals(summary, activity_id, complete=False)
        if cleanup_value:
            require(cleanup_value.get("activity_create_count") == summary["create_count"]
                    and cleanup_value.get("activity_delete_count") == summary["delete_count"]
                    and cleanup_value.get("activity_arrivals_sha256") == summary["raw_sha256"],
                    "cleanup Activity arrival snapshot mismatch")
        for name, action in (("save-intent.json", "save"), ("delete-intent.json", "delete")):
            path = root / name
            if path.is_file():
                intent = _json(root, name)
                validate_intent(intent, identity, action, activity_id, stages=manifest.get("stages"))
                report[action + "_intent"] = {"path": name, "sha256": digest(read_local(root, name))}
            elif summary["delete_count" if action == "delete" else "create_count"]:
                report["missing"].append(name)
        binding_path = root / "save-binding.json"
        if binding_path.is_file():
            validate_save_binding(root, identity, activity_id)
            report["save_binding"] = {"path": "save-binding.json", "sha256": digest(read_local(root, "save-binding.json"))}
        elif manifest.get("status") == "passed":
            report["missing"].append("save-binding.json")
        if activity_id and isinstance(manifest.get("creation"), dict):
            require(manifest["creation"].get("owner_user_id") == identity["owner_user_id"],
                    "creation owner mismatch")
        if cleanup_observation:
            cleanup = _json(root, cleanup_observation)
            require(cleanup.get("run_id") == identity["run_id"] and cleanup.get("schema") == identity["schema"],
                    "cleanup observation identity mismatch")
            require(cleanup.get("activity_create_count") == summary["create_count"]
                    and cleanup.get("activity_delete_count") == summary["delete_count"],
                    "cleanup Activity arrival count mismatch")
            report["cleanup_observation"] = {"path": cleanup_observation, "sha256": digest(read_local(root, cleanup_observation))}
            report["cleanup"] = "passed" if cleanup.get("schema_absent") is True and cleanup.get("fixture_files_absent") is True else "failed"
        if (root / "activity-supervisor-start.json").exists():
            require(not report["missing"] and "save_binding" in report and inspect.get("status") == "incomplete"
                    and len(inspect["errors"]) == 1 and inspect["errors"][0].startswith("attempts:")
                    and inspect.get("cleanup") == "passed" and inspect.get("last_confirmed_stage") == "activity-open-training",
                    "interrupted Activity prerequisites incomplete")
            verified = _interruption_lookup(root, identity, activity_id, summary, cleanup_value)
            require(lookup is None or lookup == verified, "conflicting supervisor lookup")
            lookup = verified
            report["missing"].append("original post-delete verifier")
            report["interruption"] = {"stage": "after_confirm_before_verify", "worker_exit_code": -9,
                                      "business_replay_count": 0}
        if lookup is not None:
            state = _lookup_check(lookup, identity, activity_id)
            report["lookup"] = dict(read_only=True, status=state)
            report["database"] = "passed" if state == "activity_soft_deleted" else report["database"]
            if state == "activity_soft_deleted":
                report["api"] = "passed" if lookup.get("detail_status") == 404 else report["api"]
        complete = (not report["missing"] and manifest.get("status") == "passed" and inspect.get("status") == "passed"
                    and cleanup_value is not None
                    and report["ui"] == report["api"] == report["database"] == report["cleanup"] == "passed")
        if complete:
            _check_arrivals(summary, activity_id, complete=True)
            report.update(status="passed", evidence="passed", next_action="archive_only")
        elif manifest.get("status") in {"failed", "inconclusive"}:
            report["status"] = "failed"
        return report
    except (ActivityRecoveryError, OSError, ValueError, TypeError, KeyError) as error:
        report["status"] = "failed" if isinstance(error, ActivityRecoveryError) else "manual_review_required"
        report["errors"].append(str(error))
        return report


def _history(root):
    directory = root / RECOVERY_DIRECTORY
    if not directory.exists():
        return []
    local_root(directory)
    paths = sorted(directory.glob("[0-9][0-9][0-9][0-9][0-9][0-9].json"))
    if [path.stem for path in paths] != [f"{index:06d}" for index in range(1, len(paths) + 1)]:
        raise ActivityRecoveryError("Activity recovery receipt sequence mismatch")
    values = []
    previous = None
    for index, path in enumerate(paths, 1):
        value = parse_json(read_local(root, f"{RECOVERY_DIRECTORY}/{path.name}"))
        require(isinstance(value, dict) and value.get("recovery_count") == index
                and value.get("replay_allowed") is False and "previous_receipt_sha256" in value
                and value["previous_receipt_sha256"] == previous, "Activity recovery receipt chain mismatch")
        previous = digest(canonical(value))
        values.append(value)
    return values


def _review(root, prior, lookup, cleanup_observation):
    report = evaluate_activity(root, lookup=lookup, cleanup_observation=cleanup_observation)
    for item in prior:
        require(item.get("run_id") == report.get("run_id") and item.get("manifest_sha256") == report.get("manifest_sha256"),
                "Activity recovery original snapshot changed")
    if prior and report.get("status") == "passed" and any(item.get("status") != "passed" for item in prior):
        report.update(status="manual_review_required", evidence="incomplete", next_action="read_only_review")
        report["errors"].append("prior Activity recovery was incomplete or uncertain")
    report["recovery_count"] = len(prior)
    return report


def inspect_activity_recovery(root, *, lookup=None, cleanup_observation=None):
    root = local_root(root)
    return _review(root, _history(root), lookup, cleanup_observation)


def recover_activity(root, *, lookup=None, lookup_receipt=None, cleanup_observation=None):
    root = local_root(root)
    require(lookup is None or lookup_receipt is None, "ambiguous Activity lookup")
    with locked(root, ".activity-recovery.lock"):
        prior = _history(root)
        if lookup_receipt:
            lookup = _json(root, lookup_receipt)
        report = _review(root, prior, lookup, cleanup_observation)
        report.update(recovery_count=len(prior) + 1, recovered_at=now(), previous_receipt_sha256=(
            digest(canonical(prior[-1])) if prior else None))
        report["exit_code"] = int(report["status"] != "passed")
        directory = root / RECOVERY_DIRECTORY
        if not directory.exists():
            directory.mkdir(mode=0o700)
        write_exclusive(root, f"{RECOVERY_DIRECTORY}/{len(prior) + 1:06d}.json", report)
        return report
