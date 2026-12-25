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
from urllib.parse import urlsplit
from uuid import UUID


class SendError(RuntimeError):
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
    return (item.get("conversation_id") == conversation_id
            and item.get("sender_user_id") == sender_id
            and item.get("message_type") == "text"
            and item.get("text_content") == f"ios-foreground-{run_id}"
            and item.get("client_message_id") == expected_client_id
            and item.get("status") == "sent"
            and "deleted_at" in item and item["deleted_at"] is None
            and isinstance(item.get("message_id"), str) and bool(item["message_id"].strip()))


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


def read_intent(path: Path, expected: dict) -> dict:
    path = path.expanduser()
    if path.is_symlink():
        raise SendError("intent_symlink_rejected")
    try:
        with path.open(encoding="utf-8") as stream:
            if os.fstat(stream.fileno()).st_mode & 0o077:
                raise SendError("intent_permissions_must_be_0600")
            value = json.load(stream)
    except FileNotFoundError:
        raise SendError("intent_missing") from None
    except json.JSONDecodeError:
        raise SendError("intent_json_invalid") from None
    if not isinstance(value, dict):
        raise SendError("intent_json_invalid")
    fields = ("run_id", "schema", "api_origin", "conversation_id",
              "sender_user_id", "message_text", "client_message_id")
    if value.get("kind") != "ios_single_simulator_foreground_message_intent" or any(
            value.get(field) != expected.get(field) for field in fields):
        raise SendError("intent_identity_mismatch")
    if value.get("send_outcome") != "unknown" or value.get("send_attempts") != 1:
        raise SendError("intent_state_invalid")
    return value


def write_intent(path: Path, intent: dict) -> None:
    """Create a private intent exactly once; never overwrite a prior attempt."""
    path = path.expanduser()
    if path.is_symlink() or path.exists():
        raise SendError("intent_already_exists_or_symlinked")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    parent_info = path.parent.lstat()
    if (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.getuid()
            or parent_info.st_mode & 0o077):
        raise SendError("intent_parent_permissions_invalid")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(intent, output, ensure_ascii=False, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.link(temporary, path, follow_symlinks=False)
    except FileExistsError:
        raise SendError("intent_already_exists_or_symlinked") from None
    finally:
        temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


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


def send_once(fixture: dict, request=api_request, *, intent_path: Path | None = None) -> dict:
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
        "message_id": None,
        "overall": "failed",
        "cleanup": "fixture_owner_managed",
    }
    expected_intent = intent_payload(origin=origin, run_id=run_id, schema=fixture["schema"],
                                     conversation_id=conversation_id, sender_id=sender_id,
                                     body=body, client_id=client_id)
    intent_path = intent_path.expanduser()
    existing_intent = read_intent(intent_path, expected_intent) if intent_path.exists() else None
    report["intent"] = "recovery_only" if existing_intent is not None else str(intent_path)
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
    if status != 200 or login.get("user", {}).get("user_id") != sender_id or not login.get("access_token"):
        report["login_result"] = "confirmed_failure"
        return report
    report["login_result"] = "confirmed_success"
    token = login["access_token"]

    if existing_intent is not None:
        report["http_result"] = "response_unknown"
    else:
        before = read_by_client_id(request, token, recovery_endpoint, report, "preflight")
        if before != "message_absent":
            report["business_result"] = before
            if before == "message_present_once":
                report["existing_match_count"] = 1
                report["business_result"] = "run_message_already_present"
            return report
        write_intent(intent_path, expected_intent)
        report["send_attempts"] = 1
        try:
            status, response = request(origin, "POST", endpoint, token=token, payload={
                "message_type": "text", "text_content": body, "client_message_id": client_id,
            })
        except InvalidResponse as error:
            report["http_result"] = "confirmed_success" if 200 <= error.status < 300 else "confirmed_failure"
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

    # This is the only post-write request. It is read-only and never triggers a resend.
    phase = "recovery" if report["http_result"] == "response_unknown" else "post_write"
    report["business_result"] = read_by_client_id(request, token, recovery_endpoint, report, phase)
    if (report["http_result"] == "confirmed_success"
            and report["response_validation"] == "matched"
            and report["business_result"] == "message_present_once"):
        report["overall"] = "passed"
    elif report["http_result"] == "response_unknown" and report["business_result"] == "message_present_once":
        report["overall"] = "inconclusive_http_unknown_state_confirmed"
    return report


def read_fixture(path: Path) -> dict:
    path = path.expanduser()
    if path.is_symlink():
        raise SendError("fixture_symlink_rejected")
    path = path.resolve()
    with path.open(encoding="utf-8") as stream:
        if os.fstat(stream.fileno()).st_mode & 0o077:
            raise SendError("fixture_permissions_must_be_0600")
        value = json.load(stream)
    if not isinstance(value, dict):
        raise SendError("fixture_json_invalid")
    return value


def write_receipt(path: Path, report: dict) -> None:
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or path.exists():
        raise SendError("receipt_already_exists_or_symlinked")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    parent_info = path.parent.lstat()
    if (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.getuid()
            or parent_info.st_mode & 0o077):
        raise SendError("receipt_parent_permissions_invalid")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, sort_keys=True)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    try:
        os.link(temporary, path, follow_symlinks=False)
    except FileExistsError:
        temporary.unlink(missing_ok=True)
        raise SendError("receipt_already_exists_or_symlinked") from None
    temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--intent", required=True, type=Path, help="Private, write-once intent marker for message POST recovery")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        report = send_once(read_fixture(args.fixture), intent_path=args.intent)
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
