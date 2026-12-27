"""Independently verify one foreground message in the current read-only fixture schema."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "adapters/tennis_backend"))
from mobile_message_fixture import FixtureError, local_database, write_private_json
from scripts.send_foreground_fixture_message import SendError, read_fixture, validate_fixture


class VerifyError(RuntimeError):
    pass


def classify_rows(fixture: dict, members: list[str], rows: list[tuple], *, expected_message_id: str | None = None) -> dict:
    _, run_id, conversation_id, sender_id = validate_fixture(fixture)
    recipient_id = fixture["accounts"]["B"]["user_id"]
    expected_text = f"ios-foreground-{run_id}"
    expected_client_id = f"autotest-ios-foreground-{run_id}"
    if set(members) != {sender_id, recipient_id} or len(members) != 2:
        raise VerifyError("conversation_membership_mismatch")
    if len(rows) != 1:
        raise VerifyError("message_absent" if not rows else "duplicate_messages")
    if len(rows[0]) != 8:
        raise VerifyError("message_fields_missing")
    message_id, client_id, actual_sender, actual_conversation, message_type, status, content, deleted_at = rows[0]
    if expected_message_id is not None and message_id != expected_message_id:
        raise VerifyError("message_id_mismatch")
    if (not isinstance(message_id, str) or not message_id.strip() or deleted_at is not None
            or client_id != expected_client_id or actual_sender != sender_id
            or actual_conversation != conversation_id or message_type != "text"
            or status != "sent" or content != expected_text):
        raise VerifyError("message_identity_or_content_mismatch")
    return {
        "run_id": run_id,
        "schema": fixture["schema"],
        "count": 1,
        "message_id": message_id,
        "deleted_at": deleted_at,
        "message_id_checked": expected_message_id is not None,
        "client_message_id": client_id,
        "sender_user_id": sender_id,
        "conversation_id": conversation_id,
        "text_content": expected_text,
        "status": "message_present_once",
        "database_transaction": "read_only",
    }


def verify(fixture_path: Path, *, expected_message_id: str | None = None, on_read=None) -> dict:
    fixture = read_fixture(fixture_path)
    dsn, database = local_database()
    if fixture.get("database") != database:
        raise VerifyError("fixture_database_mismatch")
    _, run_id, conversation_id, _ = validate_fixture(fixture)
    schema = fixture["schema"]
    expected_client_id = f"autotest-ios-foreground-{run_id}"
    with psycopg.connect(dsn) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        connection.execute("SET LOCAL statement_timeout = '5s'")
        members = [row[0] for row in connection.execute(sql.SQL(
            "SELECT user_id FROM {} WHERE conversation_id = %s AND status = 'active' AND deleted_at IS NULL"
        ).format(sql.Identifier(schema, "chat_conversation_members")), (conversation_id,)).fetchall()]
        if on_read is not None:
            on_read()
        # Include soft-deleted rows so a second write cannot hide behind a deletion.
        rows = connection.execute(sql.SQL(
            "SELECT message_id, client_message_id, sender_user_id, conversation_id, message_type, status, text_content, deleted_at "
            "FROM {} WHERE client_message_id = %s LIMIT 2"
        ).format(sql.Identifier(schema, "chat_messages")), (expected_client_id,)).fetchall()
    return classify_rows(fixture, members, rows, expected_message_id=expected_message_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--message-id", help="Require the message ID observed in the API receipt")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        receipt = verify(args.fixture, expected_message_id=args.message_id)
        write_private_json(args.output, receipt)
    except (FixtureError, SendError, VerifyError, OSError, ValueError, psycopg.Error) as error:
        print(f"Foreground message verifier failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(json.dumps({key: receipt[key] for key in ("run_id", "count", "status")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
