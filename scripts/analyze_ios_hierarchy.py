"""Offline accessibility selector analysis for a saved Maestro hierarchy."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any


def walk(node: Any):
    if isinstance(node, dict):
        yield node
        for child in node.get("children", []):
            yield from walk(child)
    elif isinstance(node, list):
        for child in node:
            yield from walk(child)


def analyze(path: Path, targets: list[str], *, context: str = "historical") -> dict[str, Any]:
    try:
        tree = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read hierarchy: {type(error).__name__}") from None
    # Maestro CLI serializes accessibility attributes separately from the node.
    nodes = [node.get("attributes", node) for node in walk(tree)]
    labeled = [node for node in nodes if isinstance(node, dict)
               and isinstance(node.get("accessibilityText"), str)]
    observations = []
    for target in targets:
        try:
            selector = re.compile(target)
        except re.error:
            raise ValueError("Invalid selector regular expression.") from None
        matches = [node for node in labeled if selector.search(node["accessibilityText"])]
        if context != "historical":
            reason = context
        elif not labeled:
            reason = "empty_tree"
        elif not matches:
            reason = "no_match"
        elif len(matches) > 1:
            reason = "ambiguous"
        elif matches[0].get("enabled") not in (True, "true"):
            reason = "disabled_or_unknown"
        else:
            reason = None
        observations.append({
            "selector_regex": target,
            "match_count": len(matches),
            "matched_labels": [node["accessibilityText"] for node in matches],
            "ambiguous": len(matches) > 1,
            "reason": reason,
            "recommendation": "stop_and_reinspect" if reason else "candidate_for_fresh_inspection",
        })
    return {"source": path.name, "node_count": len(nodes), "observations": observations,
            "device_actions": 0}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hierarchy", type=Path)
    parser.add_argument("targets", nargs="+", help="Label regexes to analyze")
    parser.add_argument("--context", choices=("historical", "overlay", "stale", "pending_write"),
                        default="historical", help="Known snapshot condition, supplied by the observer")
    args = parser.parse_args()
    try:
        print(json.dumps(analyze(args.hierarchy, args.targets, context=args.context), ensure_ascii=False, indent=2))
        return 0
    except ValueError as error:
        print(f"Hierarchy analysis: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
