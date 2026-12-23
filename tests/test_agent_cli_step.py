import contextlib,importlib.util,io,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; SPEC=importlib.util.spec_from_file_location("agent_cli_step",ROOT/"scripts/agent_cli_step.py"); agent=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(agent)
def tree(*nodes): return {"attributes":{"enabled":"true"},"children":[{"attributes":{"accessibilityText":label,"enabled":enabled}} for label,enabled in nodes]}
class AgentCliStepTest(unittest.TestCase):
    def test_follow_gate_is_only_page_allowed_to_tap_login(self):
        value=tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"true")); self.assertEqual(agent.classify(value),"follow_gate"); self.assertEqual(len(agent.candidates(value,"follow_gate")),1)
    def test_message_gate_rejects_same_login_text(self):
        value=tree((agent.MESSAGE_MARKER,"true"),(agent.FOLLOW_ACTION,"true")); self.assertEqual(agent.classify(value),"wrong_page_messages"); self.assertEqual(agent.candidates(value,"wrong_page_messages"),[])
    def test_home_feed_offers_follow_tab_as_only_start_anchor_action(self):
        value=tree(("推荐","true"),("关注","true"),("附近","true"),(agent.FOLLOW_ACTION,"true"))
        self.assertEqual(agent.classify(value),"home_feed")
        self.assertEqual([item["label"] for item in agent.candidates(value,"home_feed")],["关注"])
    def test_rejects_empty_duplicate_disabled_and_unexpected_pages(self):
        for value,expected in [(tree(),"empty_tree"),(tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"true"),(agent.FOLLOW_ACTION,"true")),"follow_gate"),(tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"false")),"follow_gate"),(tree(("去登录","true")),"unexpected_page")]:
            with self.subTest(expected=expected):
                state=agent.classify(value); self.assertEqual(state,expected)
                if expected=="follow_gate":
                    choices=agent.candidates(value,state); self.assertTrue(len(choices)!=1 or not choices[0]["enabled"])
    def test_observation_id_changes_when_tree_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"tree.json"; first=json.dumps(tree((agent.FOLLOW_MARKER,"true")),ensure_ascii=False).encode(); second=json.dumps(tree((agent.LOGIN_TITLE,"true")),ensure_ascii=False).encode(); a=agent.observe(first,json.loads(first),device="sim",run_id="a"*12,path=path); b=agent.observe(second,json.loads(second),device="sim",run_id="a"*12,path=path); self.assertNotEqual(a["observation_id"],b["observation_id"])
    def test_observation_id_ignores_bounds_and_focus_settling(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"tree.json"
            first={"children":[{"attributes":{"accessibilityText":"关注内容需要登录","enabled":"true","bounds":"[0,0][1,1]","focused":"false"}}]}
            second={"children":[{"attributes":{"accessibilityText":"关注内容需要登录","enabled":"true","bounds":"[4,4][9,9]","focused":"true"}}]}
            a=agent.observe(json.dumps(first,ensure_ascii=False).encode(),first,device="sim",run_id="a"*12,path=path)
            b=agent.observe(json.dumps(second,ensure_ascii=False).encode(),second,device="sim",run_id="a"*12,path=path)
            self.assertEqual(a["observation_id"],b["observation_id"])
    def test_observation_id_ignores_clock_and_system_chrome(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"tree.json"
            first=tree((agent.FOLLOW_MARKER,"true"),("Toolbar","true"),("16:43","true"),("Wi-Fi","true"))
            second=tree((agent.FOLLOW_MARKER,"true"),("Toolbar","true"),("16:44","true"),("Wi-Fi","true"))
            a=agent.observe(json.dumps(first,ensure_ascii=False).encode(),first,device="sim",run_id="a"*12,path=path)
            b=agent.observe(json.dumps(second,ensure_ascii=False).encode(),second,device="sim",run_id="a"*12,path=path)
            self.assertEqual(a["observation_id"],b["observation_id"])
    def test_preflight_requires_explicit_app_checkout(self):
        with self.assertRaisesRegex(agent.AgentStepError,"app_repo_missing"):
            agent.preflight("00000000-0000-0000-0000-000000000000",{})
    def test_interactive_runner_uses_fresh_observation_between_two_agent_decisions(self):
        pages=[tree(("推荐","true"),("关注","true"),("附近","true")),
               tree(("推荐","true"),("关注","true"),("附近","true")),
               tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"true")),
               tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"true")),
               tree((agent.LOGIN_TITLE,"true"),(agent.CLOSE_ACTION,"true")),
               tree((agent.LOGIN_TITLE,"true"),(agent.CLOSE_ACTION,"true")),
               tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"true")),
               tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"true"))]
        index={"value":0}
        def capture(device,path,env):
            page=pages[index["value"]]; index["value"]+=1; raw=json.dumps(page,ensure_ascii=False).encode(); path.write_bytes(raw); return raw,page
        device="B224D854-8A07-4FE0-9983-5A28D1B6BFA0"
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); artifact=root/"run"
            output=io.StringIO()
            def tap(*args): return {"return_code":0,"label":args[1]}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent,"preflight"))
                stack.enter_context(patch.object(agent,"capture_hierarchy",side_effect=capture))
                stack.enter_context(patch.object(agent,"capture_screenshot"))
                actions=stack.enter_context(patch.object(agent,"_run_single_tap",side_effect=tap))
                stack.enter_context(patch.object(agent.sys,"stdin",io.StringIO('{"candidate":0}\n{"candidate":0}\n{"candidate":0}\n')))
                stack.enter_context(contextlib.redirect_stdout(output))
                code=agent.run_interactive(device,artifact,{})
            self.assertEqual(code,0,output.getvalue()); self.assertEqual(actions.call_count,3)
            events=[json.loads(line) for line in (artifact/"transcript.jsonl").read_text().splitlines()]
            self.assertEqual(sum(item["type"]=="decision" for item in events),3)
            observed=[item for item in events if item["type"]=="observation"]
            self.assertEqual([item["anchor"] for item in observed], ["home_feed","follow_gate","login","follow_gate"])
            self.assertNotEqual(observed[0]["observation_id"],observed[1]["observation_id"])
            self.assertEqual(events[-1]["type"],"passed")
    def test_candidate_has_no_coordinate_action(self):
        item=agent.candidates(tree((agent.FOLLOW_MARKER,"true"),(agent.FOLLOW_ACTION,"true")),"follow_gate")[0]; self.assertIn("label",item); self.assertNotIn("x",item)
if __name__=="__main__": unittest.main()
