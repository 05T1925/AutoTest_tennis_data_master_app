"""Bounded, observation-driven iOS guest navigation through Maestro CLI."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl, hashlib, json, os, re, subprocess, sys, time
from pathlib import Path
from uuid import uuid4
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FLOW_APP_ID = "host.exp.Exponent"
FOLLOW_MARKER = "关注内容需要登录"
MESSAGE_MARKER = "登录后可以查看通知、私信和好友消息请求。"
LOGIN_TITLE = "登录网球账户"
FOLLOW_ACTION = "去登录"
CLOSE_ACTION = "关闭登录"
class AgentStepError(RuntimeError): pass
def now(): return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
def walk(node, path=()):
    if isinstance(node, dict):
        yield path, node
        for i, child in enumerate(node.get("children", [])): yield from walk(child, path + (i,))
    elif isinstance(node, list):
        for i, child in enumerate(node): yield from walk(child, path + (i,))
def attrs(node):
    value = node.get("attributes")
    return value if isinstance(value, dict) else node
def labels(tree):
    result=[]
    for path,node in walk(tree):
        value=attrs(node); text=value.get("accessibilityText")
        if isinstance(text,str) and text:
            result.append({"path":".".join(map(str,path)),"label":text,"enabled":value.get("enabled") in (True,"true"),"bounds":value.get("bounds")})
    return result
def classify(tree):
    texts=[x["label"] for x in labels(tree)]
    if not texts: return "empty_tree"
    if MESSAGE_MARKER in texts: return "wrong_page_messages"
    if LOGIN_TITLE in texts: return "login"
    if FOLLOW_MARKER in texts: return "follow_gate"
    if "推荐" in texts and "关注" in texts and "附近" in texts: return "home_feed"
    return "unexpected_page"
def candidates(tree,state):
    target="关注" if state=="home_feed" else FOLLOW_ACTION if state=="follow_gate" else CLOSE_ACTION if state=="login" else None
    return [x for x in labels(tree) if x["label"]==target] if target else []
def observe(tree_bytes,tree,*,device,run_id,path):
    state=classify(tree); choices=candidates(tree,state)
    stable=[]
    for item in labels(tree):
        text=item["label"]
        if text in {"Expo Go", "Toolbar"} or text.startswith("Horizontal scroll bar,"):
            continue
        if re.fullmatch(r"\d{1,2}:\d{2}|蜂窝网络|Wi-Fi|电池电量\d+%", text):
            continue
        stable.append({"path":item["path"],"label":text,"enabled":item["enabled"]})
    semantic=json.dumps(stable,ensure_ascii=False,separators=(",",":"))
    observation_id=hashlib.sha256(semantic.encode("utf-8")).hexdigest()[:24]
    return {"run_id":run_id,"observation_id":observation_id,"observed_at":now(),"device_alias":device,"anchor":state,"candidates":[{"index":i,**x} for i,x in enumerate(choices)],"candidate_count":len(choices),"tree":path.name}
def _maestro(env): return env.get("MAESTRO_BIN") or "maestro"
def preflight(device,env):
    app_repo=env.get("APP_REPO"); port=env.get("IOS_METRO_PORT","8003")
    if not app_repo: raise AgentStepError("app_repo_missing")
    try:
        resolved=subprocess.run(["node",str(ROOT/"scripts/ios-target.cjs"),app_repo,"expo-go",port],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20,check=True).stdout.strip()
        devices=json.loads(subprocess.run(["xcrun","simctl","list","devices","--json"],cwd=ROOT,env=env,capture_output=True,text=True,timeout=30,check=True).stdout)
    except (OSError,subprocess.SubprocessError,json.JSONDecodeError): raise AgentStepError("device_or_project_preflight_failed") from None
    state=next((item.get("state") for group in devices.get("devices",{}).values() for item in group if item.get("udid")==device and item.get("isAvailable") is True),None)
    if resolved!=DEFAULT_FLOW_APP_ID or state!="Booted": raise AgentStepError("device_or_project_identity_mismatch")
def _page_summary(tree):
    values=[item["label"] for item in labels(tree)]
    return ",".join(value for value in ("推荐","关注","附近","创建","消息","我的","登录网球账户") if value in values)
def capture_hierarchy(device,output,env,timeout=180):
    output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    try: result=subprocess.run([_maestro(env),"--device",device,"hierarchy","--no-ansi","--no-reinstall-driver"],cwd=ROOT,env=env,capture_output=True,timeout=timeout)
    except subprocess.TimeoutExpired: raise AgentStepError("hierarchy_timeout") from None
    if result.returncode: output.with_suffix(".stderr.log").write_bytes(result.stderr[-8192:]); raise AgentStepError("hierarchy_failed")
    try: tree=json.loads(result.stdout)
    except json.JSONDecodeError: output.with_suffix(".stderr.log").write_bytes(result.stdout[-8192:]); raise AgentStepError("hierarchy_invalid_json") from None
    output.write_bytes(result.stdout); os.chmod(output,0o600); return result.stdout,tree
def capture_screenshot(device,output,env,timeout=60):
    try: result=subprocess.run(["xcrun","simctl","io",device,"screenshot",str(output)],cwd=ROOT,env=env,capture_output=True,timeout=timeout)
    except subprocess.TimeoutExpired: raise AgentStepError("screenshot_timeout") from None
    if result.returncode!=0 or not output.is_file(): raise AgentStepError("screenshot_failed")
    os.chmod(output,0o600)
def _run_single_tap(device,label,screenshot_name,env,output,timeout=300):
    flow=output.with_suffix(".yaml"); flow.write_text(f"appId: {DEFAULT_FLOW_APP_ID}\n---\n- tapOn: '^{re.escape(label)}$'\n",encoding="utf-8"); os.chmod(flow,0o600)
    # The test process detaches/restarts XCTest between flows on iOS. Use the
    # single-step flow only for the one allowed tap, then inspect immediately.
    # A separate read-only screenshot command retains visual evidence without
    # keeping the driver attached through a second flow action.
    try: result=subprocess.run([_maestro(env),"test","--device",device,"--debug-output",str(output.parent/"debug"),"--flatten-debug-output","--test-output-dir",str(output.parent/"screenshots"),str(flow)],cwd=ROOT,env=env,capture_output=True,timeout=timeout)
    except subprocess.TimeoutExpired: raise AgentStepError("tap_timeout") from None
    output.with_suffix(".maestro.log").write_bytes((result.stdout+result.stderr)[-32768:])
    if result.returncode: raise AgentStepError("tap_failed")
    return {"return_code":result.returncode,"label":label}
@contextmanager
def device_lock(path):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with path.open("a+") as handle:
        os.chmod(path,0o600)
        try: fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise AgentStepError("device_already_claimed") from None
        try: yield
        finally: fcntl.flock(handle.fileno(),fcntl.LOCK_UN)
def run_interactive(device,artifacts,env):
    request_id=str(uuid4()); run_id=uuid4().hex[:12]; artifacts.mkdir(parents=True,exist_ok=False,mode=0o700); os.chmod(artifacts,0o700); transcript=artifacts/"transcript.jsonl"; dispatched=0
    def event(value):
        value.setdefault("request_id",request_id); value.setdefault("run_id",run_id); value.setdefault("at",now())
        with transcript.open("a",encoding="utf-8") as handle: handle.write(json.dumps(value,ensure_ascii=False)+"\n")
        print(json.dumps(value,ensure_ascii=False),flush=True)
    if not re.fullmatch(r"[0-9A-Fa-f-]{36}", device):
        event({"type":"stop","failure":"invalid_simulator_id","error_clicks":0}); return 1
    if not artifacts.parent.is_dir(): raise AgentStepError("artifact_parent_missing")
    with device_lock(artifacts.parent/f"{device}.lock"):
        try:
            preflight(device,env)
            first=artifacts/"observation-000.json"; raw,tree=capture_hierarchy(device,first,env); current=observe(raw,tree,device=env.get("IOS_DEVICE_ALIAS","Tennis-AutoTest-Guest"),run_id=run_id,path=first); event({**current,"type":"observation","page_summary":_page_summary(tree)}); step=0
            while True:
                if current["anchor"] not in ("home_feed","follow_gate","login"):
                    if current["anchor"]=="unexpected_page" and "推荐" in _page_summary(tree) and "登录" not in _page_summary(tree):
                        event({"type":"setup_action","action":"open_follow_tab","source":"registered_guest_flow","reason":"the approved task requires the Follow page as its start anchor"})
                        setup_path=artifacts/"setup-follow.yaml"; setup_path.write_text(f"appId: {DEFAULT_FLOW_APP_ID}\n---\n- tapOn: '^关注$'\n",encoding="utf-8"); os.chmod(setup_path,0o600)
                        try: subprocess.run([_maestro(env),"test","--device",device,str(setup_path)],cwd=ROOT,env=env,capture_output=True,timeout=300,check=True)
                        except (OSError,subprocess.SubprocessError): event({"type":"stop","failure":"start_anchor_setup_failed","actions_dispatched":0}); return 1
                        step+=1; fresh=artifacts/f"observation-{step:03d}.json"; raw,tree=capture_hierarchy(device,fresh,env); current=observe(raw,tree,device=env.get("IOS_DEVICE_ALIAS","Tennis-AutoTest-Guest"),run_id=run_id,path=fresh); event({**current,"type":"observation","page_summary":_page_summary(tree),"source":"registered_start_anchor_setup"})
                        if current["anchor"]!="follow_gate": event({"type":"stop","failure":"start_anchor_setup_not_verified","actions_dispatched":0}); return 1
                    else: event({"type":"stop","failure":current["anchor"],"error_clicks":0}); return 1
                expected="关注" if current["anchor"]=="home_feed" else FOLLOW_ACTION if current["anchor"]=="follow_gate" else CLOSE_ACTION
                if current["candidate_count"]!=1 or not current["candidates"][0]["enabled"]:
                    event({"type":"stop","failure":"ambiguous_or_disabled_candidate","error_clicks":0}); return 1
                decision_started=time.monotonic(); line=sys.stdin.readline()
                if not line: event({"type":"stop","failure":"decision_input_closed","error_clicks":0}); return 1
                try: index=json.loads(line)["candidate"]
                except (ValueError,TypeError,KeyError,json.JSONDecodeError): event({"type":"stop","failure":"invalid_decision","error_clicks":0}); return 1
                if type(index) is not int or index!=0: event({"type":"stop","failure":"out_of_range_decision","error_clicks":0}); return 1
                event({"type":"decision","observation_id":current["observation_id"],"candidate":index,"decision_wait_ms":round((time.monotonic()-decision_started)*1000)})
                fresh_path=artifacts/f"observation-{step+1:03d}.json"; fresh_raw,fresh_tree=capture_hierarchy(device,fresh_path,env); fresh=observe(fresh_raw,fresh_tree,device=env.get("IOS_DEVICE_ALIAS","Tennis-AutoTest-Guest"),run_id=run_id,path=fresh_path)
                if fresh["observation_id"]!=current["observation_id"]: event({"type":"stop","failure":"stale_observation","old":current["observation_id"],"new":fresh["observation_id"],"error_clicks":0}); return 1
                started=time.monotonic(); action_attempted=True
                try:
                    action=_run_single_tap(device,expected,f"step-{step+1}",env,artifacts/f"step-{step+1:03d}")
                    dispatched+=1
                    event({"type":"action_dispatched","observation_id":current["observation_id"],"anchor":current["anchor"],"choice":0,"action":action,"action_number":dispatched})
                    after_path=artifacts/f"observation-{step+1:03d}-after.json"
                    after_raw,after_tree=capture_hierarchy(device,after_path,env)
                    capture_screenshot(device,artifacts/f"step-{step+1:03d}-after.png",env)
                    after=observe(after_raw,after_tree,device=env.get("IOS_DEVICE_ALIAS","Tennis-AutoTest-Guest"),run_id=run_id,path=after_path)
                except AgentStepError as error:
                    event({"type":"stop","failure":str(error),"duration_ms":round((time.monotonic()-started)*1000),"actions_dispatched":dispatched,"action_outcome":"unknown_after_dispatch" if action_attempted else "not_dispatched","error_clicks":0}); return 1
                assertion=(expected=="关注" and after["anchor"]=="follow_gate") or (expected==FOLLOW_ACTION and after["anchor"]=="login") or (expected==CLOSE_ACTION and after["anchor"]=="follow_gate")
                event({"type":"post_observation","after_observation_id":after["observation_id"],"after_anchor":after["anchor"],"assertion":assertion,"duration_ms":round((time.monotonic()-started)*1000),"failure":None if assertion else "postcondition_failed"})
                if not assertion: return 1
                event({"type":"observation",**after})
                if expected == CLOSE_ACTION:
                    event({"type": "passed", "steps": step + 1, "actions_dispatched": dispatched, "error_clicks": 0})
                    return 0
                current=after; step+=1
        except AgentStepError as error: event({"type":"stop","failure":str(error),"error_clicks":0}); return 1
def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument("--device",required=True); parser.add_argument("--artifacts",required=True,type=Path); args=parser.parse_args(); os.umask(0o077)
    try: return run_interactive(args.device,args.artifacts.expanduser().resolve(),dict(os.environ))
    except (AgentStepError,FileExistsError,OSError) as error: print(f"agent_cli_step stopped ({type(error).__name__}: {error})",file=sys.stderr); return 1
if __name__=="__main__": raise SystemExit(main())
