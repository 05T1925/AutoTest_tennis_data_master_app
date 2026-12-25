"""Verify one run-scoped Activity state using a read-only PostgreSQL transaction."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "adapters/tennis_backend"))
from mobile_message_fixture import FixtureError, local_database
from probe_activity_api import ProbeFailure, verify_fixture_state


def require_same_activity(receipt, activity_id):
    if receipt.get("status") == "activity_soft_deleted" and not activity_id:
        raise ProbeFailure("original_activity_id_required")
    if activity_id is not None and receipt["activity_id"] != activity_id:
        raise ProbeFailure("activity_id_mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--title", required=True)
    parser.add_argument("--activity-id", help="Require the same object ID observed before deletion")
    parser.add_argument("--expect", choices=("activity_exists_private", "activity_soft_deleted"), required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        dsn, database = local_database()
        with args.fixture.expanduser().resolve().open(encoding="utf-8") as stream:
            if os.fstat(stream.fileno()).st_mode & 0o077:
                raise FixtureError("Fixture credentials must remain private.")
            fixture = json.load(stream)
        receipt = verify_fixture_state(dsn, database, fixture, args.title, args.expect)
        require_same_activity(receipt, args.activity_id)
        print(json.dumps(receipt, ensure_ascii=False))
        return 0
    except (FixtureError, ProbeFailure, OSError, ValueError, KeyError) as error:
        print(f"Activity read-only verifier failed: {type(error).__name__} ({error})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
