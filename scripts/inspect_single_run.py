"""Read an archived single-Simulator run by identity, without executing its actions."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.activity_delete import FlowError, require_activity_dialog, require_activity_row, require_profile_training_tab
from scripts.analyze_ios_hierarchy import walk
from scripts.run_manifest import ManifestError, create_run_manifest, require, validate_junit_case

ACTIVITY = "activity.profile.review"
FOREGROUND = "message.ios.single.foreground"
UNREAD = "message.ios.single.unread"
UNREAD_STAGES = ("message-list-ready", "message-list-unread", "message-chat-read",
                 "message-list-return", "message-chat-reenter")
DEFAULT_ROOT = ROOT / "artifacts/ios-run"
ACTIVITY_STAGES = ("activity-prepare", "activity-save-detail", "activity-open-profile",
                   "activity-profile-login", "activity-open-training", "activity-delete")
MESSAGE_STAGES = ("message-b-ready", "message-b-receive")
SINGLE_RUN_VERSION = 2


class Incomplete(ManifestError):
    """The last durable boundary has no matching result yet."""


def _label(node):
    return node.get("attributes", {}).get("accessibilityText", "")


def _labels(tree):
    # XCTest may repeat a Text label on its parent. Count one leaf per instance.
    return [_label(n) for n in walk(tree) if _label(n)
            and not any(_label(child) == _label(n) for child in n.get("children", []))]


def validate_chat_ui(tree, run_id, *, empty=False):
    labels = _labels(tree)
    peer, body = f"Mobile A {run_id}", f"ios-foreground-{run_id}"
    require(labels.count(peer) == 1 and "搜索聊天记录" in labels and "输入消息" in labels
            and "搜索聊天" not in labels, "Wrong conversation or an overlay is present.")
    require(labels.count(body) == int(not empty) and ("开始和 TA 聊聊网球吧。" in labels) == empty,
            "Unexpected message count in the conversation.")


def validate_unread_ui(stage: str, tree, run_id: str) -> dict:
    """Check only this peer's row or chat. Hidden row contents remain unobserved."""
    require(stage in UNREAD_STAGES, "Unknown unread stage.")
    if stage in {"message-chat-read", "message-chat-reenter"}:
        validate_chat_ui(tree, run_id)
        return {"body": "passed"}
    target = f"打开与Mobile A {run_id}的聊天，长按管理置顶、静音和隐藏"
    matches = [node for node in walk(tree) if _label(node) == target]
    labels = _labels(tree)
    require(len(matches) == 1 and matches[0]["attributes"].get("enabled") in (True, "true")
            and "搜索聊天" in labels and not {"搜索聊天记录", "输入消息", "关闭聊天搜索", "Bottom Sheet"}.intersection(labels),
            "Expected one enabled fixture conversation row on the message list.")
    row = _labels(matches[0].get("children", []))
    badges = [text for text in row if re.fullmatch(r"\d+\+?", text)]
    expected = int(stage == "message-list-unread")
    require(not badges or badges == [str(expected)], "Unexpected or ambiguous fixture row badge.")
    return {"row": "passed", "badge": expected if badges else "unobserved"}


def _match(obj, label, **expected):
    for key, value in expected.items():
        require(key in obj and type(obj[key]) is type(value) and obj[key] == value, f"{label}: {key} mismatch.")


def single_run_version(manifest):
    version = manifest.get("single_run_version")
    require(type(version) is int and version in (1, SINGLE_RUN_VERSION), "Unsupported single run version.")
    return version


def cleanup_scope(prepared):
    value = prepared.get("cleanup_scope_sha256")
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), "Missing fixture cleanup scope.")
    return value


def _read(path: Path, limit=1024 * 1024) -> bytes:
    require(path.is_absolute() and ".." not in path.parts and path.resolve() == path,
            "Evidence paths must be local and may not follow links.")
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600
            and 0 < info.st_size <= limit, "Evidence must be a nonempty bounded private file.")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) == info.st_size, "Evidence changed during inspection.")
    return data


def _find_manifest(root, run_id, explicit):
    require(root.resolve() == root and ".." not in root.parts, "Invalid archive root.")
    if explicit:
        path = Path(explicit).expanduser().absolute()
        require(path.is_relative_to(root) and path.name == "manifest.json", "Manifest outside authorized root.")
        return path
    matches = []
    for path in [root / "manifest.json", *root.glob("*/manifest.json")]:
        if not path.exists():
            continue
        try:
            data = json.loads(_read(path))
        except (OSError, ValueError):
            # Unrelated runs can be incomplete. Never follow links to discover a run.
            continue
        if isinstance(data, dict) and data.get("run_id") == run_id:
            matches.append(path)
    if not matches:
        raise FileNotFoundError("Manifest not found.")
    require(len(matches) == 1, "Ambiguous run ID. Select a manifest explicitly.")
    return matches[0]


class Archive:
    """Resolve references once against the run or its permitted fixture evidence."""

    def __init__(self, path, root, run_id, report):
        require(path.parent.stat().st_uid == os.getuid() and not path.parent.stat().st_mode & 0o077,
                "A private run directory is required.")
        self.folder = path.parent
        # Older receipts use artifacts/... relative to the checkout that ran the flow.
        self.checkout = next((p.parent for p in self.folder.parents if p.name == "artifacts"), ROOT)
        self.run_id = run_id
        self.root = root
        self.files = report["files"]
        self.index = {}
        self.current = False
        self.manifest = self.read_json(path)
        self.evidence = self.manifest["evidence"]
        self.index = self.evidence.get("files", {})
        self.current = "single_run_version" in self.manifest
        self.version = single_run_version(self.manifest) if self.current else 0
        if not self.current:
            report["warnings"].append("Legacy run: no per-attempt source hashes, full role mapping or original file digests.")

    def path(self, ref, *, external=False):
        require(isinstance(ref, (str, Path)) and str(ref), "Missing evidence reference.")
        path = Path(ref)
        require(".." not in path.parts, "Evidence escapes run directory.")
        if not path.is_absolute():
            path = (self.checkout if path.parts[0] == "artifacts" else self.folder) / path
        if external and not path.is_relative_to(self.folder):
            if self.root == DEFAULT_ROOT:
                require(path.is_relative_to(ROOT / "artifacts/backend/fixture-lifecycle" / self.run_id)
                        or path.is_relative_to(DEFAULT_ROOT / "expo-go-fixture"), "Unexpected external evidence.")
            else:
                require(path.is_relative_to(self.root), "Evidence outside authorized root.")
        else:
            require(path.is_relative_to(self.folder), "Evidence belongs to another run directory.")
        require(path.resolve() == path, "Symlinked evidence path.")
        return path

    def read(self, ref, *, external=False):
        path = self.path(ref, external=external)
        key = str(path.relative_to(self.folder)) if path.is_relative_to(self.folder) else str(path)
        data = _read(path, 16 * 1024 * 1024 if path.suffix == ".png" else 2 * 1024 * 1024)
        metadata = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        recorded = self.index.get(key)
        if recorded is not None:
            _match(recorded, "Evidence digest", **metadata)
            require(bool(recorded.get("source")), "Evidence source missing.")
        elif self.current and key != "cleanup.json":
            raise ManifestError("Missing original evidence digest.")
        entry = dict(metadata, source=recorded["source"] if recorded else str(path),
                     integrity="verified" if recorded else "observed_only")
        require(self.files.setdefault(key, entry) == entry, "Evidence changed during inspection.")
        return data

    def read_json(self, ref, *, external=False):
        obj = json.loads(self.read(ref, external=external))
        require(isinstance(obj, dict), "Expected a JSON receipt.")
        return obj

    def tree(self, ref):
        path = self.path(ref)
        require(str(path.relative_to(self.folder)) in self.evidence["page_trees"], "Unindexed hierarchy.")
        return json.loads(self.read(path))

    def screenshot(self, folder, name):
        expected = [self.path(ref) for ref in self.evidence["screenshots"]
                    if self.path(ref).is_relative_to(folder / "debug")
                    and self.path(ref).relative_to(folder / "debug").parts[1:] == ("takeScreenshot", name + ".png")]
        require(len(expected) == 1, "Missing or ambiguous Maestro screenshot for the successful stage.")
        return expected[0]

    def verify_files(self):
        for ref in self.index:
            if ref not in self.files:
                self.read(ref, external=Path(ref).is_absolute())
        for ref in self.evidence["screenshots"]:
            data = self.read(ref)
            require(data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"),
                    "Missing or truncated screenshot.")
        for ref in self.evidence["page_trees"]:
            if ref not in self.files:
                json.loads(self.read(ref))


def _sources(hashes, *required):
    require(isinstance(hashes, dict) and hashes
            and all(re.fullmatch(r"[a-f0-9]{64}", digest) for digest in hashes.values())
            and set(required) <= {Path(name).name for name in hashes}, "Missing source or flow digest.")


def _uuid(value):
    require(isinstance(value, str) and str(UUID(value)) == value.lower(), "Invalid evidence identifier.")
    return value


class Checks:
    def __init__(self, archive, report):
        self.archive = archive
        self.report = report
        self.m = archive.manifest
        self.e = archive.evidence
        self.run_id = archive.run_id
        self.identity = {"run_id": self.run_id, "schema": "test_mobile_" + self.run_id}
        self.task = self.m.get("task")
        self.guest_handoff_required = bool(self.m.get("guest_handoff_required"))
        self.folders = {}
        self.cleanup_receipt = None

    def identity_checks(self):
        m = self.m
        _match(m, "Manifest", manifest_version=1, platform="ios", app_id="host.exp.Exponent", run_id=self.run_id)
        require(self.task in {FOREGROUND, ACTIVITY, UNREAD}, "Unsupported single-Simulator task.")
        require(re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", m["api_origin"]), "Invalid API origin.")
        create_run_manifest(**{key: m[key] for key in (
            "request_id", "run_id", "platform", "task", "app_id", "api_origin", "product_commit",
            "autotest_commit", "build_id", "build_source", "fixture", "devices", "flow_revision", "owner")})
        self.fixture = self.m["fixture"]
        self.accounts = self.fixture.get("accounts", {})
        _match(self.fixture, "Fixture", **self.identity, api_origin=m["api_origin"])
        require(self.fixture["database"].startswith("tennis_mobile_e2e_"), "Unexpected fixture database.")
        role = "A" if self.task == ACTIVITY else "B"
        require(set(m["devices"]) == {role}, "Wrong device role.")
        self.device = m["devices"][role]
        _match(self.device, "Device", run_id=self.run_id, app_id=m["app_id"])
        _uuid(self.device["device"])
        _match(m["metro"], "Metro", bundle_sha256=m["build_id"])
        require(m["metro"]["project_root"] and m["metro"]["sdk_version"] and m["metro"]["bundle_bytes"] > 0,
                "Missing Metro identity.")
        if "metro" in self.device:
            self.check_metro(self.device["metro"])
        if self.task != ACTIVITY:
            conversation = _uuid(self.fixture["conversation_id"])
            if "conversation_id" in self.device:
                _match(self.device, "Conversation", conversation_id=conversation)
        if self.archive.current:
            require(_uuid(self.accounts["A"]) != _uuid(self.accounts["B"]), "Fixture roles overlap.")
        else:
            require(self.task != UNREAD, "Unread runs require per-attempt evidence.")
            if "confirmation_source_hashes" in m:
                _sources(m["confirmation_source_hashes"], "activity_delete.py", "run_ios_expo_go_fixture_flow.py")
        self.report.update(task=self.task, request_id=m["request_id"], manifest_status=m["status"],
                           device=self.device["device"], build_id=m["build_id"])

    def check_metro(self, observed):
        # Expo's manifest can vary between attempts while serving the same bundle.
        _match(observed, "Stage Metro", **{key: self.m["metro"][key] for key in
                                          ("bundle_sha256", "bundle_bytes", "sdk_version", "project_root")})
        require(re.fullmatch(r"[0-9a-f]{64}", observed["manifest_sha256"]), "Missing Metro manifest digest.")

    def fixture_log(self):
        path = self.archive.path(self.e["fixture_log"], external=True)
        raw = self.archive.read(path, external=True).decode()
        if path.name == "fixture-server.log" and not self.archive.current:
            require(f"Seeded run_id={self.run_id};" in raw and f"schema={self.identity['schema']}" in raw
                    and "port=" + self.m["api_origin"].split(":")[-1] in raw, "Wrong legacy fixture log.")
            return
        events = [json.loads(line) for line in raw.splitlines()]
        require([event["stage"] for event in events[:3]] == ["prepared", "seeded", "serving"]
                and all(event["run_id"] == self.run_id for event in events), "Unexpected fixture lifecycle.")
        _match(events[0], "Prepared fixture", **self.identity, database=self.fixture["database"],
               api_origin=self.m["api_origin"])
        if self.archive.current:
            _match(events[1]["foreground_message"], "Seeded accounts", protocol="fixture_intent_v1",
                   sender_user_id=self.accounts["A"], recipient_user_id=self.accounts["B"])
            if self.task != ACTIVITY:
                _match(events[1]["foreground_message"], "Seeded conversation", conversation_id=self.fixture["conversation_id"])

    def stage_receipt(self, folder, stage, *, reused=False):
        receipt = self.archive.read_json(folder / "receipt.json", external=reused)
        if "simulator" in self.device and not reused:
            _match(receipt, "Installed Simulator app", simulator=self.device["simulator"])
        _match(receipt, "Stage receipt", **self.identity, stage=stage, device_id=self.device["device"],
               device_alias=self.device["alias"], app_id=self.m["app_id"], api_origin=self.m["api_origin"],
               product_commit=self.m["product_commit"])
        if not reused:
            _match(receipt, "Stage version", autotest_commit=self.m["autotest_commit"])
        require(self.archive.path(receipt["junit"], external=reused) == folder / "junit.xml",
                "Stage receipt points at another JUnit.")
        self.check_metro(receipt["metro"])
        return receipt

    def junit(self, path, stage, summary, *, passed=True, reused=False):
        _match(summary, "JUnit summary", status="passed" if passed else "failed", tests=1, skipped=0,
               failures=int(not passed), errors=0, exit_code=int(not passed))
        flow = "maestro/message/b-receive.yaml" if stage == "message-b-receive" else f"maestro/ios-{stage}.yaml"
        validate_junit_case(self.archive.read(path, external=reused), stage, flow,
                            device=self.device["device"], passed=passed)
        return Path(flow).name

    def verify_attempts(self):
        junit, attempts = [], set()
        allowed = {ACTIVITY: ACTIVITY_STAGES, UNREAD: UNREAD_STAGES, FOREGROUND: MESSAGE_STAGES}[self.task]
        for entry in self.m["stages"]:
            stage, status = entry["stage"], entry["status"]
            require(stage in allowed and status in {"passed", "failed", "started"}, "Unexpected stage or attempt.")
            attempt = {"stage": stage, "status": status}
            self.report["attempts"].append(attempt)
            if self.archive.current:
                require(entry["attempt_id"] and entry["attempt_id"] not in attempts, "Ambiguous stage attempt.")
                attempts.add(entry["attempt_id"])
                attempt["attempt_id"] = entry["attempt_id"]
            if status == "started":
                raise Incomplete(f"Unfinished attempt: {stage}.")
            path = self.archive.path(entry["junit"])
            folder = path.parent
            require(path.name == "junit.xml" and folder not in self.folders.values(), "Repeated or invalid stage directory.")
            receipt = self.stage_receipt(folder, stage)
            _match(receipt, "Stage result", status=status)
            flows = []
            if stage == "activity-delete" and not receipt.get("open_prompt"):
                prompt = folder / "prompt/junit.xml"
                flows.append(self.junit(prompt, stage, self.archive.read_json(prompt.with_name("summary.json"))))
                junit.append(prompt)
            if stage == "activity-delete" and status == "failed":
                _match(receipt, "Unconfirmed prompt", reason="wrong_activity_dialog")
                require(not path.exists() and not receipt.get("open_prompt")
                        and entry.get("reason") == receipt["reason"], "Uncertain prior confirmation.")
                attempt.update(reason=receipt["reason"], confirmed=False)
                self.folders["prompt"] = folder
            else:
                _match(receipt, "Stage", junit_summary=entry["junit_summary"])
                action = "activity-confirm-delete" if stage == "activity-delete" else stage
                flows.append(self.junit(path, action, receipt["junit_summary"], passed=status == "passed"))
                junit.append(path)
                if stage == "activity-delete":
                    if "prompt" in self.folders:
                        prior = self.folders["prompt"]
                        require(self.archive.path(receipt["open_prompt"]) == prior
                                and self.archive.path(entry["open_prompt"]) == prior, "Stale prompt reference.")
                        attempt["open_prompt"] = str(prior.relative_to(self.archive.folder))
                    else:
                        require(not receipt.get("open_prompt"), "Missing original prompt.")
                    attempt["confirmed"] = True
            if stage == "activity-delete":
                _match(receipt, "Activity", activity_id=self.m["creation"]["activity_id"])
                _match(entry, "Activity stage", activity_id=receipt["activity_id"])
            if self.archive.current:
                require(self.archive.path(entry["receipt"]) == folder / "receipt.json", "Wrong stage receipt path.")
                _match(receipt, "Attempt", attempt_id=entry["attempt_id"], request_id=self.m["request_id"],
                       source_hashes=entry["source_hashes"])
            hashes = entry["source_hashes"] if self.archive.current else self.m["source_hashes"]
            _sources(hashes, "run_ios_expo_go_fixture_flow.py", *flows)
            if status == "passed":
                self.folders[stage] = folder
                self.report["last_confirmed_stage"] = stage
        expected = [self.archive.path(ref) for ref in self.e["junit"]]
        require(len(junit) == len(set(junit)) and sorted(junit) == sorted(expected), "Incomplete JUnit index.")
        return [item["stage"] for item in self.m["stages"] if item["status"] == "passed"]

    def stages(self):
        sequence = self.verify_attempts()
        allowed = {ACTIVITY: ACTIVITY_STAGES, UNREAD: UNREAD_STAGES, FOREGROUND: MESSAGE_STAGES}[self.task]
        if self.task == ACTIVITY:
            if self.guest_handoff_required and not self.m.get("reused_save"):
                require("guest-handoff.json" in self.archive.index, "Guest handoff archive missing.")
                require("guest-handoff-state.json" in self.archive.index, "Guest handoff confirmation missing.")
                handoff = self.archive.read_json("guest-handoff.json")
                state = self.archive.read_json("guest-handoff-state.json")
                require(handoff.get("registration", {}).get("run_id") == self.run_id,
                        "Guest handoff run mismatch.")
                require(handoff.get("registration", {}).get("request_id") == self.m["request_id"],
                        "Guest handoff request mismatch.")
                require(state.get("state") == "confirmed"
                        and state.get("run_id") == self.run_id
                        and state.get("request_id") == self.m["request_id"],
                        "Guest handoff was not confirmed.")
                first = self.m["stages"][0] if self.m["stages"] else {}
                require(handoff.get("registration", {}).get("attempt_id") == first.get("attempt_id"),
                        "Guest handoff attempt mismatch.")
            if self.m.get("reused_save"):
                require(not any(item["stage"] in ACTIVITY_STAGES[:2] for item in self.m["stages"]),
                        "Reused saves cannot repeat preparation or saving.")
            else:
                require(sequence[:2] == ["activity-prepare", "activity-save-detail"], "Incomplete Activity creation.")
                sequence = sequence[2:]
            require(sequence[:-2] in (["activity-open-profile"], ["activity-profile-login"],
                                      ["activity-open-profile", "activity-profile-login"])
                    and sequence[-2:] == ["activity-open-training", "activity-delete"], "Incomplete Activity path.")
        else:
            require(tuple(sequence) == allowed, "Incomplete message flow.")

    def message(self):
        if not self.e.get("intent") or not self.m.get("message_id"):
            raise Incomplete("No authoritative message identity yet.")
        intent = self.archive.read_json(self.e["intent"])
        actor = _uuid(self.accounts.get("A", intent["sender_user_id"]))
        self.mid = _uuid(self.m["message_id"])
        self.report["message_id"] = self.mid
        self.message_fields = dict(self.identity, sender_user_id=actor, conversation_id=self.fixture["conversation_id"],
                                   client_message_id=f"autotest-ios-foreground-{self.run_id}")
        self.api_fields = dict(self.message_fields, api_origin=self.m["api_origin"], message_text=f"ios-foreground-{self.run_id}")
        _match(intent, "Intent", **self.api_fields, kind="ios_single_simulator_foreground_message_intent",
               send_outcome="unknown", send_attempts=1)
        self.report["intent"] = "passed"

    def recovery(self):
        recovery = self.archive.read_json(self.e["recovery"])
        _match(recovery, "Recovery", **self.api_fields, business_result="message_present_once", message_id=self.mid,
               send_attempts=0, intent="recovery_only", http_result="response_unknown")
        _match(recovery["by_client_id"]["recovery"], "Recovery lookup", http_status=200, found=True, message_id=self.mid)
        self.report["recovery"] = "passed"

    def message_db(self):
        if not self.e.get("verify"):
            raise Incomplete("Database receipt missing.")
        db = self.archive.read_json(self.e["verify"])
        _match(db, "Database verifier", **self.message_fields, message_id=self.mid, count=1, deleted_at=None,
               message_id_checked=True, text_content=self.api_fields["message_text"], status="message_present_once",
               database_transaction="read_only")
        self.report["unknown_side_effects"] = []
        if self.task == UNREAD:
            from scripts.verify_message_read_state import STAGES, VerifyError, validate_history
            receipts = [self.archive.read_json(f"read-{stage}.json") for stage in STAGES]
            _match(receipts[0], "Read baseline", **self.identity, sender_user_id=self.accounts["A"],
                   recipient_user_id=self.accounts["B"], conversation_id=self.fixture["conversation_id"],
                   database=self.fixture["database"])
            _match(receipts[1], "Unread message", message_id=self.mid)
            try:
                validate_history(receipts)
            except VerifyError as error:
                raise ManifestError(str(error)) from None
            self.report["unread_count"] = [receipt["unread_count"] for receipt in receipts]
        self.report["database"] = "passed"

    def message_arrivals(self):
        raw = b""
        if self.task != ACTIVITY or "message-posts.jsonl" in self.archive.index:
            raw = self.archive.read("message-posts.jsonl")
        arrivals = [json.loads(line) for line in raw.splitlines()]
        self.report["message_posts"] = len(arrivals)
        if self.archive.version >= 2 and self.cleanup_receipt is not None:
            # The first snapshot can predate a late delivery. Preserve it and report the final count.
            count = self.cleanup_receipt.get("message_post_count")
            require(type(count) is int and count >= 0, "Final POST count missing.")
            self.report["message_posts"] = count
            _match(self.cleanup_receipt, "Final POST history",
                   message_posts_sha256=hashlib.sha256(raw).hexdigest())
            require(count == len(arrivals), "POST history changed after collection.")
        if self.task == ACTIVITY:
            require(not arrivals, "Unexpected message POST in Activity run.")
            return
        require(raw.endswith(b"\n") and arrivals == [{"stage": "message_post", "run_id": self.run_id,
                "conversation_id": self.fixture["conversation_id"]}], "Expected exactly one fixture message POST.")

    def message_api(self):
        if not self.e.get("api"):
            raise Incomplete("Original HTTP receipt missing.")
        send = self.archive.read_json(self.e["api"])
        _match(send, "Original API identity", **self.api_fields, send_attempts=1)
        require(self.archive.path(send["intent"]) == self.archive.path(self.e["intent"]), "Wrong intent reference.")
        _match(send["by_client_id"]["preflight"], "Preflight", http_status=200, found=False)
        if self.archive.current:
            dispatch = self.archive.read_json("dispatch.json")
            _match(dispatch, "Dispatch", **self.api_fields, kind="ios_single_simulator_foreground_message_dispatch",
                   send_attempts=1, http_result=send["http_result"], http_status=send.get("http_status"),
                   response_validation=send["response_validation"])
            _match(send, "Original dispatch", original_dispatch=dispatch)
        if send["http_result"] == "response_unknown":
            require(send.get("http_status") is None and send.get("response_validation") == "not_observed",
                    "Contradictory HTTP outcome.")
            raise Incomplete("Original HTTP response unknown.")
        _match(send, "Original HTTP", http_status=201, http_result="confirmed_success", response_validation="matched",
               message_id=self.mid, overall="passed", business_result="message_present_once")
        if self.archive.current:
            _match(dispatch, "Original dispatch", message_id=self.mid)
        self.report["original_http"] = 201
        _match(send["by_client_id"]["post_write"], "Post-write lookup", http_status=200, found=True, message_id=self.mid)
        self.report["api"] = "passed"

    def message_ui(self):
        if self.task == UNREAD:
            validate_unread_ui("message-list-ready", self.archive.tree("before-send.json"), self.run_id)
            observations = {}
            for stage in UNREAD_STAGES:
                folder = self.folders[stage]
                self.archive.screenshot(folder, stage)
                observations[stage] = validate_unread_ui(stage, self.archive.tree(folder / "hierarchy.json"), self.run_id)
            self.report["observations"] = observations
            if any(item.get("badge") == "unobserved" for item in observations.values()):
                self.report["warnings"].append("Conversation badge not exposed in every list hierarchy.")
            return
        ready, received = self.folders["message-b-ready"], self.folders["message-b-receive"]
        shot = self.archive.screenshot(received, "b-chat-received")
        require(self.archive.path(self.e["receiver_screenshot"]) == shot, "Wrong received-message screenshot.")
        if self.archive.current:
            self.archive.screenshot(ready, "b-chat-ready")
        validate_chat_ui(self.archive.tree(ready / "hierarchy.json" if self.archive.current else "empty.json"),
                         self.run_id, empty=True)
        validate_chat_ui(self.archive.tree(received / "hierarchy.json" if self.archive.current else "foreground.json"),
                         self.run_id)

    def activity(self):
        created = self.m["creation"]
        activity = _uuid(created["activity_id"])
        owner = _uuid(created["owner_user_id"])
        title = f"AutoTest private practice {self.run_id}"
        identity = dict(self.identity, title=title, activity_id=activity, owner_user_id=owner)
        if self.accounts:
            _match(self.accounts, "Owner", A=owner)
        if "activity_id" in self.device:
            _match(self.device, "Device", activity_id=activity)
        self.report["activity_id"] = activity
        before = dict(identity, video_count=0, database_read_only=True, status="activity_exists_private")
        after = dict(before, status="activity_soft_deleted")
        _match(created, "Creation", **before)
        if "activity-save-detail" in self.folders:
            saved = self.folders["activity-save-detail"]
            marker = self.archive.read_json("save-intent.json")
            _match(marker, "Save intent", **self.identity, title=title, outcome="unknown")
            require(self.archive.path(marker["stage_dir"]) == saved, "Wrong save intent attempt.")
        else:
            saved = self.archive.path(self.m["reused_save"], external=True)
            require(saved.name.startswith(self.run_id + "-activity-save-detail."), "Incorrect reused save directory.")
            prior = self.stage_receipt(saved, "activity-save-detail", reused=True)
            _match(prior, "Save receipt", status="passed")
            self.junit(saved / "junit.xml", "activity-save-detail", prior["junit_summary"], reused=True)
        _match(self.archive.read_json(saved / "create-receipt.json", external=True), "Saved activity", **before)
        confirm = self.folders["activity-delete"]
        prompt = self.folders.get("prompt", confirm)
        intent = self.archive.read_json(self.e["delete_intent"], external=True)
        _match(intent, "Delete intent", **before, outcome="unknown", device_id=self.device["device"],
               bundle_sha256=self.m["build_id"])
        require(self.archive.path(intent["stage_dir"]) == confirm, "Wrong delete intent attempt.")
        if "confirm_dispatches" in self.m:
            _match(self.m, "Confirmation count", confirm_dispatches=1)
        api = dict(identity, profile_status=200, detail_status=200, training_matches=1, status=before["status"])
        for folder in dict.fromkeys((prompt, confirm)):
            _match(self.archive.read_json(folder / "database-before.json"), "DB before", **before)
            _match(self.archive.read_json(folder / "api-before.json"), "API before", **api)
        _match(self.archive.read_json(confirm / "api-at-dialog.json"), "API at dialog", **api)
        require(self.archive.path(self.e["api"]) == confirm / "api-after.json", "Wrong final API receipt.")
        _match(self.archive.read_json(self.e["api"]), "API after", **identity, profile_status=200,
               detail_status=404, training_matches=0, status=after["status"])
        self.report["api"] = "passed"
        _match(self.archive.read_json(confirm / "database-after.json"), "DB after", **after)
        verified = self.archive.read_json(self.e["verify"])
        _match(verified, "Independent verification", **after, count=1)
        require(isinstance(verified.get("deleted_at"), str) and verified["deleted_at"], "Missing soft deletion time.")
        self.report.update(database="passed", unknown_side_effects=[])
        require_activity_row(self.archive.tree(prompt / "row.json"), self.run_id)
        for folder in dict.fromkeys((prompt, confirm)):
            require_activity_dialog(self.archive.tree(folder / "dialog.json"), self.run_id)
        final = self.archive.tree(confirm / "after.json")
        require_profile_training_tab(final, self.run_id)
        require(not any(title in label for label in _labels(final)), "Deleted row still present.")
        for image in (prompt / "row.png", prompt / "dialog.png", confirm / "dialog.png", confirm / "after.png"):
            require(str(image.relative_to(self.archive.folder)) in self.e["screenshots"], "Missing Activity screenshot.")

    def cleanup(self):
        ref = self.e.get("cleanup") or "cleanup.json"
        require(self.archive.path(ref) == self.archive.folder / "cleanup.json", "Incorrect cleanup location.")
        receipt = self.archive.read_json(ref)
        _match(receipt, "Cleanup", **self.identity, schema_absent=True, fixture_files_absent=True)
        if self.archive.version >= 2:
            prepared = json.loads(self.archive.read(self.e["fixture_log"], external=True).splitlines()[0])
            _match(prepared, "Prepared fixture", **self.identity, stage="prepared")
            _match(receipt, "Cleanup", cleanup_scope_sha256=cleanup_scope(prepared))
        self.cleanup_receipt = receipt
        self.report["cleanup"] = "passed"
        if self.archive.current and "cleanup.json" not in self.archive.index:
            raise Incomplete("Cleanup receipt pending collection.")


def verify_activity_preparation(path, run_id):
    """Check persisted preparation evidence under the recorder lock before allowing a save."""
    report = {"files": {}, "warnings": [], "attempts": []}
    archive = Archive(path, path.parent.parent, run_id, report)
    manifest = archive.manifest
    stages = manifest["stages"]
    require(not manifest.get("reused_save") and not manifest.get("creation") and stages
            and stages[-1]["status"] == "passed" and all(item["stage"] == "activity-prepare" for item in stages),
            "Saving requires successful preparation of a new Activity.")
    checks = Checks(archive, report)
    checks.identity_checks()
    checks.fixture_log()
    require(checks.verify_attempts() == ["activity-prepare"], "Ambiguous Activity preparation.")


def inspect_run(run_id: str, *, root: Path | None = None, manifest_path: Path | None = None) -> dict:
    report = {"run_id": run_id, "status": "incomplete", "last_confirmed_stage": None,
              "unknown_side_effects": ["business action unverified"], "next_action": "read_only_recovery",
              "ui": "unknown", "api": "unknown", "database": "unknown", "cleanup": "unknown",
              "original_http": "unknown", "recovery": "not_recorded", "attempts": [],
              "files": {}, "warnings": [], "errors": []}

    def check(name, operation):
        try:
            operation()
            return True
        except Incomplete as error:
            report["errors"].append(f"{name}: {error}")
            return False
        except FileNotFoundError as error:
            missing = Path(error.filename).name if error.filename else "evidence"
            report["errors"].append(f"{name}: missing {missing}.")
            return False
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RuntimeError) as error:
            reason = str(error) if isinstance(error, (FlowError, ManifestError)) else "Invalid or damaged evidence."
            report["errors"].append(f"{name}: {reason}")
            report["status"] = "failed"
            if name in {"cleanup", "ui", "database", "recovery", "api"}:
                report[name] = "failed"
            return False

    def open_run():
        nonlocal archive
        require(re.fullmatch(r"[a-f0-9]{12}", run_id), "Invalid run ID.")
        base = Path(root).expanduser().absolute() if root else DEFAULT_ROOT
        path = _find_manifest(base, run_id, manifest_path)
        archive = Archive(path, base, run_id, report)
        _match(archive.manifest, "Requested run", run_id=run_id)
        report["manifest_path"] = str(path)

    archive = None
    if not check("manifest", open_run):
        return report
    checks = Checks(archive, report)
    check("cleanup", checks.cleanup)
    if not check("identity", checks.identity_checks):
        return report
    check("fixture", checks.fixture_log)
    stages_ok = check("attempts", checks.stages)
    if archive.version >= 2 or (archive.current and checks.task != ACTIVITY):
        check("arrivals", checks.message_arrivals)
    if checks.task == ACTIVITY:
        if stages_ok and check("ui", checks.activity):
            report["ui"] = "passed"
    else:
        if check("message", checks.message):
            check("api", checks.message_api)
            check("database", checks.message_db)
            if checks.e.get("recovery") or not archive.current:
                check("recovery", checks.recovery)
        if stages_ok and check("ui", checks.message_ui):
            report["ui"] = "passed"
    check("files", archive.verify_files)
    if not report["errors"] and all(report[key] == "passed" for key in ("ui", "api", "database", "cleanup")):
        report.update(status="passed", next_action="archive_only")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--root", type=Path, help="Authorized private archive root (default artifacts/ios-run)")
    parser.add_argument("--manifest", type=Path, help="Explicit manifest.json inside the selected root")
    args = parser.parse_args()
    result = inspect_run(args.run_id, root=args.root, manifest_path=args.manifest)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
