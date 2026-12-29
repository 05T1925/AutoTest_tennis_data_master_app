"""Select single-iOS checks and inspect recovery options without executing any action."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.artifact_hash import sha256_path
from scripts.device_lock import validate as validate_device
from scripts.inspect_single_run import ACTIVITY, FOREGROUND, UNREAD, _read, inspect_run


DISPATCH = "message.dispatch"
RUNNER = "scripts/run_ios_expo_go_fixture_flow.py"
CHAT = "app/app/chat/[id].tsx"
SERVICE = "backend/app/messages/service.py"
RECOVERY_SOURCES = ["scripts/artifact_index.py", "scripts/process_recovery.py", "scripts/recovery_message_adapter.py",
                    "scripts/recovery_message_evidence.py", "scripts/run_recovery_message.py"]
UI = ["device-bound JUnit", "hierarchy and screenshot at each checkpoint", "Metro bundle and source hashes"]
MESSAGE = ["fixture identity", "canonical intent", "HTTP result", "by-client-id", "one live DB row", "cleanup"]
FEATURES = {
    "message.recovery": {
        "sources": [*RECOVERY_SOURCES, "tests/test_artifact_index.py", "tests/test_process_recovery.py",
                    "tests/test_recovery_message_adapter.py", "tests/recovery/*.py", "tests/recovery_message/*.py"],
        "scope": "offline",
        "preconditions": ["isolated temporary files and synthetic UI, API and cleanup inputs"],
        "expected": "Recovery preserves the original outcome, checks stage evidence and never replays a write.",
        "required": ["worker exit codes", "stage journal", "POST counts", "index and recovery verdicts"],
        "supporting": ["two-round scenario comparison", "read-only review of available archived experiments"],
    },
    DISPATCH: {
        "sources": [*RECOVERY_SOURCES, "scripts/send_foreground_fixture_message.py",
                    "adapters/tennis_backend/mobile_message_fixture.py", "scripts/verify_foreground_fixture_message.py",
                    "tests/test_foreground_message_sender.py", "tests/test_fixture_arrivals.py", SERVICE],
        "scope": "backend",
        "preconditions": ["two-process substitute with independent POST counter", "fresh isolated A/B fixture"],
        "expected": "At most one message POST across paths and restarts. Recovery only reads the original ID.",
        "required": ["receiver POST count", "crash and lost response cases", *MESSAGE],
        "supporting": ["subprocess exit codes"],
    },
    ACTIVITY: {
        "sources": [RUNNER, "scripts/activity_delete.py", "scripts/verify_activity_state.py",
                    "scripts/activity_recovery_adapter.py", "scripts/activity_recovery_evidence.py",
                    "scripts/activity_recovery_supervisor.py",
                    "adapters/tennis_backend/mobile_message_fixture.py",
                    "adapters/tennis_backend/probe_activity_api.py", "maestro/ios-activity-*.yaml",
                    "maestro/ios-expo-go-readiness-bootstrap.yaml", "maestro/ios-expo-go-readiness-profile.yaml",
                    "maestro/ios-expo-go-readiness-home.yaml",
                    "README.md", "PROJECT_ARCHITECTURE.md",
                    "app/app/(tabs)/profile.tsx", "app/app/create-activity.tsx",
                    "tests/test_activity_recovery_adapter.py", "tests/test_activity_recovery_supervisor.py",
                    "tests/test_activity_recovery_timeout.py", "tests/test_fixture_arrivals.py",
                    "tests/test_activity_delete.py", "scripts/activity_guest.py", "tests/test_activity_guest.py",
                    "scripts/expo_go_readiness.py", "tests/test_expo_go_readiness.py",
                    "tests/test_ios_expo_go_fixture_flow.py"],
        "scope": "ios",
        "preconditions": ["same-run save receipt, owner and activity ID", "我的 → internal 训练 tab, reject bottom tab"],
        "expected": "One unique row and matching dialog. Detail 404, list count zero and same ID soft-deleted.",
        "required": [*UI, "save receipt", "row testID", "dialog", "delete intent", "API", "read-only DB", "cleanup"],
        "supporting": ["prior failed prompts and their recovery links"],
    },
    "activity.recovery": {
        "sources": ["scripts/activity_recovery_adapter.py", "scripts/activity_recovery_evidence.py",
                    "scripts/activity_recovery_supervisor.py",
                    "tests/test_activity_recovery_adapter.py", "tests/test_activity_recovery_supervisor.py",
                    "tests/test_activity_recovery_timeout.py", "tests/test_fixture_arrivals.py",
                    "adapters/tennis_backend/mobile_message_fixture.py"],
        "scope": "offline",
        "preconditions": ["private Activity archive", "immutable save/delete intents and arrival snapshot"],
        "expected": "Recovery binds one create and one delete to the same Activity ID and never replays either write.",
        "required": ["save intent", "delete intent", "create/delete arrival counts", "original UI/API/DB receipts",
                     "read-only lookup", "independent cleanup", "barrier exit code"],
        "supporting": ["duplicate DELETE counterexample", "response-lost recovery", "two-round receipt comparison"],
    },
    FOREGROUND: {
        "sources": [*RECOVERY_SOURCES, RUNNER, CHAT, "maestro/ios-message-b-ready.yaml",
                    "maestro/ios-message-list-ready.yaml", "maestro/message/b-receive.yaml"],
        "scope": "ios",
        "preconditions": ["fresh isolated A/B fixture", "B already in the empty target chat before A sends"],
        "expected": "B receives the exact run-scoped body once in the open conversation.",
        "required": [*UI, *MESSAGE, "b-chat-ready.png", "b-chat-received.png"],
        "supporting": ["pre-refresh screenshot"],
    },
    UNREAD: {
        "sources": [RUNNER, CHAT, SERVICE, "app/app/(tabs)/messages.tsx", "scripts/verify_message_read_state.py",
                    "maestro/ios-message-list-*.yaml", "maestro/ios-message-chat-*.yaml"],
        "scope": "ios",
        "preconditions": ["fresh isolated A/B fixture", "B on message list with target chat closed and empty"],
        "expected": "Unread 0 → 1 → 0. Body once on entry and re-entry. Read ID and sequence stay at the same message.",
        "required": [*UI, *MESSAGE, "five read snapshots", "row badge or explicit unobserved gap"],
        "supporting": ["sender view of peer read sequence"],
    },
    "agent.journal": {
        "sources": ["scripts/agent_cli_step.py", "maestro/ios-agent-journal-prepare.yaml", "maestro/ios-guest-create-cancel.yaml"],
        "scope": "guest",
        "preconditions": ["dedicated guest session", "three fresh candidates per goal", "same build for fixed CLI"],
        "expected": "Practice, match and lesson reach their own login gate, cancel and restore all candidates.",
        "required": ["live observation and decision IDs", "dispatch counts", "restored tree", "fixed CLI JUnit"],
        "supporting": ["offline refusal cases"],
    },
    "archive.inspect": {
        "sources": ["scripts/run_manifest.py", "scripts/inspect_single_run.py", "scripts/single_plan.py",
                    "scripts/run_single_experiment.py", "tests/test_single_plan.py", "tests/test_inspect_single_run.py"],
        "scope": "offline",
        "preconditions": ["private archive and unambiguous run ID"],
        "expected": "Recheck Activity and foreground archives with original failures, recovery and independent cleanup.",
        "required": ["manifest", "original receipts", "JUnit", "UI evidence", "cleanup"],
        "supporting": ["observed-only digests for legacy files"],
    },
}


def _inventory(path, device):
    if path is None:
        return "unobserved"
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
            return "invalid"
        groups = json.loads(path.read_bytes())["devices"]
        booted = [row for rows in groups.values() for row in rows if row["state"] == "Booted"]
        if len(booted) != 1:
            return "single_booted_required"
        observed = validate_device("ios", booted[0]["udid"])
        if booted[0].get("isAvailable", True) is not True:
            return "unavailable"
        if not device:
            return "unbound"
        return "snapshot_match" if observed == validate_device("ios", device) else "changed"
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return "invalid"


def doctor(*, inventory=None, device=None):
    """Check only executable presence, environment availability and an optional saved inventory."""
    snapshot = _inventory(inventory, device)
    tools = {name: bool(shutil.which(name)) for name in ("xcrun", "node", "java", "maestro")}
    maestro = Path(os.environ.get("MAESTRO_BIN", ""))
    network = Path(os.environ.get("TENNIS_APP_NETWORK_CONFIG", ""))
    tools["MAESTRO_BIN"] = maestro.is_file() and os.access(maestro, os.X_OK)
    tools["network_config"] = network.is_absolute() and network.is_file()
    simulator = [name for name, present in tools.items() if not present and name != "maestro"]
    if snapshot != "snapshot_match":
        simulator.append("inventory:" + snapshot)
    backend = [] if os.environ.get("TENNIS_MOBILE_TEST_DSN") else ["dedicated test DSN"]
    return {"inventory": snapshot, "tools": tools,
            "gaps": {"offline": [], "backend": backend, "guest": simulator, "ios": backend + simulator},
            "live_checks": ["tool versions", "fixture and API", "exclusive lock and single Booted identity",
                            "Expo Go, SDK and Metro bundle", "fresh hierarchy and current session"]}


def plan(changed, *, inventory=None, device=None):
    checks = doctor(inventory=inventory, device=device)
    direct, prerequisites, blocked = {}, {}, {}
    paths = {Path(path).as_posix() for path in changed}
    remaining = paths.copy()
    for task, entry in FEATURES.items():
        matches = sorted(path for path in paths if any(
            path == source or ("*" in source and Path(path).match(source)) for source in entry["sources"]))
        if not matches:
            continue
        remaining.difference_update(matches)
        direct[task] = {"changed": matches, **{k: entry[k] for k in ("expected", "required", "supporting")}}
        prerequisites[task] = entry["preconditions"]
        gaps = checks["gaps"][entry["scope"]]
        if gaps:
            blocked[task] = gaps
    return {"execution": "not_run", "direct": direct, "prerequisites": prerequisites,
            "blocked": blocked, "unmapped": sorted(remaining), "live_checks": checks["live_checks"]}


def _source_changes(report):
    """Bind the second manifest read to the inspected bytes, then compare only local repository sources."""
    result = {"status": "unverified", "checked": 0, "changed": [], "unavailable": 0}
    try:
        data = _read(Path(report["manifest_path"]), 2 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != report["files"]["manifest.json"]["sha256"]:
            return result
        manifest = json.loads(data)
        groups = [("run", manifest.get("source_hashes", {})),
                  ("confirmation", manifest.get("confirmation_source_hashes", {}))]
        groups.extend((f"stage-{i}", stage.get("source_hashes", {}))
                      for i, stage in enumerate(manifest.get("stages", []), 1))
        roots = ("scripts", "adapters/tennis_backend", "maestro", "maestro/message")
        for label, hashes in groups:
            for name, digest in hashes.items():
                path = Path(name)
                candidates = [ROOT / folder / path.name for folder in roots
                              if name == path.name or folder == str(path.parent)]
                files = [p for p in candidates if p.suffix in {".py", ".yaml", ".cjs", ".sh"}
                         and p.resolve() == p and p.is_file()]
                if len(files) != 1 or not re.fullmatch(r"[a-f0-9]{64}", digest):
                    result["unavailable"] += 1
                    continue
                result["checked"] += 1
                if sha256_path(files[0]) != digest:
                    result["changed"].append(f"{label}:{files[0].relative_to(ROOT)}")
        if result["checked"] and not result["unavailable"]:
            result["status"] = "changed" if result["changed"] else "match"
    except (KeyError, AttributeError, OSError, TypeError, ValueError, RuntimeError):
        pass
    return result


def resume(run_id, *, root=None, manifest_path=None, inventory=None, device=None, build_id=None):
    report = inspect_run(run_id, root=root, manifest_path=manifest_path)
    recorded = report.get("device")
    current = _inventory(inventory, recorded)
    if device and recorded and validate_device("ios", device) != validate_device("ios", recorded):
        current = "changed"
    build = "unobserved"
    if build_id and report.get("build_id"):
        build = "match" if build_id == report["build_id"] else "changed"
    summary = {k: v for k, v in report.items() if k not in {"status", "files", "device", "build_id"}}
    summary["evidence"] = {kind: sum(item.get("integrity") == kind for item in report["files"].values())
                           for kind in ("verified", "observed_only")}
    return {**summary, "archive_status": report["status"], "sources": _source_changes(report),
            "device": current, "build": build, "replay_allowed": False,
            "next_action": "archive_only" if report["status"] == "passed" else "read_only_recovery"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("feature-map", help="List goals, source paths and evidence requirements")
    for name in ("doctor", "plan", "resume"):
        command = commands.add_parser(name)
        command.add_argument("--inventory", type=Path, help="Existing local simctl list devices JSON")
        command.add_argument("--device", help="Expected Simulator UDID")
        if name == "plan":
            command.add_argument("--changed", action="extend", nargs="+", required=True, help="Repository-relative paths")
        if name == "resume":
            command.add_argument("run_id")
            command.add_argument("--root", type=Path)
            command.add_argument("--manifest", type=Path, dest="manifest_path")
            command.add_argument("--build-id", help="Current Metro bundle SHA-256")
    args = vars(parser.parse_args())
    name = args.pop("command")
    if args.get("device"):
        try:
            validate_device("ios", args["device"])
        except ValueError:
            parser.error("Expected an iOS Simulator UDID")
    if args.get("build_id") and not re.fullmatch(r"[a-f0-9]{64}", args["build_id"]):
        parser.error("Expected a lowercase bundle SHA-256 digest")
    result = FEATURES if name == "feature-map" else {"doctor": doctor, "plan": plan, "resume": resume}[name](**args)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(name == "resume" and result["archive_status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
