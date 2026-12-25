"""Bounded observation-bound guest UI actions through Maestro CLI."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import select
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.device_lock import DeviceBusy, claim_devices, device_fds, validate as validate_device
from scripts.run_manifest import ManifestError, validate_junit_case
DEFAULT_FLOW_APP_ID = "host.exp.Exponent"
FOLLOW_MARKER = "关注内容需要登录"
MESSAGE_MARKER = "登录后可以查看通知、私信和好友消息请求。"
LOGIN_TITLE = "登录网球账户"
FOLLOW_ACTION = "去登录"
CLOSE_ACTION = "关闭登录"
JOURNAL_LABELS = ("记录练习", "记录比赛", "记录课程")
JOURNAL_GOALS = {"practice": "记录练习", "match": "记录比赛", "lesson": "记录课程"}
JOURNAL_GATE = {"记录练习": "记录练习需要登录后继续", "记录比赛": "记录比赛需要登录后继续",
                "记录课程": "记录课程需要登录后继续"}
JOURNAL_CATEGORIES = frozenset(JOURNAL_LABELS)
JOURNAL_DIALOG_TITLE = "需要登录"
JOURNAL_OPTIONS_TITLE = "先选择这次记录的类型"


def journal_category(text):
    category = text.split("，", 1)[0]
    return category if category in JOURNAL_CATEGORIES else None


class AgentStepError(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def walk(node, path=()):
    if isinstance(node, dict):
        yield path, node
        for index, child in enumerate(node.get("children", [])):
            yield from walk(child, path + (index,))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from walk(child, path + (index,))


def attrs(node):
    value = node.get("attributes")
    return value if isinstance(value, dict) else node


def labels(tree):
    values = []
    for path, node in walk(tree):
        value = attrs(node)
        text = value.get("accessibilityText")
        if isinstance(text, str) and text:
            values.append({"path": ".".join(map(str, path)), "label": text,
                           "enabled": value.get("enabled") in (True, "true"), "bounds": value.get("bounds")})
    return values


def classify(tree):
    texts = [item["label"] for item in labels(tree)]
    if not texts:
        return "empty_tree"
    if "Bottom Sheet" in texts:
        return "host_overlay"
    if MESSAGE_MARKER in texts:
        return "wrong_page_messages"
    if LOGIN_TITLE in texts or JOURNAL_DIALOG_TITLE in texts:
        return "login"
    if FOLLOW_MARKER in texts:
        return "follow_gate"
    # XCTest can expose the same heading on both a Text node and its parent.
    if JOURNAL_OPTIONS_TITLE in texts and any(journal_category(text) for text in texts):
        return "journal_options"
    if "推荐" in texts and "关注" in texts and "附近" in texts:
        return "home_feed"
    return "unexpected_page"


def candidates(tree, state, *, run_id="", observation_number=0, task="navigation"):
    values = labels(tree)
    if task == "journal":
        if state != "journal_options":
            return []
        choices = [item for item in values if journal_category(item["label"])]
        if len(choices) == 3:
            # Rotate the accessibility order per observation/run while retaining every visible choice.
            random.Random(f"{run_id}:{observation_number}").shuffle(choices)
        return choices
    target = "关注" if state == "home_feed" else FOLLOW_ACTION if state == "follow_gate" else CLOSE_ACTION if state == "login" else None
    return [item for item in values if item["label"] == target] if target else []


def observe(tree, *, device, run_id, path, observation_number=0, task="navigation", goal=None):
    state = classify(tree)
    choices = candidates(tree, state, run_id=run_id, observation_number=observation_number, task=task)
    landmarks = {FOLLOW_MARKER, MESSAGE_MARKER, LOGIN_TITLE, "需要登录", "先看看",
                 FOLLOW_ACTION, CLOSE_ACTION, "推荐", "关注", "附近", "打开创建菜单",
                 "创建网球日记", JOURNAL_OPTIONS_TITLE, "首页, tab, 1 of 5", "训练, tab, 2 of 5",
                 "消息, tab, 4 of 5", "我的, tab, 5 of 5", *JOURNAL_LABELS,
                 *JOURNAL_GATE.values()}
    stable = [{"path": item["path"], "label": item["label"], "enabled": item["enabled"]}
              for item in labels(tree) if item["label"] in landmarks
              or any(item["label"].startswith(label + "，") for label in JOURNAL_LABELS)]
    semantic = json.dumps({"anchor": state, "landmarks": stable,
                           "candidates": sorted({(item["path"], item["label"], item["enabled"])
                                                 for item in choices})},
                          ensure_ascii=False, separators=(",", ":"))
    fingerprint = hashlib.sha256(semantic.encode("utf-8")).hexdigest()[:24]
    return {"run_id": run_id, "observation_id": str(uuid4()), "page_fingerprint": fingerprint,
            "observed_at": now(), "device_alias": os.environ.get("IOS_DEVICE_ALIAS", "Tennis-AutoTest-Guest"),
            "device_id": device, "anchor": state, "task": task, "goal": goal,
            "candidates": [{"index": i, **item} for i, item in enumerate(choices)],
            "candidate_count": len(choices), "tree": path.name}


def _maestro(env):
    return env.get("MAESTRO_BIN") or "maestro"


def require_single_booted_simulator(device, env):
    # Maestro 2.14's standalone hierarchy can reuse another simulator's XCTest
    # listener despite --device. Per-UDID locks cannot verify that listener.
    try:
        inventory = subprocess.run(["xcrun", "simctl", "list", "devices", "booted", "--json"],
                                   cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, check=True)
        devices = json.loads(inventory.stdout)["devices"]
        booted = {entry["udid"].upper() for entries in devices.values() for entry in entries
                  if entry.get("state") == "Booted"}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        raise AgentStepError("simulator_inventory_unverified") from None
    if booted != {device.upper()}:
        raise AgentStepError("single_booted_simulator_required")


def preflight(device, env):
    app_repo, port = env.get("APP_REPO"), env.get("IOS_METRO_PORT", "8003")
    if not app_repo:
        raise AgentStepError("app_repo_missing")
    try:
        resolved = subprocess.run(["node", str(ROOT / "scripts/ios-target.cjs"), app_repo, "expo-go", port],
                                  cwd=ROOT, env=env, capture_output=True, text=True, timeout=20, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        raise AgentStepError("device_or_project_preflight_failed") from None
    if resolved != DEFAULT_FLOW_APP_ID:
        raise AgentStepError("device_or_project_identity_mismatch")
    require_single_booted_simulator(device, env)


def hierarchy_timeout_seconds(env):
    raw = env.get("MAESTRO_DRIVER_STARTUP_TIMEOUT")
    if raw is None:
        return 180
    if not isinstance(raw, str) or not raw.isdecimal():
        raise AgentStepError("invalid_driver_startup_timeout")
    startup_ms = int(raw)
    if not 1000 <= startup_ms <= 600000:
        raise AgentStepError("invalid_driver_startup_timeout")
    return (startup_ms + 999) // 1000 + 60


def capture_hierarchy(device, output, env, timeout=None):
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    timeout = hierarchy_timeout_seconds(env) if timeout is None else timeout
    try:
        result = subprocess.run([_maestro(env), "--device", device, "hierarchy", "--no-ansi", "--no-reinstall-driver"],
                                cwd=ROOT, env=env, capture_output=True, timeout=timeout, pass_fds=device_fds())
    except subprocess.TimeoutExpired as error:
        diagnostics = {"failure": "hierarchy_timeout", "timeout_seconds": timeout,
                       "driver_startup_timeout_ms": env.get("MAESTRO_DRIVER_STARTUP_TIMEOUT")}
        for channel, content in (("stdout", error.stdout), ("stderr", error.stderr)):
            if content:
                path = output.with_suffix(f".timeout.{channel}.log")
                path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8", "replace"))
                os.chmod(path, 0o600)
                diagnostics[f"{channel}_file"] = path.name
        metadata = output.with_suffix(".timeout.json")
        metadata.write_text(json.dumps(diagnostics, ensure_ascii=False) + "\n", encoding="utf-8")
        os.chmod(metadata, 0o600)
        raise AgentStepError("hierarchy_timeout") from None
    if result.returncode:
        output.with_suffix(".stderr.log").write_bytes(result.stderr[-8192:])
        raise AgentStepError("hierarchy_failed")
    try:
        tree = json.loads(result.stdout)
    except json.JSONDecodeError:
        output.with_suffix(".stderr.log").write_bytes(result.stdout[-8192:])
        raise AgentStepError("hierarchy_invalid_json") from None
    output.write_bytes(result.stdout)
    os.chmod(output, 0o600)
    return result.stdout, tree


def capture_screenshot(device, output, env, timeout=60):
    try:
        result = subprocess.run(["xcrun", "simctl", "io", device, "screenshot", str(output)],
                                cwd=ROOT, env=env, capture_output=True, timeout=timeout, pass_fds=device_fds())
    except subprocess.TimeoutExpired:
        raise AgentStepError("screenshot_timeout") from None
    if result.returncode != 0 or not output.is_file():
        raise AgentStepError("screenshot_failed")
    os.chmod(output, 0o600)


def _validate_step_junit(junit, flow, device):
    # Maestro may report the file relative to its working directory even for absolute CLI arguments.
    expected = flow.relative_to(ROOT) if flow.is_relative_to(ROOT) else flow
    try:
        if junit.is_symlink() or not junit.is_file() or junit.stat().st_size > 1024 * 1024:
            raise AgentStepError("step_junit_missing_or_invalid")
        os.chmod(junit, 0o600)
        content = junit.read_bytes()
        validate_junit_case(content, flow.stem, str(expected), device=device)
    except (OSError, ManifestError) as error:
        raise AgentStepError("step_junit_missing_or_invalid") from error
    return hashlib.sha256(content).hexdigest()


def _run_single_tap(device, label, env, output, timeout=None):
    timeout = hierarchy_timeout_seconds(env) if timeout is None else timeout
    flow = output.with_suffix(".yaml")
    junit = output.with_suffix(".junit.xml")
    selector = json.dumps(f"^{re.escape(label)}$", ensure_ascii=False)
    flow.write_text(f"appId: {DEFAULT_FLOW_APP_ID}\n---\n- tapOn: {selector}\n", encoding="utf-8")
    os.chmod(flow, 0o600)
    try:
        result = subprocess.run([_maestro(env), "test", "--device", device, "--debug-output", str(output.parent / "debug"),
                                 "--flatten-debug-output", "--test-output-dir", str(output.parent / "screenshots"),
                                 "--format", "junit", "--output", str(junit), str(flow)],
                                cwd=ROOT, env=env, capture_output=True, timeout=timeout, pass_fds=device_fds())
    except subprocess.TimeoutExpired:
        raise AgentStepError("tap_timeout") from None
    output.with_suffix(".maestro.log").write_bytes((result.stdout + result.stderr)[-32768:])
    if result.returncode:
        raise AgentStepError("tap_failed")
    return {"return_code": result.returncode, "label": label,
            "flow": flow.name, "flow_sha256": hashlib.sha256(flow.read_bytes()).hexdigest(),
            "junit": junit.name, "junit_sha256": _validate_step_junit(junit, flow, device)}


def wait_for_home_page(device, artifacts, env):
    """Wait for the app's semantic home anchor before creating the first Agent observation."""
    flow = artifacts / "startup-home.yaml"
    flow.write_text("appId: host.exp.Exponent\n---\n- runFlow:\n    when:\n      visible: '^Continue$'\n    commands:\n      - tapOn: '^Continue$'\n- extendedWaitUntil:\n    visible: '^推荐$'\n    timeout: 90000\n- assertNotVisible: '^Bottom Sheet$'\n", encoding="utf-8")
    os.chmod(flow, 0o600)
    output = artifacts / "startup-home.junit.xml"
    log = artifacts / "startup-home.maestro.log"
    timeout = hierarchy_timeout_seconds(env) + 120
    try:
        result = subprocess.run([_maestro(env), "test", "--device", device,
                                 "--debug-output", str(artifacts / "startup-home-debug"),
                                 "--flatten-debug-output", "--test-output-dir", str(artifacts / "startup-home-screenshots"),
                                 "--format", "junit", "--output", str(output), str(flow)],
                                cwd=ROOT, env=env, capture_output=True, timeout=timeout,
                                pass_fds=device_fds())
    except subprocess.TimeoutExpired as error:
        for suffix, content in ((".stdout.log", error.stdout), (".stderr.log", error.stderr)):
            if content:
                path = artifacts / f"startup-home.timeout{suffix}"
                path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8", "replace"))
                os.chmod(path, 0o600)
        raise AgentStepError("home_startup_timeout") from None
    log.write_bytes((result.stdout + result.stderr)[-32768:])
    os.chmod(log, 0o600)
    if result.returncode != 0:
        raise AgentStepError("home_startup_not_ready")
    _validate_step_junit(output, flow, device)


def read_decision(timeout=120, stream=None):
    stream = sys.stdin if stream is None else stream
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError):
        line = stream.readline()
    else:
        # A partial stdin line must not keep the runner (and device lock) forever.
        deadline = time.monotonic() + timeout
        line = bytearray()
        while len(line) < 8192:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
                raise AgentStepError("decision_timeout")
            value = os.read(fd, 1)
            if value == b"\n":
                break
            if not value:
                if line:
                    raise AgentStepError("decision_input_incomplete")
                break
            line.extend(value)
        else:
            raise AgentStepError("decision_too_large")
    if not line:
        raise AgentStepError("decision_input_closed")
    try:
        value = json.loads(line)
    except (ValueError, TypeError):
        raise AgentStepError("invalid_decision") from None
    if not isinstance(value, dict):
        raise AgentStepError("invalid_decision")
    return value


def decision_timeout_seconds(env):
    raw = env.get("AUTOTEST_AGENT_DECISION_TIMEOUT_SECONDS", "600")
    try:
        seconds = int(raw)
    except (TypeError, ValueError):
        raise AgentStepError("invalid_decision_timeout") from None
    if not 30 <= seconds <= 900:
        raise AgentStepError("invalid_decision_timeout")
    return seconds


def validate_decision(value, observation, request_id, device):
    expected = {"request_id": request_id, "observation_id": observation["observation_id"],
                "device_id": device, "page_fingerprint": observation["page_fingerprint"]}
    if observation["task"] == "journal":
        expected["run_id"] = observation["run_id"]
    if any(value.get(key) != expected_value for key, expected_value in expected.items()):
        raise AgentStepError("decision_identity_mismatch")
    index = value.get("candidate")
    if type(index) is not int or not 0 <= index < len(observation["candidates"]):
        raise AgentStepError("invalid_candidate")
    selected = observation["candidates"][index]
    if value.get("label") != selected["label"] or not selected["enabled"]:
        raise AgentStepError("candidate_label_or_state_mismatch")
    return selected


def run_interactive(device, artifacts, env, *, task="navigation", goal=None):
    request_id, run_id = str(uuid4()), uuid4().hex[:12]
    artifacts.mkdir(parents=True, exist_ok=False, mode=0o700)
    os.chmod(artifacts, 0o700)
    transcript = artifacts / "transcript.jsonl"
    dispatched = 0

    def event(value):
        value.setdefault("request_id", request_id)
        value.setdefault("run_id", run_id)
        value.setdefault("device_id", device)
        value.setdefault("task", task)
        value.setdefault("goal", goal)
        value.setdefault("at", now())
        with transcript.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(value, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        print(json.dumps(value, ensure_ascii=False), flush=True)

    try:
        device = validate_device("ios", device)
    except ValueError:
        event({"type": "stop", "failure": "invalid_simulator_id", "error_clicks": 0})
        return 1
    if not artifacts.parent.is_dir():
        raise AgentStepError("artifact_parent_missing")
    lock = claim_devices("ios", [device], request_id=request_id)
    try:
        lock.__enter__()
    except DeviceBusy:
        event({"type": "stop", "failure": "device_already_claimed", "error_clicks": 0})
        return 1

    def decide_and_act(current, step):
        nonlocal dispatched
        needed = 3 if task == "journal" else 1
        categories = {journal_category(item["label"]) for item in current["candidates"]}
        invalid_journal = task == "journal" and categories != JOURNAL_CATEGORIES
        if (current["candidate_count"] != needed or any(not item["enabled"] for item in current["candidates"])
                or invalid_journal):
            raise AgentStepError("candidate_set_missing_ambiguous_or_disabled")
        started_wait = time.monotonic()
        decision = read_decision(timeout=decision_timeout_seconds(env))
        selected = validate_decision(decision, current, request_id, device)
        event({"type": "decision", "observation_id": current["observation_id"],
               "page_fingerprint": current["page_fingerprint"], "candidate": selected["index"],
               "label": selected["label"], "decision_wait_ms": round((time.monotonic() - started_wait) * 1000)})
        fresh_path = artifacts / f"observation-{step:03d}-fresh.json"
        _, fresh_tree = capture_hierarchy(device, fresh_path, env)
        fresh = observe(fresh_tree, device=device, run_id=run_id, path=fresh_path,
                        observation_number=step * 2, task=task, goal=goal)
        event({"type": "fresh_observation_check", "source_observation_id": current["observation_id"],
               "fresh_observation_id": fresh["observation_id"], "page_fingerprint": fresh["page_fingerprint"],
               "assertion": fresh["page_fingerprint"] == current["page_fingerprint"]})
        if fresh["page_fingerprint"] != current["page_fingerprint"]:
            raise AgentStepError("stale_page_fingerprint")
        if env.get("APP_REPO"):
            require_single_booted_simulator(device, env)
        started = time.monotonic()
        dispatched += 1
        event({"type": "action_intent", "observation_id": current["observation_id"],
               "fresh_observation_id": fresh["observation_id"], "label": selected["label"],
               "action_number": dispatched, "outcome": "unknown_until_observed"})
        try:
            action = _run_single_tap(device, selected["label"], env, artifacts / f"step-{step:03d}")
            event({"type": "action_dispatched", "observation_id": current["observation_id"],
                   "page_fingerprint": current["page_fingerprint"], "choice": selected["index"],
                   "action": action, "action_number": dispatched})
            after_path = artifacts / f"observation-{step:03d}-after.json"
            _, after_tree = capture_hierarchy(device, after_path, env)
            capture_screenshot(device, artifacts / f"step-{step:03d}-after.png", env)
            after = observe(after_tree, device=device, run_id=run_id, path=after_path, task=task, goal=goal)
            event({"type": "post_action_observation", "observation_id": after["observation_id"],
                   "page_fingerprint": after["page_fingerprint"], "anchor": after["anchor"],
                   "tree": after_path.name, "screenshot": f"step-{step:03d}-after.png",
                   "duration_ms": round((time.monotonic() - started) * 1000)})
            return selected, after, after_tree
        except AgentStepError as error:
            event({"type": "stop", "failure": str(error), "duration_ms": round((time.monotonic() - started) * 1000),
                   "actions_dispatched": dispatched, "action_outcome": "unknown_after_dispatch", "error_clicks": 0})
            raise

    def cancel_login_and_restore(after, after_tree):
        nonlocal dispatched
        cancel = [item for item in labels(after_tree) if item["label"] == "先看看"]
        if len(cancel) != 1 or not cancel[0]["enabled"]:
            raise AgentStepError("login_cancel_candidate_missing_or_ambiguous")
        cancel_fresh_path = artifacts / "observation-002-cancel-fresh.json"
        _, cancel_fresh_tree = capture_hierarchy(device, cancel_fresh_path, env)
        cancel_fresh = observe(cancel_fresh_tree, device=device, run_id=run_id,
                               path=cancel_fresh_path, task=task, goal=goal)
        event({"type": "fresh_observation_check", "source_observation_id": after["observation_id"],
               "fresh_observation_id": cancel_fresh["observation_id"],
               "page_fingerprint": cancel_fresh["page_fingerprint"],
               "assertion": cancel_fresh["page_fingerprint"] == after["page_fingerprint"],
               "action": "cancel_login", "action_number": dispatched + 1})
        if cancel_fresh["page_fingerprint"] != after["page_fingerprint"]:
            raise AgentStepError("stale_page_before_cancel")
        if env.get("APP_REPO"):
            require_single_booted_simulator(device, env)
        started = time.monotonic()
        dispatched += 1
        action_number = dispatched
        event({"type": "action_intent", "observation_id": after["observation_id"],
               "fresh_observation_id": cancel_fresh["observation_id"], "label": "先看看",
               "action_number": action_number, "outcome": "unknown_until_observed"})
        try:
            action = _run_single_tap(device, "先看看", env, artifacts / "step-002-cancel")
            event({"type": "action_dispatched", "observation_id": after["observation_id"],
                   "fresh_observation_id": cancel_fresh["observation_id"],
                   "page_fingerprint": after["page_fingerprint"], "choice": None,
                   "action": action, "action_number": action_number})
            restored_path = artifacts / "observation-003-restored.json"
            _, restored_tree = capture_hierarchy(device, restored_path, env)
            capture_screenshot(device, artifacts / "step-002-cancel-after.png", env)
            restored = observe(restored_tree, device=device, run_id=run_id, path=restored_path,
                               task=task, goal=goal)
            event({"type": "post_action_observation", "observation_id": restored["observation_id"],
                   "source_observation_id": after["observation_id"],
                   "fresh_observation_id": cancel_fresh["observation_id"],
                   "page_fingerprint": restored["page_fingerprint"], "anchor": restored["anchor"],
                   "tree": restored_path.name, "screenshot": "step-002-cancel-after.png",
                   "duration_ms": round((time.monotonic() - started) * 1000),
                   "action_number": action_number})
            return restored, restored_tree
        except AgentStepError as error:
            event({"type": "stop", "failure": str(error),
                   "duration_ms": round((time.monotonic() - started) * 1000),
                   "actions_dispatched": dispatched,
                   "action_outcome": "unknown_after_dispatch", "error_clicks": 0})
            raise

    try:
        preflight(device, env)
        if task == "navigation" and env.get("APP_REPO"):
            wait_started = time.monotonic()
            wait_for_home_page(device, artifacts, env)
            event({"type": "home_startup_gate", "assertion": "^推荐$ visible",
                   "duration_ms": round((time.monotonic() - wait_started) * 1000),
                   "junit": "startup-home.junit.xml", "maestro_log": "startup-home.maestro.log"})
        first_path = artifacts / "observation-000.json"
        screenshot_failure = None
        try:
            capture_screenshot(device, artifacts / "observation-000.png", env)
        except AgentStepError as error:
            screenshot_failure = str(error)
        _, first_tree = capture_hierarchy(device, first_path, env)
        current = observe(first_tree, device=device, run_id=run_id, path=first_path,
                          observation_number=0, task=task, goal=goal)
        event({**current, "type": "observation"})
        event({"type": "pre_observation_screenshot_failed", "failure": screenshot_failure}
              if screenshot_failure else
              {"type": "pre_observation_screenshot", "screenshot": "observation-000.png"})

        if task == "navigation":
            if current["anchor"] != "home_feed":
                raise AgentStepError(f"homepage_start_required:{current['anchor']}")
            expected_states = (("home_feed", "关注", "follow_gate"),
                               ("follow_gate", FOLLOW_ACTION, "login"),
                               ("login", CLOSE_ACTION, "follow_gate"))
            for step, (anchor, expected_label, expected_after) in enumerate(expected_states, 1):
                if current["anchor"] != anchor:
                    raise AgentStepError(f"unexpected_navigation_state:{current['anchor']}")
                selected, after, _ = decide_and_act(current, step)
                passed = selected["label"] == expected_label and after["anchor"] == expected_after
                event({"type": "navigation_verification", "step": step, "selected_label": selected["label"],
                       "after_anchor": after["anchor"], "assertion": passed,
                       "failure": None if passed else "postcondition_failed"})
                if not passed:
                    return 1
                if step < len(expected_states):
                    current = after
                    event({**current, "type": "observation"})
            event({"type": "passed", "actions_dispatched": dispatched, "error_clicks": 0,
                   "task": task, "start_anchor": "home_feed", "end_anchor": "follow_gate"})
            return 0

        if current["anchor"] != "journal_options":
            raise AgentStepError(f"journal_options_not_visible:{current['anchor']}")
        selected, after, after_tree = decide_and_act(current, 1)
        expected_label = JOURNAL_GOALS.get(goal)
        target_gate = JOURNAL_GATE.get(expected_label)
        after_labels = [item["label"] for item in labels(after_tree)]
        gate_visible = set(after_labels).intersection(JOURNAL_GATE.values()) == {target_gate}
        login_title_visible = JOURNAL_DIALOG_TITLE in after_labels
        correct = journal_category(selected["label"]) == expected_label
        passed = correct and gate_visible and login_title_visible and after["anchor"] == "login"
        event({"type": "journal_verification", "goal": goal, "selected_label": selected["label"],
               "first_choice_correct": correct, "error_clicks": int(not correct),
               "expected_label": expected_label, "expected_gate": target_gate,
               "expected_title": JOURNAL_DIALOG_TITLE, "actions_dispatched": dispatched,
               "gate_visible": gate_visible, "login_title_visible": login_title_visible,
               "assertion": passed,
               "failure": None if passed else "selection_or_login_gate_mismatch"})
        if not passed:
            return 1
        restored, _ = cancel_login_and_restore(after, after_tree)
        restored_categories = {journal_category(item["label"]) for item in restored["candidates"]}
        restored_ok = (restored["anchor"] == "journal_options"
                       and restored["candidate_count"] == 3
                       and restored_categories == JOURNAL_CATEGORIES
                       and all(item["enabled"] for item in restored["candidates"]))
        event({"type": "journal_cancel_verification", "assertion": restored_ok,
               "restored_categories": sorted(restored_categories),
               "expected_categories": sorted(JOURNAL_CATEGORIES),
               "actions_dispatched": dispatched,
               "failure": None if restored_ok else "journal_page_not_restored"})
        if not restored_ok:
            return 1
        event({"type": "passed", "actions_dispatched": dispatched, "error_clicks": 0,
               "task": task, "goal": goal, "selected_label": selected["label"]})
        return 0
    except AgentStepError as error:
        event({"type": "stop", "failure": str(error), "actions_attempted": dispatched,
               "actions_dispatched": dispatched})
        return 1
    finally:
        lock.__exit__(None, None, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--artifacts", required=True, type=Path)
    parser.add_argument("--task", choices=("navigation", "journal"), default="navigation")
    parser.add_argument("--goal", choices=tuple(JOURNAL_GOALS), help="Natural-language evaluator target for a journal run.")
    args = parser.parse_args()
    os.umask(0o077)
    if args.task == "journal" and not args.goal:
        parser.error("--task journal requires --goal")
    try:
        return run_interactive(args.device, args.artifacts.expanduser().resolve(), dict(os.environ),
                               task=args.task, goal=args.goal)
    except (AgentStepError, FileExistsError, OSError) as error:
        print(f"agent_cli_step stopped ({type(error).__name__}: {error})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
