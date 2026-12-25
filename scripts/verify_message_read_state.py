"""Observe the recipient of one isolated iOS message without marking it read."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import time

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "adapters/tennis_backend"))
from mobile_message_fixture import FixtureError, local_database
from scripts.send_foreground_fixture_message import SendError, read_fixture, validate_fixture, write_receipt
from scripts.verify_foreground_fixture_message import VerifyError, classify_rows


EXPECTED_STATE = {
    "baseline": "baseline",
    "unread": "unread",
    "read": "read",
    "returned": "read",
    "reentered": "read",
}
STAGES = tuple(EXPECTED_STATE)
IDENTITY = ("run_id", "schema", "database", "conversation_id", "sender_user_id", "recipient_user_id")


def _snapshot(dsn: str, fixture: dict, expected_message_id: str | None) -> dict:
    schema = fixture["schema"]
    run_id = fixture["run_id"]
    conversation_id = fixture["conversation_id"]
    sender_id = fixture["accounts"]["A"]["user_id"]
    recipient_id = fixture["accounts"]["B"]["user_id"]
    # One consistent snapshot per poll. A later poll must see newly committed UI reads.
    with psycopg.connect(dsn) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        connection.execute("SET LOCAL statement_timeout = '5s'")
        conversation = connection.execute(sql.SQL(
            "SELECT current_database(), last_message_id, last_message_seq FROM {} "
            "WHERE conversation_id = %s AND conversation_type = 'direct' AND status = 'active' AND deleted_at IS NULL"
        ).format(sql.Identifier(schema, "chat_conversations")), (conversation_id,)).fetchone()
        members = connection.execute(sql.SQL(
            "SELECT user_id, unread_count, last_read_message_id, last_read_message_seq FROM {} "
            "WHERE conversation_id = %s AND status = 'active' AND deleted_at IS NULL AND archived_at IS NULL"
        ).format(sql.Identifier(schema, "chat_conversation_members")), (conversation_id,)).fetchall()
        # Include unrelated messages in this empty-at-start chat and soft-deleted duplicates.
        rows = connection.execute(sql.SQL(
            "SELECT message_id, client_message_id, sender_user_id, conversation_id, message_type, status, "
            "text_content, deleted_at, message_seq FROM {} "
            "WHERE conversation_id = %s OR client_message_id = %s OR text_content = %s LIMIT 2"
        ).format(sql.Identifier(schema, "chat_messages")),
            (conversation_id, f"autotest-ios-foreground-{run_id}", f"ios-foreground-{run_id}")).fetchall()

    pointers = {member[0]: member[1:] for member in members}
    if len(members) != 2 or set(pointers) != {sender_id, recipient_id}:
        raise VerifyError("conversation_membership_mismatch")
    if rows:
        classify_rows(fixture, list(pointers), [row[:8] for row in rows], expected_message_id=expected_message_id)
        message_id, client_id, _, _, _, status, content, deleted_at, seq = rows[0]
    else:
        message_id = client_id = status = content = deleted_at = seq = None
    last_seq = seq if rows else 0
    if conversation != (fixture["database"], message_id, last_seq) or pointers[sender_id] != (0, message_id, last_seq):
        raise VerifyError("conversation_or_sender_pointer_mismatch")
    unread_count, last_read_id, last_read_seq = pointers[recipient_id]
    return {
        "run_id": run_id, "schema": schema, "database": fixture["database"],
        "conversation_id": conversation_id, "sender_user_id": sender_id, "recipient_user_id": recipient_id,
        "database_transaction": "read_only", "sampled_at_ns": time.time_ns(),
        "count": len(rows), "message_id": message_id, "message_seq": seq, "client_message_id": client_id,
        "message_status": status, "text_content": content, "deleted_at": deleted_at,
        "unread_count": unread_count, "last_read_message_id": last_read_id, "last_read_message_seq": last_read_seq,
    }


def _state(receipt: dict) -> str:
    """Use identical pointer and message invariants for live and offline checks."""
    for key in ("count", "unread_count", "last_read_message_seq"):
        if type(receipt.get(key)) is not int:
            raise VerifyError("read_counter_invalid")
    fields = ("message_id", "message_seq", "client_message_id", "message_status", "text_content", "deleted_at")
    if any(key not in receipt for key in (*fields, "last_read_message_id")):
        raise VerifyError("read_fields_missing")
    pointer = (receipt["unread_count"], receipt["last_read_message_id"], receipt["last_read_message_seq"])
    if receipt["count"] == 0:
        if pointer != (0, None, 0) or any(receipt[key] is not None for key in fields):
            raise VerifyError("baseline_not_empty")
        return "baseline"
    message_id, seq = receipt["message_id"], receipt["message_seq"]
    if (receipt["count"] != 1 or not isinstance(message_id, str) or not message_id.strip()
            or type(seq) is not int or seq <= 0 or receipt["deleted_at"] is not None
            or receipt["client_message_id"] != f"autotest-ios-foreground-{receipt['run_id']}"
            or receipt["text_content"] != f"ios-foreground-{receipt['run_id']}" or receipt["message_status"] != "sent"):
        raise VerifyError("read_message_mismatch")
    if pointer == (1, None, 0):
        return "unread"
    if pointer == (0, message_id, seq):
        return "read"
    raise VerifyError("recipient_read_pointer_mismatch")


def validate_history(receipts: list[dict]) -> None:
    """Recheck ordered database receipts after cleanup, without opening the fixture."""
    if not isinstance(receipts, (list, tuple)) or len(receipts) != len(STAGES):
        raise VerifyError("read_history_incomplete")
    previous_time = 0
    for stage, receipt in zip(STAGES, receipts):
        if (not isinstance(receipt, dict) or receipt.get("stage") != stage or receipt.get("status") != "passed"
                or receipt.get("database_transaction") != "read_only"
                or type(receipt.get("attempts")) is not int or receipt["attempts"] < 1
                or type(receipt.get("sampled_at_ns")) is not int or receipt["sampled_at_ns"] <= previous_time):
            raise VerifyError("read_history_stage_invalid")
        previous_time = receipt["sampled_at_ns"]
        if (any(not isinstance(receipt.get(k), str) or not receipt[k] or receipt[k] != receipts[0][k] for k in IDENTITY)
                or not re.fullmatch(r"[0-9a-f]{12}", receipt["run_id"])
                or receipt["schema"] != f"test_mobile_{receipt['run_id']}"
                or receipt["recipient_user_id"] == receipt["sender_user_id"]):
            raise VerifyError("read_history_identity_mismatch")
        if _state(receipt) != EXPECTED_STATE[stage]:
            raise VerifyError("read_history_state_mismatch")
        if stage != "baseline" and any(receipt[k] != receipts[1][k] for k in ("message_id", "message_seq")):
            raise VerifyError("read_history_message_mismatch")


def verify(fixture_path: Path, stage: str, *, expected_message_id: str | None = None, timeout: float = 10) -> dict:
    if stage not in STAGES or not math.isfinite(timeout) or timeout < 0:
        raise VerifyError("read_stage_or_timeout_invalid")
    if stage == "baseline":
        if expected_message_id is not None:
            raise VerifyError("baseline_message_id_unexpected")
    elif not isinstance(expected_message_id, str) or not expected_message_id.strip():
        raise VerifyError("message_id_required")
    fixture = read_fixture(fixture_path)
    validate_fixture(fixture)
    dsn, database = local_database()
    if fixture.get("database") != database:
        raise VerifyError("fixture_database_mismatch")
    attempts = 0
    deadline = time.monotonic() + timeout
    while attempts == 0 or time.monotonic() < deadline:
        attempts += 1
        receipt = _snapshot(dsn, fixture, expected_message_id)
        observed = _state(receipt)
        if observed == EXPECTED_STATE[stage]:
            return dict(receipt, stage=stage, attempts=attempts, status="passed")
        # Only the immediately preceding state may still be awaiting a commit.
        if (stage, observed) not in (("unread", "baseline"), ("read", "unread")):
            raise VerifyError(f"unexpected_{observed}_at_{stage}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.25, remaining))
    raise VerifyError(f"timeout_waiting_for_{stage}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--message-id", help="API message ID, required after the empty baseline")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        receipt = verify(args.fixture, args.stage, expected_message_id=args.message_id, timeout=args.timeout)
    except (FixtureError, SendError, VerifyError, OSError, ValueError, psycopg.Error) as error:
        reason = str(error) if isinstance(error, VerifyError) else type(error).__name__
        receipt = {"stage": args.stage, "status": "failed", "error": reason}
    try:
        write_receipt(args.output, receipt)
    except (OSError, SendError) as error:
        print(f"Read-state receipt failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    summary = ("stage", "status", "unread_count", "attempts", "error")
    print(json.dumps({key: receipt[key] for key in summary if key in receipt}))
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
