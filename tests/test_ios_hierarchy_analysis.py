"""Offline selector analysis preserves ambiguity and stopping rules."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("hierarchy_analysis", ROOT / "scripts/analyze_ios_hierarchy.py")
analysis = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(analysis)


class HierarchyAnalysisTest(unittest.TestCase):
    def test_history_tree_reports_full_accessibility_label_and_ambiguity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hierarchy.json"
            path.write_text(json.dumps({"children": [
                {"attributes": {"accessibilityText": label, "enabled": "true"}}
                for label in ("发布动态，或记录一次网球活动", "发布动态，发布到社区", "创建网球日记")
            ]}))
            result = analysis.analyze(path, ["^发布动态$", "^发布动态", "^发布动态，发布到社区$"])
        first, second, third = result["observations"]
        self.assertEqual(first["match_count"], 0)
        self.assertEqual(first["recommendation"], "stop_and_reinspect")
        self.assertEqual(second["match_count"], 2)
        self.assertTrue(second["ambiguous"])
        self.assertEqual(third["matched_labels"], ["发布动态，发布到社区"])
        self.assertEqual(third["recommendation"], "candidate_for_fresh_inspection")
        self.assertEqual(result["device_actions"], 0)

    def test_refuses_to_recommend_a_blocked_or_uncertain_candidate(self):
        active = {"attributes": {"accessibilityText": "关注", "enabled": "true"}}
        disabled = {"attributes": {"accessibilityText": "关注", "enabled": "false"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hierarchy.json"
            cases = [([active, active], "historical", "ambiguous"),
                     ([disabled], "historical", "disabled_or_unknown"),
                     ([], "historical", "empty_tree"),
                     *[([active], context, context) for context in ("overlay", "stale", "pending_write")]]
            for children, context, reason in cases:
                with self.subTest(reason=reason):
                    path.write_text(json.dumps({"children": children}))
                    result = analysis.analyze(path, ["^关注$"], context=context)
                    observation, = result["observations"]
                    self.assertEqual(observation["reason"], reason)
                    self.assertEqual(observation["recommendation"], "stop_and_reinspect")
                    self.assertEqual(result["device_actions"], 0)

    def test_invalid_hierarchy_is_a_nonzero_analysis_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.json"
            path.write_text("<not-json>")
            with self.assertRaises(ValueError):
                analysis.analyze(path, ["创建"])


if __name__ == "__main__":
    unittest.main()
