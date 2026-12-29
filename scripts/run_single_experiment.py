"""Persist single-Simulator attempt boundaries and collect their evidence without replaying actions."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.artifact_hash import sha256_path
from scripts.device_lock import validate as validate_device
from scripts.inspect_single_run import (
    ACTIVITY, ACTIVITY_STAGES, FOREGROUND, MESSAGE_STAGES, UNREAD, UNREAD_STAGES,
    _match, _read, inspect_run, verify_activity_preparation,
)
from scripts.run_manifest import ManifestError, add_evidence, create_run_manifest, require, validate_junit_case
from scripts.send_foreground_fixture_message import (
    SendError, fixture_lifecycle_directory, validate_fixture, write_receipt,
)

STAGES = {ACTIVITY: ACTIVITY_STAGES, FOREGROUND: MESSAGE_STAGES, UNREAD: UNREAD_STAGES}
READ_POINTS = ("baseline", "unread", "read", "returned", "reentered")
MARKERS = {
    "message-foreground-intent.json": "intent.json",
    "message-foreground-dispatch.json": "dispatch.json",
    "activity-save-intent.json": "save-intent.json",
    "activity-delete-intent.json": "delete-intent.json",
}
ROOT_RECEIPTS = {
    "intent.json": "intent", "dispatch.json": "dispatch", "send.json": "api", "recovery.json": "recovery",
    "database.json": "verify", "save-intent.json": "save_intent", "delete-intent.json": "delete_intent",
    "save-binding.json": "save_binding",
    "verified-by-id.json": "verify", "cleanup.json": "cleanup",
    "guest-handoff.json": "guest_handoff",
    "guest-handoff-state.json": "guest_handoff_state",
}


def _flow(stage):
    return "maestro/message/b-receive.yaml" if stage == "message-b-receive" else f"maestro/ios-{stage}.yaml"


def _sources(task, stage=None):
    paths = ["scripts/run_ios_expo_go_fixture_flow.py", "scripts/run_single_experiment.py",
             "scripts/agent_cli_step.py", "scripts/run_manifest.py", "scripts/ios-target.cjs",
             "adapters/tennis_backend/mobile_message_fixture.py", "scripts/inspect_single_run.py"]
    if task == ACTIVITY:
        paths += ["scripts/activity_delete.py", "scripts/verify_activity_state.py",
                  "scripts/activity_recovery_adapter.py", "scripts/activity_recovery_evidence.py",
                  "scripts/activity_recovery_supervisor.py",
                  "adapters/tennis_backend/probe_activity_api.py", _flow("activity-confirm-delete")]
    else:
        paths += ["scripts/send_foreground_fixture_message.py", "scripts/verify_foreground_fixture_message.py"]
        if task == FOREGROUND:
            paths.append(_flow("message-list-ready"))
        if task == UNREAD:
            paths.append("scripts/verify_message_read_state.py")
    paths.extend(_flow(name) for name in ([stage] if stage else STAGES[task]))
    return {name: sha256_path(ROOT / name) for name in paths}


def _private_folder(path):
    path = Path(path).expanduser().absolute()
    require(path.resolve() == path and ".." not in path.parts, "Unexpected directory link.")
    info = path.stat()
    require(path.is_dir() and info.st_uid == os.getuid() and not info.st_mode & 0o077, "Private directory required.")
    return path


def _replace(path, content):
    """Publish a complete snapshot including fsync of the changed directory entry."""
    require(path.resolve() == path, "Symlinked snapshot rejected.")
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


class RunRecorder:
    """A recording session is anchored in the private lifecycle directory of one fixture."""

    @classmethod
    def start(cls, run_dir, *, task, fixture, device, alias, metro, product_commit, autotest_commit,
              request_id=None, reused_save=None, simulator=None):
        require(task in STAGES, "Unsupported experiment.")
        origin, run_id, conversation, _ = validate_fixture(fixture)
        lifecycle = fixture_lifecycle_directory(fixture)
        device = validate_device("ios", device)
        run_dir = Path(run_dir).expanduser().absolute()
        require(run_dir.resolve() == run_dir, "Unexpected artifact path.")
        run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        _private_folder(run_dir)
        require(not (run_dir / "manifest.json").exists() and not (run_dir / "cleanup.json").exists(),
                "Use the existing run in read-only mode.")
        for name in MARKERS:
            marker = lifecycle / name
            if task == ACTIVITY and name == "activity-save-intent.json" and reused_save:
                continue
            require(not marker.exists() and not marker.is_symlink(), "Prior business intent requires read-only recovery.")
        safe_fixture = {key: fixture[key] for key in ("run_id", "schema", "database", "api_origin", "fixture_log")}
        safe_fixture.update(conversation_id=conversation, accounts={role: fixture["accounts"][role]["user_id"] for role in "AB"})
        role = "A" if task == ACTIVITY else "B"
        identity = {"run_id": run_id, "device": device, "alias": alias, "app_id": "host.exp.Exponent",
                    "api_origin": origin, "metro": metro, "conversation_id": conversation}
        if simulator:
            identity["simulator"] = simulator
        manifest = create_run_manifest(request_id=request_id or str(uuid4()), run_id=run_id, platform="ios", task=task,
            app_id=identity["app_id"], api_origin=origin, product_commit=product_commit, autotest_commit=autotest_commit,
            build_id=metro["bundle_sha256"], build_source="local:expo-go", fixture=safe_fixture,
            devices={role: identity}, flow_revision="working-tree", owner="fixed_cli")
        manifest.update(single_run_version=2, status="running", metro=metro, source_hashes=_sources(task), stages=[])
        manifest["evidence"].update(files={}, fixture_log="fixture.log")
        if task == ACTIVITY:
            manifest["activity_recovery"] = {
                "version": 1,
                "replay_allowed": False,
                "expected_business_writes": 2 if not reused_save else 1,
                "title": f"AutoTest private practice {run_id}",
                "owner_user_id": fixture["accounts"]["A"]["user_id"],
                "arrivals": "activity-arrivals.jsonl",
                "actions": {
                    "save": {"intent": "save-intent.json", "operation": "create"},
                    "delete": {"intent": "delete-intent.json", "operation": "delete"},
                },
            }
            manifest["guest_handoff_required"] = not bool(reused_save)
        path = run_dir / "manifest.json"
        if reused_save:
            _bind_save(manifest, reused_save)
        write_receipt(lifecycle / "single-run.json", {"run_id": run_id, "request_id": manifest["request_id"],
                                                      "manifest": str(path), "task": task})
        write_receipt(path, manifest)
        recorder = cls(path)
        recorder.collect()
        return recorder

    def __init__(self, manifest_path):
        self.path = Path(manifest_path).expanduser().absolute()
        self.run_dir = _private_folder(self.path.parent)
        require(self.path.name == "manifest.json", "Use a recorded manifest.json.")
        self._reload()
        self.request_id = self.manifest["request_id"]

    def _reload(self):
        m = json.loads(_read(self.path))
        require(type(m.get("single_run_version")) is int and m["single_run_version"] in (1, 2),
                "Unsupported single run version.")
        _match(m, "Recording", manifest_version=1)
        require(m["task"] in STAGES and m["request_id"] == getattr(self, "request_id", m["request_id"]),
                "Session changed.")
        fixture = m["fixture"]
        self.fixture = {**fixture, "platform": "ios",
                        "accounts": {role: {"user_id": actor} for role, actor in fixture["accounts"].items()}}
        self.lifecycle = fixture_lifecycle_directory(self.fixture, allow_ended=True)
        claim = json.loads(_read(self.lifecycle / "single-run.json"))
        _match(claim, "Session", run_id=m["run_id"], request_id=m["request_id"], manifest=str(self.path), task=m["task"])
        self.manifest = m
        self.evidence = m["evidence"]

    @contextmanager
    def _update(self):
        # Lock the stable claim inode, not the manifest replaced at every boundary.
        descriptor = os.open(self.lifecycle / "single-run.json", os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            self._reload()
            previous = json.dumps(self.manifest, ensure_ascii=False, sort_keys=True)
            yield
            updated = json.dumps(self.manifest, ensure_ascii=False, sort_keys=True)
            if previous != updated:
                _replace(self.path, (updated + "\n").encode())

    def _index(self, path, *, source=None, category=None):
        ref = path.relative_to(self.run_dir).as_posix()
        data = _read(path, 16 * 1024 * 1024 if path.suffix == ".png" else 2 * 1024 * 1024)
        stamp = {"source": str(source or path), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        old = self.evidence["files"].setdefault(ref, stamp)
        require(old == stamp, "Previously collected evidence changed.")
        if category:
            add_evidence(self.manifest, category, ref)
        return ref

    def begin_attempt(self, stage, flow, *, stage_dir, identity):
        with self._update():
            m = self.manifest
            folder = _private_folder(stage_dir)
            require(folder.parent == self.run_dir and not any(folder.iterdir()), "A fresh stage directory is required.")
            require(stage in STAGES[m["task"]] and (ROOT / flow) == ROOT / _flow(stage), "Unexpected stage flow.")
            require(m["status"] == "running" and not (self.run_dir / "cleanup.json").exists(), "Closed experiment.")
            fixture_lifecycle_directory(self.fixture)
            previous = m["stages"]
            require(not any(item["status"] == "started" for item in previous), "Unfinished stage requires inspection.")
            if m["task"] == ACTIVITY:
                if m.get("reused_save"):
                    require(stage not in ACTIVITY_STAGES[:2], "A reused Activity save is read-only.")
                elif stage == "activity-prepare":
                    require(not previous, "Activity preparation must be the first attempt.")
                elif stage == "activity-save-detail":
                    verify_activity_preparation(self.path, m["run_id"])
                elif stage in ACTIVITY_STAGES[2:]:
                    required = ["activity-prepare", "activity-save-detail"]
                    completed = [item["stage"] for item in previous if item["status"] == "passed"]
                    require(completed[:2] == required, "Activity review requires a verified save.")
            if stage in {"activity-save-detail", "activity-delete"}:
                action = "save" if stage == "activity-save-detail" else "delete"
                require(not (self.lifecycle / f"activity-{action}-intent.json").exists(), "Prior intent forbids replay.")
            if m["task"] != ACTIVITY:
                passed = [item["stage"] for item in previous if item["status"] == "passed"]
                require(tuple(passed + [stage]) == STAGES[m["task"]][:len(passed) + 1], "Message order mismatch.")
            device = next(iter(m["devices"].values()))
            if "simulator" in device:
                _match(identity, "Simulator", simulator=device["simulator"])
            _match(identity, "Stage", run_id=m["run_id"], schema=m["fixture"]["schema"], stage=stage,
                   device_id=device["device"], device_alias=device["alias"], app_id=m["app_id"],
                   api_origin=m["api_origin"], product_commit=m["product_commit"], autotest_commit=m["autotest_commit"])
            _match(identity["metro"], "Stage Metro", **{k: m["metro"][k] for k in
                                                     ("project_root", "bundle_sha256", "sdk_version", "bundle_bytes")})
            meta = dict(request_id=m["request_id"], attempt_id=str(uuid4()), source_hashes=_sources(m["task"], stage))
            require(all(m["source_hashes"].get(k) == v for k, v in meta["source_hashes"].items()),
                    "Source changed since the experiment started.")
            entry = {**meta, "stage": stage, "status": "started", "receipt": f"{folder.name}/receipt.json",
                     "junit": f"{folder.name}/junit.xml", "flow": _flow(stage)}
            write_receipt(folder / "attempt-start.json", entry)
            self._index(folder / "attempt-start.json")
            previous.append(entry)
        return meta

    def _finish(self, entry):
        receipt_path = self.run_dir / entry["receipt"]
        folder = _private_folder(receipt_path.parent)
        require(folder.parent == self.run_dir and receipt_path.name == "receipt.json", "Invalid attempt folder.")
        receipt = json.loads(_read(receipt_path))
        _match(receipt, "Stage receipt", **{k: entry[k] for k in ("stage", "request_id", "attempt_id", "source_hashes")},
               run_id=self.manifest["run_id"], schema=self.fixture["schema"])
        require(receipt["status"] in {"passed", "failed"}, "Incomplete stage receipt.")
        entry.update({key: receipt[key] for key in ("status", "reason", "junit_summary", "activity_id", "open_prompt")
                      if key in receipt})
        for path in sorted(folder.rglob("*")):
            require(not path.is_symlink(), "Linked stage evidence rejected.")
            if not path.is_file():
                continue
            if path.name == "junit.xml":
                self._index(path, category="junit")
            elif path.suffix == ".png":
                ref = self._index(path, category="screenshots")
                if (entry["stage"] == "message-b-receive" and entry["status"] == "passed"
                        and path.name == "b-chat-received.png" and path.parent.name == "takeScreenshot"):
                    self.evidence["receiver_screenshot"] = ref
            elif path.name in {"hierarchy.json", "dialog.json", "row.json", "after.json", "profile.json", "training.json"}:
                self._index(path, category="page_trees")
            elif path.suffix == ".json" and "debug" not in path.relative_to(folder).parts:
                self._index(path)
        if entry["stage"] == "activity-delete" and (folder / "api-after.json").is_file():
            self.evidence["api"] = f"{folder.name}/api-after.json"

    def finish_attempt(self, attempt_id):
        with self._update():
            entry = self.manifest["stages"][-1]
            require(entry["attempt_id"] == attempt_id and entry["status"] == "started", "Attempt already closed or stale.")
            self._finish(entry)
        self.collect()

    def _collect(self):
        m = self.manifest
        if m["status"] == "passed":
            return
        for entry in m["stages"]:
            if entry["status"] == "started" and (self.run_dir / entry["receipt"]).exists():
                self._finish(entry)
            if entry["stage"] == "activity-save-detail":
                created = (self.run_dir / entry["receipt"]).with_name("create-receipt.json")
                if created.is_file():
                    self._index(created)
                    m["creation"] = json.loads(_read(created))
        # Only the three fixed startup records are mutable while the fixture is live.
        log = self.lifecycle / "fixture.log"
        copy = self.run_dir / "fixture.log"
        if not copy.exists():
            _replace(copy, _read(log))
        self._index(copy, source=log)
        if (self.run_dir / "before-send.json").exists():
            self._index(self.run_dir / "before-send.json", category="page_trees")
        arrivals = self.lifecycle / "message-posts.jsonl"
        if arrivals.exists():
            original = _read(arrivals)
            snapshot = self.run_dir / arrivals.name
            if not snapshot.exists():
                _replace(snapshot, original)
                self._index(snapshot, source=arrivals)
            else:
                # Preserve the first snapshot. Final teardown records the terminal count and digest.
                require(self.evidence["files"].get(str(snapshot.relative_to(self.run_dir))),
                        "Missing original POST snapshot index.")
        activity_arrivals = self.lifecycle / "activity-arrivals.jsonl"
        if activity_arrivals.exists():
            original = _read(activity_arrivals)
            snapshot = self.run_dir / activity_arrivals.name
            if not snapshot.exists():
                _replace(snapshot, original)
                self._index(snapshot)
            else:
                relative = str(snapshot.relative_to(self.run_dir))
                recorded = self.evidence["files"].get(relative)
                require(recorded, "Missing original Activity arrival snapshot index.")
                previous = _read(snapshot)
                require(recorded["sha256"] == hashlib.sha256(previous).hexdigest(),
                        "Previously collected Activity arrival snapshot changed.")
                require(original.startswith(previous), "Activity arrival history is not append-only.")
                if previous != original:
                    # Activity arrivals can grow after the first save collect.
                    # Keep the first bytes as a separate immutable diagnostic,
                    # then publish the terminal arrival set for final recovery.
                    initial = self.run_dir / "activity-arrivals.initial.jsonl"
                    if not initial.exists():
                        _replace(initial, previous)
                        self._index(initial, source=snapshot)
                    _replace(snapshot, original)
                    self.evidence["files"].pop(relative, None)
                    self._index(snapshot, source=activity_arrivals)
            self.evidence["activity_arrivals"] = str(snapshot.relative_to(self.run_dir))
        for canonical, name in MARKERS.items():
            source, target = self.lifecycle / canonical, self.run_dir / name
            if not source.exists():
                continue
            value = json.loads(_read(source))
            _match(value, "Canonical business marker", run_id=m["run_id"], schema=m["fixture"]["schema"])
            if not target.exists():
                write_receipt(target, value)
            require(json.loads(_read(target)) == value, "Conflicting lifecycle marker.")
        for name, key in ROOT_RECEIPTS.items():
            path = self.run_dir / name
            if not path.exists():
                continue
            if name in ("guest-handoff.json", "guest-handoff-state.json"):
                # Handoff archives carry run identity inside their registration/state
                # records and are validated by inspect_single_run. Do not apply the
                # generic business receipt shape to these historical-compatible files.
                self.evidence[key] = self._index(path)
                continue
            record = json.loads(_read(path))
            _match(record, "Business receipt", run_id=m["run_id"], schema=m["fixture"]["schema"])
            source = next((self.lifecycle / canonical for canonical, target in MARKERS.items() if name == target), None)
            if source:
                require(source.is_file(), "Missing lifecycle marker.")
            self.evidence[key] = self._index(path, source=source)
            if name in ("send.json", "dispatch.json", "recovery.json", "database.json") and record.get("message_id"):
                require(m.setdefault("message_id", record["message_id"]) == record["message_id"], "Message ID changed.")
        cleanup = self.run_dir / "cleanup.json"
        if cleanup.is_file():
            self.evidence["cleanup"] = self._index(cleanup)
        if m["task"] == UNREAD:
            for state in READ_POINTS:
                path = self.run_dir / f"read-{state}.json"
                if path.exists():
                    self._index(path)

    def collect(self):
        with self._update():
            self._collect()
        return self.manifest

    def finalize(self):
        self.collect()
        with self._update():
            report = inspect_run(self.manifest["run_id"], root=self.run_dir.parent, manifest_path=self.path)
            if report["status"] == "passed":
                self.manifest["status"] = "passed"
        if report["status"] == "passed" and report["manifest_status"] != "passed":
            report = inspect_run(self.manifest["run_id"], root=self.run_dir.parent, manifest_path=self.path)
        return report


def _bind_save(manifest, folder):
    require(manifest["task"] == ACTIVITY, "A saved activity belongs only to Activity review.")
    path = _private_folder(folder)
    proof = json.loads(_read(path / "create-receipt.json"))
    receipt = json.loads(_read(path / "receipt.json"))
    fixture = manifest["fixture"]
    device = manifest["devices"]["A"]["device"]
    _match(proof, "Saved activity", run_id=manifest["run_id"], schema=fixture["schema"], database_read_only=True,
           owner_user_id=fixture["accounts"]["A"], status="activity_exists_private")
    _match(receipt, "Original save", run_id=manifest["run_id"], schema=fixture["schema"], device_id=device,
           stage="activity-save-detail", status="passed", product_commit=manifest["product_commit"],
           app_id=manifest["app_id"], api_origin=manifest["api_origin"])
    _match(receipt["metro"], "Save bundle", bundle_sha256=manifest["build_id"])
    validate_junit_case(_read(path / "junit.xml"), receipt["stage"], _flow(receipt["stage"]), device=device)
    manifest.update(reused_save=str(path), creation=proof, save_dispatches_this_review=0)
    for name in ("receipt.json", "junit.xml", "create-receipt.json"):
        source = path / name
        data = _read(source)
        manifest["evidence"]["files"][str(source)] = {
            "source": str(source), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("record-stage", "collect", "finalize"))
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--attempt-id", help="Required for record-stage after the stage runner writes receipt.json")
    args = parser.parse_args()
    if args.action == "record-stage" and not args.attempt_id:
        parser.error("record-stage requires --attempt-id")
    try:
        recorder = RunRecorder(args.manifest)
        if args.action == "record-stage":
            recorder.finish_attempt(args.attempt_id)
        elif args.action == "collect":
            recorder.collect()
        else:
            report = recorder.finalize()
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["status"] == "passed" else 1
        print(json.dumps({key: recorder.manifest[key] for key in ("run_id", "request_id", "status")}))
        return 0
    except (ManifestError, SendError, ValueError, OSError, TypeError, KeyError) as error:
        print(f"Collection failed ({type(error).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
