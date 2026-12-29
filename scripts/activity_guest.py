"""Verify an active guest Profile twice before returning to Home for Activity."""
import argparse
import os
from pathlib import Path
import subprocess

from adapters.tennis_backend.local_network import matching_network
from scripts.activity_delete import FlowError, _label, _unique_enabled
from scripts.agent_cli_step import capture_hierarchy, capture_screenshot, preflight
from scripts.analyze_ios_hierarchy import walk
from scripts.artifact_hash import sha256_path
from scripts.device_lock import claim_devices
from scripts.run_ios_expo_go_fixture_flow import (
    ROOT, metro_identity, run_maestro, simulator_identity, write_private,
)


def require_page(tree, *, profile):
    nodes = list(walk(tree))
    labels = {_label(node) for node in nodes}
    blocked = {"编辑资料", "Bottom Sheet", "Developer Menu", "退出登录", "取消", "Continue",
               "关闭功能菜单", "登录网球账户", "Development servers", "Development Servers",
               "不允许", "Don’t Allow", "Don't Allow", "Cancel"}
    if labels & blocked or any(label.startswith("Mobile ") for label in labels):
        raise FlowError("guest_session_or_overlay")

    def control(text):
        return _unique_enabled([n for n in nodes if _label(n) == text], "guest_control_not_unique")

    home = control("首页, tab, 1 of 5")
    tab = control("我的, tab, 5 of 5") if profile else home
    if tab["attributes"].get("selected") not in (True, "true"):
        raise FlowError("guest_tab_not_selected")
    if ("登录后使用我的页" if profile else "推荐") not in labels:
        raise FlowError("guest_page_missing")
    control("登录 / 注册" if profile else "打开创建菜单")


def check_guest(device, folder, env):
    def observe(name, profile):
        _, tree = capture_hierarchy(device, folder / f"{name}.json", env)
        capture_screenshot(device, folder / f"{name}.png", env)
        require_page(tree, profile=profile)

    profile_flow = ROOT / "maestro/ios-expo-go-readiness-profile.yaml"
    profile_result = run_maestro(profile_flow, folder, env, device)
    if profile_result["status"] != "passed":
        raise FlowError("guest_profile_navigation_failed")
    observe("profile-first", True)
    observe("profile-second", True)
    flow = ROOT / "maestro/ios-expo-go-readiness-home.yaml"
    result = run_maestro(flow, folder, env, device)
    if result["status"] != "passed":
        raise FlowError("guest_home_navigation_failed")
    observe("home", False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--output", type=Path, required=True, help="Fresh private evidence directory")
    args = parser.parse_args()
    env = dict(os.environ)
    env.pop("TENNIS_MOBILE_TEST_DSN", None)
    app = Path(env["APP_REPO"]).resolve()
    _, origin = matching_network(app, env["TENNIS_APP_NETWORK_CONFIG"], "ios")
    version = subprocess.check_output([env["MAESTRO_BIN"], "--version"], env=env, text=True, timeout=20)
    if version.strip() != "2.14.0":
        raise FlowError("maestro_2_14_0_required")
    with claim_devices("ios", [args.device], request_id="activity-guest"):
        preflight(args.device, env)
        installed = simulator_identity(args.device, env)
        metro = metro_identity(app, int(env["IOS_METRO_PORT"]), origin, env)
        args.output.mkdir(mode=0o700)
        check_guest(args.device, args.output, env)
        if simulator_identity(args.device, env) != installed:
            raise FlowError("guest_device_changed")
        sources = ("scripts/activity_guest.py", "maestro/ios-activity-guest-home.yaml")
        write_private(args.output / "guest.json", {
            "device": args.device, "installed": installed, "metro": metro, "api_origin": origin,
            "source_hashes": {path: sha256_path(ROOT / path) for path in sources}, "status": "passed",
        })


if __name__ == "__main__":
    main()
