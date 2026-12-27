"""Send exactly one run-scoped message for a foreground UI observation."""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from urllib.parse import urlsplit
from uuid import UUID


class SendError(RuntimeError):
    pass


class AlreadyPublished(SendError):
    pass


class LegacyFixture(SendError):
    pass


class InvalidResponse(RuntimeError):
    def __init__(self, status: int):
        super().__init__("invalid_json_response")
        self.status = status


def validate_fixture(fixture: dict) -> tuple[str, str, str, str]:
    run_id = fixture.get("run_id")
    schema = fixture.get("schema")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise SendError("fixture_run_id_invalid")
    if schema != f"test_mobile_{run_id}" or fixture.get("platform") != "ios":
        raise SendError("fixture_identity_or_platform_mismatch")
    origin = fixture.get("api_origin")
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except (TypeError, ValueError):
        raise SendError("fixture_api_origin_invalid") from None
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not port
            or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise SendError("fixture_api_origin_not_loopback")
    accounts = fixture.get("accounts")
    if not isinstance(accounts, dict) or not isinstance(accounts.get("A"), dict) or not isinstance(accounts.get("B"), dict):
        raise SendError("fixture_accounts_invalid")
    actor, peer = accounts["A"], accounts["B"]
    try:
        UUID(str(fixture.get("conversation_id")))
        UUID(str(actor.get("user_id")))
        UUID(str(peer.get("user_id")))
    except (ValueError, TypeError, AttributeError):
        raise SendError("fixture_conversation_identity_invalid") from None
    if actor["user_id"] == peer["user_id"]:
        raise SendError("fixture_account_roles_overlap")
    if not isinstance(actor.get("phone"), str) or not re.fullmatch(r"1[0-9]{10}", actor["phone"]):
        raise SendError("fixture_sender_phone_invalid")
    if not isinstance(fixture.get("code"), str) or not re.fullmatch(r"[0-9]{6}", fixture["code"]):
        raise SendError("fixture_development_code_invalid")
    return origin, run_id, str(UUID(str(fixture["conversation_id"]))), actor["user_id"]


def api_request(origin: str, method: str, path: str, *, payload=None, token=None, timeout=5):
    parsed = urlsplit(origin)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=timeout)
    headers = {}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, separators=(",", ":"))
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        status = response.status
        raw = response.read(256 * 1024)
    finally:
        connection.close()
    try:
        value = json.loads(raw) if raw else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise InvalidResponse(status) from None
    if not isinstance(value, dict):
        raise InvalidResponse(status)
    return status, value


def message_matches(item: dict, *, run_id: str, conversation_id: str, sender_id: str,
                    client_message_id: str | None = None) -> bool:
    expected_client_id = client_message_id or f"autotest-ios-foreground-{run_id}"
    message_id = item.get("message_id")
    try:
        valid_message_id = isinstance(message_id, str) and str(UUID(message_id)) == message_id.lower()
    except ValueError:
        valid_message_id = False
    return (item.get("conversation_id") == conversation_id
            and item.get("sender_user_id") == sender_id
            and item.get("message_type") == "text"
            and item.get("text_content") == f"ios-foreground-{run_id}"
            and item.get("client_message_id") == expected_client_id
            and item.get("status") == "sent"
            and "deleted_at" in item and item["deleted_at"] is None
            and valid_message_id)


def intent_payload(*, origin: str, run_id: str, schema: str, conversation_id: str,
                   sender_id: str, body: str, client_id: str) -> dict:
    """Build the durable, secret-free marker written immediately before POST."""
    return {
        "kind": "ios_single_simulator_foreground_message_intent",
        "run_id": run_id,
        "schema": schema,
        "api_origin": origin,
        "conversation_id": conversation_id,
        "sender_user_id": sender_id,
        "message_text": body,
        "client_message_id": client_id,
        "send_attempts": 1,
        "send_outcome": "unknown",
    }


def _require_private_directory(directory: Path) -> None:
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SendError("private_directory_required")


def _require_no_symlink_components(path: Path) -> Path:
    """Return an absolute lexical path after rejecting links in every existing component."""
    absolute = Path(os.path.abspath(path.expanduser()))
    system_var = Path("/var")
    if absolute == system_var or system_var in absolute.parents:
        absolute = system_var.resolve() / absolute.relative_to(system_var)
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode):
            raise SendError("private_path_symlink_rejected")
    return absolute


def _private_text(path: Path) -> str:
    path = _require_no_symlink_components(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 65536):
            raise SendError("private_file_requires_owner_and_0600")
        return stream.read()


def fixture_lifecycle_directory(fixture: dict, *, allow_ended: bool = False, allow_legacy: bool = False) -> Path:
    """Use the fixture owner's log, independent of the caller's checkout and artifact paths."""
    run_id = fixture.get("run_id")
    location = fixture.get("fixture_log")
    if not isinstance(location, str) or not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise SendError("fixture_lifecycle_missing")
    log = Path(location)
    if (not log.is_absolute() or log.parts[-5:] != ("artifacts", "backend", "fixture-lifecycle", run_id, "fixture.log")
            or log.resolve() != log or not log.is_file()):
        raise SendError("fixture_lifecycle_path_invalid")
    _require_private_directory(log.parent)
    raw = _private_text(log)
    try:
        events = [json.loads(line) for line in raw.splitlines()]
    except json.JSONDecodeError:
        raise SendError("fixture_lifecycle_invalid") from None
    if not raw.endswith("\n") or any(not isinstance(event, dict) or event.get("run_id") != run_id for event in events):
        raise SendError("fixture_lifecycle_identity_mismatch")
    if allow_ended and len(events) == 4 and events[-1].get("stage") in ("teardown_verified", "teardown_unconfirmed"):
        if events.pop().get("schema") != fixture.get("schema"):
            raise SendError("fixture_teardown_mismatch")
    if [event.get("stage") for event in events] != ["prepared", "seeded", "serving"]:
        raise SendError("fixture_lifecycle_not_serving")
    prepared, seeded, serving = events
    if (fixture.get("platform") != "ios" or fixture.get("schema") != f"test_mobile_{run_id}"
            or not re.fullmatch(r"tennis_mobile_e2e_[a-z0-9_]{1,38}", str(fixture.get("database")))
            or any(prepared.get(key) != fixture.get(key) for key in ("schema", "platform", "database", "api_origin"))
            or serving.get("bind_host") != "127.0.0.1" or fixture.get("api_origin") != f"http://127.0.0.1:{serving.get('port')}"
            or seeded.get("account_count") != 2 or seeded.get("conversation_ready") is not True
            or seeded.get("database_health") != "ok"):
        raise SendError("fixture_lifecycle_identity_mismatch")
    if "foreground_message" not in seeded:
        if allow_legacy:
            return log.parent
        raise LegacyFixture("fixture_message_admission_missing")
    accounts = fixture.get("accounts")
    if not isinstance(accounts, dict) or not all(isinstance(accounts.get(role), dict) for role in ("A", "B")):
        raise SendError("fixture_accounts_invalid")
    if seeded.get("foreground_message") != {
        "protocol": "fixture_intent_v1", "fixture_log": str(log),
        "sender_user_id": accounts["A"].get("user_id"),
        "recipient_user_id": accounts["B"].get("user_id"),
        "conversation_id": fixture.get("conversation_id"),
    }:
        raise SendError("fixture_message_admission_mismatch")
    return log.parent


def read_intent(path: Path, expected: dict) -> dict:
    try:
        value = json.loads(_private_text(path.expanduser()))
    except FileNotFoundError:
        raise SendError("intent_missing") from None
    except json.JSONDecodeError:
        raise SendError("intent_json_invalid") from None
    if not isinstance(value, dict):
        raise SendError("intent_json_invalid")
    fields = ("run_id", "schema", "api_origin", "conversation_id",
              "sender_user_id", "message_text", "client_message_id")
    if any(value.get(field) != expected.get(field) for field in fields):
        raise SendError("intent_identity_mismatch")
    if type(value.get("send_attempts")) is not int:
        raise SendError("intent_state_invalid")
    if value.get("kind") == "ios_single_simulator_foreground_message_preflight_stopped":
        if (value.get("send_outcome") != "not_attempted" or value["send_attempts"] != 0
                or value.keys() != expected.keys() | {"preflight", "result"}
                or not isinstance(value["preflight"], dict)
                or value["preflight"].keys() - {"http_status", "found", "message_id"}):
            raise SendError("preflight_evidence_invalid")
    elif value != expected:
        raise SendError("intent_state_invalid")
    return value


def _publish(path: Path, value: dict) -> None:
    """Sync the private file and exclusively publish it before syncing the directory."""
    path = _require_no_symlink_components(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = _require_no_symlink_components(path)
    _require_private_directory(path.parent)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.link(temporary, path, follow_symlinks=False)
    except FileExistsError:
        raise AlreadyPublished("private_file_already_exists") from None
    finally:
        Path(temporary).unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def write_intent(path: Path, intent: dict) -> None:
    _publish(path, intent)


def dispatch_evidence(intent: dict, report: dict) -> dict:
    # This record is written only after the request returned or raised. A timeout
    # cannot prove arrival at the server, even when the intent is durable.
    return {
        **{key: value for key, value in intent.items() if key != "send_outcome"},
        "kind": "ios_single_simulator_foreground_message_dispatch",
        "send_attempts": report["send_attempts"],
        "http_result": report["http_result"], "http_status": report.get("http_status"),
        "response_validation": report["response_validation"], "message_id": report["message_id"],
    }


def read_dispatch(path: Path, intent: dict) -> dict:
    value = json.loads(_private_text(path))
    if not isinstance(value, dict) or not {"http_result", "http_status", "response_validation", "message_id"} <= value.keys():
        raise SendError("dispatch_invalid")
    if type(value.get("send_attempts")) is not int or value["send_attempts"] != 1 or value != dispatch_evidence(intent, value):
        raise SendError("dispatch_identity_mismatch")
    status, validation, message_id = value["http_status"], value["response_validation"], value["message_id"]
    if status is None:
        if value["http_result"] != "response_unknown" or validation != "not_observed" or message_id is not None:
            raise SendError("dispatch_unknown_invalid")
    elif (type(status) is not int or not 100 <= status <= 599
          or validation not in ("matched", "mismatch", "invalid_json")
          or value["http_result"] != ("confirmed_success" if status == 201 else "confirmed_failure")):
        raise SendError("dispatch_status_invalid")
    if validation == "matched":
        if status != 201 or not isinstance(message_id, str) or not message_id.strip():
            raise SendError("dispatch_message_invalid")
    elif message_id is not None:
        raise SendError("dispatch_unverified_message")
    return value


def observed_message_id(path: Path, intent: dict) -> str:
    evidence = json.loads(_private_text(path))
    if not isinstance(evidence, dict) or evidence.get("intent") != intent:
        raise SendError("observation_identity_mismatch")
    message_id = evidence.get("message_id")
    if not isinstance(message_id, str) or not message_id.strip():
        raise SendError("observation_message_id_missing")
    return message_id


def require_no_message_arrivals(directory: Path) -> None:
    # The fixture creates the file on first arrival, before appending the event.
    # Even an empty file or a dangling link prevents a fresh dispatch.
    try:
        (directory / "message-posts.jsonl").lstat()
    except FileNotFoundError:
        return
    raise SendError("prior_message_arrival_requires_recovery")


def message_history(fixture: dict, alias: Path, intent: dict, report: dict) -> tuple[Path | None, bool]:
    alias = _require_no_symlink_components(alias)
    if alias.parent.exists():
        _require_private_directory(alias.parent)
    explicit = read_intent(alias, intent) if alias.exists() else None
    if explicit and "fixture_log" not in fixture:
        # Older callers may have only a user-supplied marker. It grants no write permission.
        return None, True
    try:
        directory = fixture_lifecycle_directory(fixture)
    except LegacyFixture:
        if explicit:
            return None, True
        raise
    canonical = directory / "message-foreground-intent.json"
    dispatch = directory / "message-foreground-dispatch.json"
    observation = directory / "message-foreground-observed.json"
    if any(path.is_symlink() for path in (canonical, dispatch, observation)):
        raise SendError("message_history_path_invalid")
    resolved_alias = alias.resolve()
    if directory.parent in resolved_alias.parents and resolved_alias != canonical:
        raise SendError("intent_alias_in_reserved_lifecycle")
    report["canonical_intent"] = str(canonical)
    report["dispatch_receipt"] = str(dispatch)
    if not canonical.exists():
        if dispatch.exists() or observation.exists():
            raise SendError("message_evidence_without_intent")
        if not explicit:
            require_no_message_arrivals(directory)
            return canonical, False
        # A caller brought an older marker to a newly admitted fixture. Bind
        # that prior attempt to this action before any other alias can be used.
        try:
            write_intent(canonical, explicit)
        except AlreadyPublished:
            pass
    prior = read_intent(canonical, intent)
    if prior["send_attempts"] == 0:
        if dispatch.exists():
            raise SendError("dispatch_after_blocked_preflight")
        report["original_preflight"] = prior["preflight"]
        report["message_id"] = prior["preflight"].get("message_id")
    if dispatch.exists():
        previous = read_dispatch(dispatch, intent)
        report["original_dispatch"] = previous
        report["message_id"] = previous["message_id"]
    if observation.exists():
        known_id = observed_message_id(observation, intent)
        if report["message_id"] not in (None, known_id):
            raise SendError("dispatch_observation_conflict")
        report["message_id"] = known_id
    return canonical, True


def read_by_client_id(request, token: str, endpoint: str, report: dict, phase: str) -> str:
    """Use the single-message recovery contract, including an explicit negative preflight."""
    evidence = {}
    report["by_client_id"][phase] = evidence
    prefix = "preflight_read" if phase == "preflight" else "readback"
    try:
        status, payload = request(report["api_origin"], "GET", endpoint, token=token)
    except InvalidResponse as error:
        evidence["http_status"] = error.status
        return f"{prefix}_failed"
    except (OSError, http.client.HTTPException):
        evidence["http_status"] = None
        return f"{prefix}_unknown"
    evidence["http_status"] = status
    if (status != 200 or not isinstance(payload, dict) or "message" not in payload
            or payload.keys() - {"found", "message", "event_id"}):
        return f"{prefix}_failed"
    message = payload["message"]
    if payload.get("found") is False and message is None and payload.get("event_id") is None:
        evidence["found"] = False
        return "message_absent"
    if payload.get("found") is not True or not isinstance(message, dict):
        return f"{prefix}_failed"
    evidence["found"] = True
    if not message_matches(message, run_id=report["run_id"], conversation_id=report["conversation_id"],
                           sender_id=report["sender_user_id"], client_message_id=report["client_message_id"]):
        return "identity_or_content_mismatch"
    evidence["message_id"] = message["message_id"]
    if report["message_id"] is not None and message["message_id"] != report["message_id"]:
        return "message_id_mismatch"
    report["message_id"] = message["message_id"]
    return "message_present_once"


def check_recovery_owner(directory: Path, owner: dict | None) -> None:
    path = directory / "recovery-owner.json"
    if os.path.lexists(path) or owner is not None:
        if not owner or owner.get("pid") != os.getpid() or json.loads(_private_text(path)) != owner:
            raise SendError("recovery_owner_mismatch")


def send_once(fixture: dict, request=api_request, *, intent_path: Path | None = None,
              phase_hook=None, owner=None) -> dict:
    if intent_path is None:
        raise SendError("intent_path_required")
    origin, run_id, conversation_id, sender_id = validate_fixture(fixture)
    endpoint = f"/api/v1/messages/conversations/{conversation_id}/messages"
    body = f"ios-foreground-{run_id}"
    client_id = f"autotest-ios-foreground-{run_id}"
    recovery_endpoint = f"{endpoint}/by-client-id/{client_id}"
    report = {
        "kind": "ios_single_simulator_foreground_message",
        "run_id": run_id,
        "schema": fixture["schema"],
        "api_origin": origin,
        "conversation_id": conversation_id,
        "sender_user_id": sender_id,
        "message_text": body,
        "client_message_id": client_id,
        "send_attempts": 0,
        "http_result": "not_attempted",
        "response_validation": "not_observed",
        "business_result": "unknown",
        "by_client_id": {},
        "canonical_intent": None,
        "dispatch_receipt": None,
        "original_dispatch": None,
        "message_id": None,
        "overall": "failed",
        "cleanup": "fixture_owner_managed",
    }
    expected_intent = intent_payload(origin=origin, run_id=run_id, schema=fixture["schema"],
                                     conversation_id=conversation_id, sender_id=sender_id,
                                     body=body, client_id=client_id)
    intent_path = intent_path.expanduser()
    canonical, recovery = message_history(fixture, intent_path, expected_intent, report)
    if canonical is not None and not recovery:
        check_recovery_owner(canonical.parent, owner)
    report["intent"] = "recovery_only" if recovery else str(intent_path)
    account = fixture["accounts"]["A"]
    try:
        status, login = request(origin, "POST", "/api/v1/auth/phone-login",
                                payload={"phone": account["phone"], "code": fixture["code"]})
    except InvalidResponse as error:
        report["login_result"] = "response_invalid"
        report["login_http_status"] = error.status
        return report
    except (OSError, TimeoutError, http.client.HTTPException):
        report["login_result"] = "response_unknown"
        return report
    report["login_http_status"] = status
    if (status != 200 or not isinstance(login, dict) or not isinstance(login.get("user"), dict)
            or login["user"].get("user_id") != sender_id or not login.get("access_token")):
        report["login_result"] = "confirmed_failure"
        return report
    report["login_result"] = "confirmed_success"
    token = login["access_token"]

    if not recovery:
        before = read_by_client_id(request, token, recovery_endpoint, report, "preflight")
        if canonical is None or fixture_lifecycle_directory(fixture) != canonical.parent:
            raise SendError("fixture_lifecycle_changed")
        if before == "message_absent" and phase_hook is not None:
            phase_hook("preflight_absent", report)
        check_recovery_owner(canonical.parent, owner)
        marker = expected_intent
        if before != "message_absent":
            # A positive or ambiguous preflight must survive a later empty lookup.
            marker = {**expected_intent, "kind": "ios_single_simulator_foreground_message_preflight_stopped",
                      "send_outcome": "not_attempted", "send_attempts": 0,
                      "preflight": report["by_client_id"]["preflight"], "result": before}
        # Both processes may observe the same negative lookup. Only the winner
        # of this fixture-scoped publication can enter the message POST branch.
        try:
            write_intent(canonical, marker)
        except AlreadyPublished:
            message_history(fixture, canonical, expected_intent, report)
            report["intent"] = "recovery_only"
            recovery = True
        if before != "message_absent":
            report["business_result"] = before
            if before == "message_present_once":
                report["existing_match_count"] = 1
                report["business_result"] = "run_message_already_present"
            return report

    if recovery:
        if "original_preflight" not in report:
            report["http_result"] = "response_unknown"
    else:
        if intent_path.resolve() != canonical:
            write_intent(intent_path, expected_intent)
        require_no_message_arrivals(canonical.parent)
        if phase_hook is not None:
            phase_hook("intent_published", report)
            if fixture_lifecycle_directory(fixture) != canonical.parent:
                raise SendError("fixture_lifecycle_changed")
            require_no_message_arrivals(canonical.parent)
        check_recovery_owner(canonical.parent, owner)
        report["send_attempts"] = 1
        try:
            status, response = request(origin, "POST", endpoint, token=token, payload={
                "message_type": "text", "text_content": body, "client_message_id": client_id,
            })
        except InvalidResponse as error:
            report["http_result"] = "confirmed_success" if error.status == 201 else "confirmed_failure"
            report["http_status"] = error.status
            report["response_validation"] = "invalid_json"
        except (OSError, TimeoutError, http.client.HTTPException):
            report["http_result"] = "response_unknown"
            report["response_validation"] = "not_observed"
        else:
            report["http_status"] = status
            report["http_result"] = "confirmed_success" if status == 201 else "confirmed_failure"
            response_message = response.get("message") if isinstance(response, dict) else None
            if (status == 201 and isinstance(response_message, dict)
                    and message_matches(response_message, run_id=run_id, conversation_id=conversation_id,
                                        sender_id=sender_id, client_message_id=client_id)):
                report["response_validation"] = "matched"
                report["message_id"] = response_message.get("message_id")
            else:
                report["response_validation"] = "mismatch"
        if phase_hook is not None:
            phase_hook("post_result_observed", report)
        report["original_dispatch"] = dispatch_evidence(expected_intent, report)
        write_receipt(Path(report["dispatch_receipt"]), report["original_dispatch"])

    # This is the only post-write request. It is read-only and never triggers a resend.
    phase = "recovery" if recovery or report["http_result"] == "response_unknown" else "post_write"
    report["business_result"] = read_by_client_id(request, token, recovery_endpoint, report, phase)
    if (canonical and report["business_result"] == "message_present_once"
            and not (report["original_dispatch"] or {}).get("message_id")):
        # A lost response can leave the first validated lookup as the only ID.
        observation = canonical.with_name("message-foreground-observed.json")
        try:
            write_receipt(observation, {"intent": expected_intent, "message_id": report["message_id"]})
        except AlreadyPublished:
            if observed_message_id(observation, expected_intent) != report["message_id"]:
                report["business_result"] = "message_id_mismatch"
    if (report["http_result"] == "confirmed_success"
            and report["response_validation"] == "matched"
            and report["business_result"] == "message_present_once"):
        report["overall"] = "passed"
    elif report["http_result"] == "response_unknown" and report["business_result"] == "message_present_once":
        report["overall"] = "inconclusive_http_unknown_state_confirmed"
    return report


def read_fixture(path: Path) -> dict:
    value = json.loads(_private_text(path.expanduser()))
    if not isinstance(value, dict):
        raise SendError("fixture_json_invalid")
    return value


def write_receipt(path: Path, report: dict) -> None:
    _publish(path, report)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--intent", required=True, type=Path, help="Private intent copy or explicit prior marker for recovery")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        fixture = read_fixture(args.fixture)
        output = _require_no_symlink_components(args.output)
        intent = _require_no_symlink_components(args.intent)
        if output.exists() or output.resolve() == intent.resolve():
            raise SendError("unsafe_output_path")
        if isinstance(fixture.get("fixture_log"), str) and output.resolve().parent == Path(fixture["fixture_log"]).parent:
            raise SendError("output_must_be_outside_fixture_lifecycle")
        output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _require_private_directory(output.parent)
        report = send_once(fixture, intent_path=intent)
        write_receipt(args.output, report)
    except (OSError, ValueError, SendError, json.JSONDecodeError) as error:
        print(f"Foreground message sender stopped ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(json.dumps({key: report.get(key) for key in
                      ("run_id", "send_attempts", "http_result", "business_result", "overall")},
                     ensure_ascii=False))
    return 0 if report["overall"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
