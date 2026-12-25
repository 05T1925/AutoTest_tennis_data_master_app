"""Read-only gates for the two fixed Maestro steps of a Profile deletion."""
from __future__ import annotations

import re

from scripts.analyze_ios_hierarchy import walk


class FlowError(RuntimeError):
    pass


def _label(node):
    return node.get("attributes", {}).get("accessibilityText", "")


def _unique_enabled(matches, reason):
    if len(matches) != 1 or matches[0]["attributes"].get("enabled") not in (True, "true"):
        raise FlowError(reason)
    return matches[0]


def require_profile_training_tab(tree, run_id, *, dialog_open=False):
    nodes = list(walk(tree))
    labels = {_label(node) for node in nodes}
    if (not {"编辑资料", f"Mobile A {run_id}"} <= labels
            or labels.intersection({"Bottom Sheet", "删除动态", "删除失败", "关闭功能菜单"})
            or (not dialog_open and labels.intersection({"取消", "删除"}))
            or any(label.startswith("Mobile ") and label != f"Mobile A {run_id}" for label in labels)):
        raise FlowError("wrong_owner_or_profile_overlay")
    tab = _unique_enabled([n for n in nodes if _label(n) == "我的, tab, 5 of 5"], "profile_tab_not_unique")
    if tab["attributes"].get("selected") not in (True, "true"):
        raise FlowError("profile_not_selected")
    _unique_enabled([n for n in nodes if _label(n) == "\uf30e, 训练"], "training_tab_not_unique")


def require_activity_row(tree, run_id, *, dialog_open=False):
    require_profile_training_tab(tree, run_id, dialog_open=dialog_open)
    nodes = list(walk(tree))
    title = f"AutoTest private practice {run_id}"
    row = _unique_enabled([n for n in nodes if title in _label(n)], "activity_row_not_unique")
    if not re.fullmatch(rf"\uf30e, {title}, .+ · 0 个视频 · 无视频 · 未分析, 对打, 删除日记", _label(row)):
        raise FlowError("activity_row_identity_mismatch")
    # A row's composite label can contain the delete text even when XCTest
    # exposes no separately actionable node. Require the exact child itself.
    buttons = [n for n in nodes if n.get("attributes", {}).get("resource-id") == "profile.activity.delete"]
    button = _unique_enabled(buttons, "delete_id_not_unique")
    if _label(button) != "删除日记" or not any(child is button for child in row.get("children", [])):
        raise FlowError("delete_not_bound_to_activity")


def require_activity_dialog(tree, run_id):
    require_activity_row(tree, run_id, dialog_open=True)
    nodes = list(walk(tree))
    # XCTest exposes the underlying row, alert container and title together.
    alert = _unique_enabled([n for n in nodes if _label(n) == "删除日记" and n.get("children")],
                            "wrong_activity_dialog")
    children = list(walk(alert["children"]))
    if sum(_label(n) == "删除日记" for n in children) != 1:
        raise FlowError("wrong_activity_dialog")
    for label in ("删除后将无法恢复，确定要删除吗？", "取消", "删除"):
        target = _unique_enabled([n for n in nodes if _label(n) == label], "activity_dialog_action_not_unique")
        if not any(child is target for child in children):
            raise FlowError("target_outside_activity_dialog")
