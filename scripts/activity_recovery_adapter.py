"""Inspect or append a read-only recovery receipt for an Activity archive."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.activity_recovery_evidence import (
    ActivityRecoveryError, inspect_activity_recovery, recover_activity,
)
from scripts.artifact_index import local_root, parse_json, read_local


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("inspect", "recover"))
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--lookup-receipt", help="Run-local read-only Activity lookup receipt")
    parser.add_argument("--cleanup-observation", help="Run-local independent cleanup receipt")
    args = parser.parse_args()
    try:
        lookup = None
        if args.lookup_receipt:
            root = local_root(args.run_dir)
            lookup = parse_json(read_local(root, args.lookup_receipt))
        if args.command == "inspect":
            report = inspect_activity_recovery(args.run_dir, lookup=lookup,
                                               cleanup_observation=args.cleanup_observation)
        else:
            report = recover_activity(args.run_dir, lookup=lookup,
                                      cleanup_observation=args.cleanup_observation)
    except (ActivityRecoveryError, OSError, ValueError, TypeError, KeyError) as error:
        report = {"status": "manual_review_required", "replay_allowed": False,
                  "errors": [str(error)], "exit_code": 1}
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return int(report.get("status") != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
