"""Activity-specific recovery contract and read-only evidence checks."""
from __future__ import annotations

import json
import re
from pathlib import Path
from uuid import UUID

from scripts.artifact_index import canonical, digest, locked, local_root, now, parse_json, read_local, write_exclusive
from scripts.inspect_single_run import ACTIVITY, inspect_run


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
            return name, _json(root, name), digest(read_local(root, name))
        except FileNotFoundError:
            continue
    raise ActivityRecoveryError("Activity manifest is missing")


def validate_intent(value, identity, action, activity_id=None):
    require(value.get("run_id") == identity["run_id"] and value.get("schema") == identity["schema"],
            action + " intent identity mismatch")
    require(value.get("action") == ("create" if action == "save" else "delete"),
            action + " intent operation mismatch")
    require(value.get("outcome") == "unknown" and value.get("replay_allowed") is False,
            action + " intent must remain unknown and non-replayable")
    require(value.get("owner_user_id") == identity["owner_user_id"], action + " intent owner mismatch")
    require(isinstance(value.get("request_id"), str) and value["request_id"],
            action + " intent request ID missing")
    if value.get("contract_version") == 1:
        require(value.get("request_id") == identity["request_id"],
                action + " intent request ID mismatch")
        require(isinstance(value.get("attempt_id"), str) and value["attempt_id"],
                action + " intent attempt ID missing")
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
    require(isinstance(lookup, dict) and lookup.get("read_only") is True, "Activity lookup must be read-only")
    require(lookup.get("run_id") == identity["run_id"] and lookup.get("schema") == identity["schema"],
            "Activity lookup identity mismatch")
    require(lookup.get("owner_user_id") == identity["owner_user_id"]
            and lookup.get("activity_id") == activity_id, "Activity lookup object mismatch")
    require(lookup.get("database_transaction") == "read_only", "Activity lookup database is not read-only")
    state = lookup.get("status") or lookup.get("db_status")
    if state == "activity_soft_deleted":
        require(lookup.get("detail_status") == 404 and lookup.get("training_matches") == 0
                and isinstance(lookup.get("deleted_at"), str) and lookup["deleted_at"],
                "soft-deleted Activity lookup mismatch")
    elif state == "activity_exists_private":
        require(lookup.get("detail_status") == 200 and lookup.get("training_matches") == 1,
                "active Activity lookup mismatch")
    else:
        raise ActivityRecoveryError("Activity lookup state is unavailable")
    return state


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
                validate_intent(intent, identity, action, activity_id)
                if intent.get("contract_version") == 1:
                    stage = "activity-save-detail" if action == "save" else "activity-delete"
                    attempts = [entry for entry in manifest["stages"] if entry["stage"] == stage
                                and entry["attempt_id"] == intent["attempt_id"]]
                    require(len(attempts) == 1 and attempts[0]["request_id"] == identity["request_id"],
                            action + " intent does not match a recorded attempt")
                    require(all(intent.get(k) == identity[k] for k in ("api_origin", "autotest_commit", "product_commit")),
                            action + " intent source mismatch")
                report[action + "_intent"] = {"path": name, "sha256": digest(read_local(root, name))}
            elif summary["delete_count" if action == "delete" else "create_count"]:
                report["missing"].append(name)
        binding_path = root / "save-binding.json"
        if binding_path.is_file():
            binding = _json(root, "save-binding.json")
            require(binding.get("run_id") == identity["run_id"] and binding.get("schema") == identity["schema"]
                    and binding.get("owner_user_id") == identity["owner_user_id"]
                    and binding.get("activity_id") == activity_id
                    and binding.get("database_read_only") is True,
                    "save binding mismatch")
            save_intent = read_local(root, "save-intent.json")
            require(binding.get("intent_sha256") == digest(save_intent), "save binding intent digest mismatch")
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
