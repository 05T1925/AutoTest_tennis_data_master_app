"""AutoTest local message fixture using backend APIs from an explicit product checkout."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import signal
import socket
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import quote, urlencode

import psycopg
import uvicorn
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from local_network import HOST, PLATFORMS, NetworkError, matching_network


class FixtureError(Exception):
    """An error with a message safe to print without disclosing input values."""


def cleanup_scope_sha256(run_id: str, schema: str, database: str) -> str:
    """Hash the durable identifiers that define one fixture cleanup scope."""
    scope = {"database": database, "run_id": run_id, "schema": schema}
    encoded = json.dumps(scope, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def local_database() -> tuple[str, str]:
    if any(key.startswith("PG") for key in os.environ):
        raise FixtureError("Unset PG* environment variables; use TENNIS_MOBILE_TEST_DSN only.")
    try:
        params = conninfo_to_dict(os.environ.get("TENNIS_MOBILE_TEST_DSN", ""))
    except psycopg.Error:
        raise FixtureError("TENNIS_MOBILE_TEST_DSN is not a PostgreSQL connection string.") from None
    dbname = params.get("dbname", "")
    if (
        set(params) - {"host", "port", "dbname", "user", "password"}
        or params.get("host") != "127.0.0.1"
        or not params.get("user")
        or not re.fullmatch(r"[0-9]{1,5}", params.get("port", ""))
        or not 1 <= int(params["port"]) <= 65535
        or not re.fullmatch(r"tennis_mobile_e2e_[a-z0-9_]{1,38}", dbname)
    ):
        raise FixtureError("Use an explicit 127.0.0.1 PostgreSQL host, port, user and a dedicated tennis_mobile_e2e_* database.")
    # The schema harness rewrites URI query parameters, so normalize libpq input to a URI.
    user = quote(params["user"], safe="")
    if "password" in params:
        user += f":{quote(params['password'], safe='')}"
    options = urlencode({"hostaddr": "127.0.0.1", "connect_timeout": 5, "sslmode": "disable",
                         "client_encoding": "utf8"})
    return f"postgresql://{user}@127.0.0.1:{params['port']}/{dbname}?{options}", dbname


def record_fixture_event(path: Path, run_id: str, stage: str, **details) -> None:
    # Record lifecycle metadata only. Never include credentials or request payloads.
    event = {"run_id": run_id, "stage": stage, **details}
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "a", encoding="utf-8") as output:
        info = os.fstat(output.fileno())
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise FixtureError("Fixture lifecycle evidence must remain private (0600).")
        output.write(json.dumps(event, sort_keys=True) + "\n")
        output.flush()
        os.fsync(output.fileno())


def observe_message_posts(app, directory, run_id, conversation_id):
    """Count arrivals at the fixture boundary, even if no response reaches the caller."""
    endpoint = f"/api/v1/messages/conversations/{conversation_id}/messages"
    path = directory / "message-posts.jsonl"
    started = False

    async def observed(scope, receive, send):
        nonlocal started
        if scope["type"] == "http" and scope["method"] == "POST" and scope["path"] == endpoint:
            # The fixture has one event loop. Do not yield between create and append.
            if not started:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
                started = True
            record_fixture_event(path, run_id, "message_post", conversation_id=conversation_id)
        return await app(scope, receive, send)

    return observed


_ACTIVITY_PATH = re.compile(r"^/api/v1/tennis-activities(?:/([^/]+))?/?$")


def _scope_header(scope, name):
    wanted = name.lower().encode("ascii")
    for key, value in scope.get("headers", ()):
        if key.lower() == wanted:
            try:
                return value.decode("ascii")
            except UnicodeDecodeError:
                return None
    return None


def _activity_id_from_response(raw):
    if not raw or len(raw) > 1024 * 1024:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, UnicodeDecodeError):
        return None

    if not isinstance(value, dict):
        return None
    candidate = value.get("tennis_activity_id") or value.get("activity_id")
    return candidate if isinstance(candidate, str) and candidate else None


def observe_activity_requests(app, directory, run_id):
    """Record Activity arrival before dispatch and response metadata after it."""
    path = directory / "activity-arrivals.jsonl"
    started = False
    auth_path = directory / "auth-arrivals.jsonl"
    auth_started = False

    async def observed(scope, receive, send):
        nonlocal started, auth_started
        if scope.get("type") == "http" and scope.get("method") == "POST":
            auth = re.fullmatch(r"/api/v1/auth/(phone-login|logout|refresh)", scope.get("path", ""))
            if auth:
                if not auth_started:
                    os.close(os.open(auth_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
                    auth_started = True
                record_fixture_event(auth_path, run_id, "auth_arrival", operation=auth.group(1))
        match = _ACTIVITY_PATH.fullmatch(scope.get("path", ""))
        method = scope.get("method")
        if scope.get("type") != "http" or method not in {"POST", "DELETE"} or not match:
            return await app(scope, receive, send)
        operation = ("create" if method == "POST" and match.group(1) is None else
                     "delete" if method == "DELETE" and match.group(1) else None)
        if operation is None:
            return await app(scope, receive, send)
        if not started:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
            started = True
        arrival_id = str(uuid.uuid4())
        object_id = match.group(1)
        arrival = {"kind": "activity_arrival", "operation": operation, "method": method,
                   "endpoint": scope.get("path"), "arrival_id": arrival_id,
                   "request_id": _scope_header(scope, "x-request-id"), "activity_id": object_id}
        record_fixture_event(path, run_id, "activity_arrival", **arrival)
        response_status = None
        response_body = bytearray()

        async def capture(message):
            nonlocal response_status
            if message.get("type") == "http.response.start":
                response_status = message.get("status")
            elif message.get("type") == "http.response.body":
                chunk = message.get("body", b"")
                if len(response_body) <= 1024 * 1024:
                    response_body.extend(chunk[: 1024 * 1024 + 1 - len(response_body)])
                if not message.get("more_body", False):
                    # A client can inspect the journal as soon as it receives the final chunk.
                    # This records the response produced by the app, independently of delivery.
                    record_fixture_event(path, run_id, "activity_response", kind="activity_response",
                                         operation=operation, method=method, endpoint=scope["path"],
                                         arrival_id=arrival_id, http_status=response_status,
                                         activity_id=_activity_id_from_response(bytes(response_body)))
            await send(message)

        return await app(scope, receive, capture)

    return observed


def write_private_json(path: Path, value: dict) -> None:
    path = path.expanduser()
    if path.is_symlink():
        raise FixtureError("Refusing to overwrite a symlinked cleanup receipt path.")
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(value, output, sort_keys=True)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


def check_namespace(dsn: str, database: str, schema: str, *, preflight: bool = False) -> None:
    # An independent connection without the application's search_path override.
    with psycopg.connect(dsn) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        identity = connection.execute("SELECT current_database(), to_regnamespace(%s) IS NULL", (schema,)).fetchone()
        current_database = identity[0].decode() if isinstance(identity[0], bytes) else identity[0]
        if (current_database, identity[1]) != (database, True):
            raise FixtureError(f"Could not confirm schema absent: {schema}.")
        if preflight and connection.execute(
            "SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace "
            "AND relkind IN ('r', 'p') LIMIT 1"
        ).fetchone():
            raise FixtureError("The fixture requires a fresh dedicated database with no public tables.")


async def seed_accounts(app, run_id: str, code: str) -> tuple[dict, str]:
    from backend.tests.asgi_request import asgi_request

    async def request(method, path, payload=None, *, headers=None, expected=200):
        response = await asgi_request(app, method, f"/api/v1{path}", payload, headers)
        if response.status != expected:
            request_id = response.headers.get("x-request-id", "unknown")
            raise FixtureError(f"Fixture API {method} {path}: HTTP {response.status}; request_id={request_id}.")
        return response.json_body

    accounts, auth = {}, {}
    # NANP 202-555-0100 through 0199 are reserved fictional numbers.
    numbers = secrets.SystemRandom().sample(range(100), 2)
    for role, number in zip(("A", "B"), numbers):
        phone = f"120255501{number:02d}"
        name = f"Mobile {role} {run_id}"
        login = await request("POST", "/auth/phone-login", {"phone": phone, "code": code})
        auth[role] = {"authorization": f"Bearer {login['access_token']}"}
        profile = await request("PATCH", "/users/me", {"nickname": name}, headers=auth[role])
        accounts[role] = {"phone": phone, "user_id": profile["user"]["user_id"], "nickname": name}

    for actor, target in (("A", "B"), ("B", "A")):
        await request("POST", f"/social/follows/{accounts[target]['user_id']}",
                      {"source": "mobile-e2e"}, headers=auth[actor], expected=201)
    await request("PATCH", "/privacy/settings", {"direct_message_policy": "following"}, headers=auth["B"])
    direct = await request("POST", "/messages/direct-conversations",
                           {"target_user_id": accounts["B"]["user_id"]}, headers=auth["A"], expected=201)
    conversation = direct["conversation"]["conversation_id"]
    for role in ("A", "B"):
        await request("GET", f"/messages/conversations/{conversation}/messages", headers=auth[role])
    return accounts, conversation


def serve(dsn: str, database: str, app_repo: Path, platform: str) -> None:
    from backend.tests.postgres_test_support import open_isolated_database

    if os.environ.get("TENNIS_API_ENV") != "development":
        raise FixtureError("Set TENNIS_API_ENV=development explicitly for this fixture.")
    port, origin = matching_network(app_repo, os.environ.get("TENNIS_APP_NETWORK_CONFIG", ""), platform)
    run_id = secrets.token_hex(6)
    schema = f"test_mobile_{run_id}"
    evidence_root = Path(__file__).resolve().parents[2] / "artifacts/backend/fixture-lifecycle"
    evidence_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if evidence_root.resolve() != evidence_root:
        raise FixtureError("Refusing a symlinked fixture lifecycle directory.")
    run_evidence = evidence_root / run_id
    run_evidence.mkdir(mode=0o700)
    fixture_log = run_evidence / "fixture.log"
    descriptor = os.open(fixture_log, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(descriptor)
    with tempfile.TemporaryDirectory(prefix=f"tennis-mobile-{run_id}-") as tmp, socket.socket() as listener:
        root = Path(tmp)
        os.environ.update(
            TENNIS_DATABASE_URL=dsn,
            TENNIS_LOG_DIR=str(root / "logs"),
            TENNIS_VIDEO_STORAGE_DIR=str(root / "videos"),
            TENNIS_AVATAR_STORAGE_DIR=str(root / "avatars"),
            TENNIS_MESSAGE_MEDIA_STORAGE_DIR=str(root / "messages"),
            TENNIS_EXPORT_STORAGE_DIR=str(root / "exports"),
            TENNIS_EXPORT_STORAGE_PROVIDER="test_file",
            TENNIS_REALTIME_DISPATCHER_PROVIDER="process_local",
            TENNIS_CV_SERVICE_URL="",
            TENNIS_CV_CALLBACK_BASE_URL="",
            TENNIS_COACHING_API_KEY="",
            MESSAGE_PUSH_ENABLED="false",
            MESSAGE_PUSH_FAKE_PROVIDER_ENABLED="false",
            MESSAGE_PUSH_TOKEN_REGISTRATION_ENABLED="false",
        )
        from backend.app.core.config import settings

        if not settings.is_development or (settings.backend_host, settings.backend_port, settings.public_api_base_url) != (
            HOST, port, origin
        ):
            raise FixtureError("Use the development loopback network config in the AutoTest README.md.")
        if not re.fullmatch(r"[0-9]{6}", settings.dev_sms_code):
            raise FixtureError("The development code must match the six-digit input.")
        listener.bind((HOST, port))
        check_namespace(dsn, database, schema, preflight=True)
        cleanup_scope = cleanup_scope_sha256(run_id, schema, database)
        record_fixture_event(fixture_log, run_id, "prepared", platform=platform, schema=schema,
                             database=database, api_origin=origin, cleanup_scope_sha256=cleanup_scope)

        # Exception traces and access logs can contain request payloads or connection details.
        # Keep fixture output to safe stages/statuses; device evidence is captured separately.
        logging.disable(logging.CRITICAL)
        print(f"Preparing run_id={run_id} schema={schema}", flush=True)
        previous_term = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            with open_isolated_database(schema):
                from backend.app.core.database import get_connection

                with get_connection() as connection:
                    actual = connection.execute("SELECT current_database() AS db, current_schema() AS ns").fetchone()
                    actual_db = actual["db"].decode() if isinstance(actual["db"], bytes) else actual["db"]
                    actual_schema = actual["ns"].decode() if isinstance(actual["ns"], bytes) else actual["ns"]
                    if (actual_db, actual_schema) != (database, schema):
                        raise FixtureError("Application pool did not resolve to this run's database and schema.")
                from backend.app.main import app

                accounts, conversation = asyncio.run(seed_accounts(app, run_id, settings.dev_sms_code))
                fixture_path = root / "fixture.json"
                descriptor = os.open(fixture_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                    json.dump({
                        "run_id": run_id, "schema": schema, "database": database,
                        "accounts": accounts, "code": settings.dev_sms_code, "conversation_id": conversation,
                        "platform": platform, "api_origin": origin, "fixture_log": str(fixture_log),
                    }, output)
                record_fixture_event(fixture_log, run_id, "seeded", account_count=2,
                                     conversation_ready=True, database_health="ok",
                                     foreground_message={
                                         "protocol": "fixture_intent_v1", "fixture_log": str(fixture_log),
                                         "sender_user_id": accounts["A"]["user_id"],
                                         "recipient_user_id": accounts["B"]["user_id"],
                                         "conversation_id": conversation,
                                     })
                print(f"Seeded run_id={run_id}; fixture={fixture_path}; port={settings.backend_port}", flush=True)
                # Schema is already initialized. Keep unrelated video/location startup jobs off.
                observed = observe_message_posts(
                    observe_activity_requests(app, run_evidence, run_id), run_evidence, run_id, conversation
                )
                config = uvicorn.Config(observed, lifespan="off", access_log=False, log_level="warning")
                record_fixture_event(fixture_log, run_id, "serving", bind_host=HOST, port=settings.backend_port,
                                     fixture_pid=os.getpid())
                uvicorn.Server(config).run(sockets=[listener])
        finally:
            signal.signal(signal.SIGTERM, previous_term)
            try:
                check_namespace(dsn, database, schema)
            except (FixtureError, psycopg.Error):
                record_fixture_event(fixture_log, run_id, "teardown_unconfirmed", schema=schema)
                raise FixtureError(f"Teardown unconfirmed: run_id={run_id} schema={schema}. See cleanup instructions.") from None
            record_fixture_event(fixture_log, run_id, "teardown_verified", schema=schema)
            print(f"Teardown verified: run_id={run_id} schema={schema} absent", flush=True)


def verify(dsn: str, database: str, fixture_path: Path) -> None:
    with fixture_path.open(encoding="utf-8") as stream:
        if os.fstat(stream.fileno()).st_mode & 0o077:
            raise FixtureError("Fixture file must be private (0600).")
        fixture = json.load(stream)
    run_id, schema = fixture["run_id"], fixture["schema"]
    if not re.fullmatch(r"[0-9a-f]{12}", run_id) or schema != f"test_mobile_{run_id}" or fixture["database"] != database:
        raise FixtureError("Fixture does not match this run and dedicated database.")
    conversation = fixture["conversation_id"]
    sender = fixture["accounts"]["A"]["user_id"]
    recipient = fixture["accounts"]["B"]["user_id"]
    with psycopg.connect(dsn) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        connection.execute("SET LOCAL statement_timeout = '5s'")
        members = connection.execute(sql.SQL(
            "SELECT user_id FROM {} WHERE conversation_id = %s AND status = 'active'"
        ).format(sql.Identifier(schema, "chat_conversation_members")), (conversation,)).fetchall()
        rows = connection.execute(sql.SQL(
            "SELECT message_id, client_message_id, sender_user_id, conversation_id, message_type, status "
            "FROM {} WHERE text_content = %s LIMIT 2"
        ).format(sql.Identifier(schema, "chat_messages")), (f"mobile-e2e-{run_id}",)).fetchall()
    if len(members) != 2 or {row[0] for row in members} != {sender, recipient}:
        raise FixtureError("Active conversation members do not match A/B.")
    if len(rows) != 1:
        raise FixtureError(f"Expected one persisted run message; found {'at least 2' if len(rows) == 2 else '0'}.")
    message_id, client_id, *actual = rows[0]
    if actual != [sender, conversation, "text", "sent"] or not client_id:
        raise FixtureError("Persisted message sender, conversation, type, status or client ID differs.")
    print(json.dumps({"run_id": run_id, "schema": schema, "count": 1,
                      "message_id": message_id, "client_message_id": client_id}))


def check_cleanup(dsn: str, database: str, run_id: str, tmp_root: Path) -> dict:
    if not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise FixtureError("Expected the fixture run ID printed by serve.")
    if not tmp_root.is_absolute() or not tmp_root.is_dir():
        raise FixtureError("Provide the original absolute TMPDIR used by the fixture.")
    schema = f"test_mobile_{run_id}"
    check_namespace(dsn, database, schema)
    # scandir propagates an unreadable directory instead of treating it as empty.
    with os.scandir(tmp_root) as files:
        if any(entry.name.startswith(f"tennis-mobile-{run_id}-") for entry in files):
            raise FixtureError("A temporary directory for this fixture still exists under TMPDIR.")
    lifecycle = Path(__file__).resolve().parents[2] / "artifacts/backend/fixture-lifecycle" / run_id
    log = lifecycle / "fixture.log"
    cleanup_scope = cleanup_scope_sha256(run_id, schema, database)
    if log.is_file():
        if log.is_symlink() or (os.stat(log).st_mode & 0o077):
            raise FixtureError("Fixture lifecycle evidence must remain private (0600).")
        try:
            first = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
        except (OSError, ValueError, IndexError):
            raise FixtureError("Fixture lifecycle preparation evidence is invalid.") from None
        if (first.get("run_id") != run_id or first.get("schema") != schema
                or first.get("database") != database or first.get("stage") != "prepared"):
            raise FixtureError("Fixture lifecycle preparation identity mismatch.")
        if first.get("cleanup_scope_sha256") != cleanup_scope:
            raise FixtureError("Fixture lifecycle cleanup scope mismatch.")
    arrivals = lifecycle / "message-posts.jsonl"
    if arrivals.exists():
        if arrivals.is_symlink() or (os.stat(arrivals).st_mode & 0o077):
            raise FixtureError("Fixture arrival evidence must remain private (0600).")
        raw = arrivals.read_bytes()
    else:
        raw = b""
    activity_arrivals = lifecycle / "activity-arrivals.jsonl"
    activity_raw = b""
    if activity_arrivals.exists():
        if activity_arrivals.is_symlink() or (os.stat(activity_arrivals).st_mode & 0o077):
            raise FixtureError("Fixture Activity arrival evidence must remain private (0600).")
        activity_raw = activity_arrivals.read_bytes()
    activity_events = []
    for line in activity_raw.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            raise FixtureError("Fixture Activity arrival evidence is invalid.") from None
        if not isinstance(event, dict) or event.get("run_id") != run_id:
            raise FixtureError("Fixture Activity arrival identity mismatch.")
        activity_events.append(event)
    activity_requests = [event for event in activity_events if event.get("stage") == "activity_arrival"]
    activity_responses = [event for event in activity_events if event.get("stage") == "activity_response"]
    activity_create = sum(event.get("operation") == "create" for event in activity_requests)
    activity_delete = sum(event.get("operation") == "delete" for event in activity_requests)
    return {"run_id": run_id, "schema": schema, "schema_absent": True,
            "fixture_files_absent": True, "cleanup_scope_sha256": cleanup_scope,
            "message_post_count": len(raw.splitlines()),
            "message_posts_sha256": hashlib.sha256(raw).hexdigest(),
            "activity_arrival_count": len(activity_requests),
            "activity_create_count": activity_create,
            "activity_delete_count": activity_delete,
            "activity_response_count": len(activity_responses),
            "activity_arrivals_sha256": hashlib.sha256(activity_raw).hexdigest()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path, help="Product checkout supplying backend/ and shared/")
    subcommands = parser.add_subparsers(dest="action", required=True)
    subcommands.add_parser("serve").add_argument("--platform", choices=PLATFORMS, default="android")
    subcommands.add_parser("verify").add_argument("fixture", type=Path)
    cleanup = subcommands.add_parser("check-cleanup", help="Read back schema and directory absence")
    cleanup.add_argument("run_id")
    cleanup.add_argument("--tmp-root", type=Path, required=True, help="Original absolute TMPDIR used by serve")
    cleanup.add_argument("--output", type=Path,
                         help="Write a mode-0600 cleanup receipt under this run's artifacts directory")
    args = parser.parse_args()
    try:
        app_repo = args.app_repo.expanduser().resolve()
        if not (app_repo / "backend/tests/postgres_test_support.py").is_file():
            raise FixtureError("--app-repo must point to the tennis product checkout.")
        sys.path.insert(0, str(app_repo))
        dsn, database = local_database()
        if args.action == "serve":
            serve(dsn, database, app_repo, args.platform)
        elif args.action == "verify":
            verify(dsn, database, args.fixture)
        else:
            receipt = check_cleanup(dsn, database, args.run_id, args.tmp_root)
            if args.output is not None:
                write_private_json(args.output, receipt)
            print(json.dumps(receipt))
    except KeyboardInterrupt:
        return 130
    except (FixtureError, NetworkError) as error:
        print(f"Mobile fixture: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Mobile fixture failed ({type(error).__name__}); check the local DB, loopback config and port.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
