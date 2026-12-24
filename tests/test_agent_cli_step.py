"""State, identity, candidate and no-replay tests for the observation-driven runner."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('agent_cli_step', ROOT / 'scripts/agent_cli_step.py')
agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent)
DEVICE = 'B224D854-8A07-4FE0-9983-5A28D1B6BFA0'


def tree(*nodes):
    return {'attributes': {'enabled': 'true'}, 'children': [
        {'attributes': {'accessibilityText': label, 'enabled': enabled}} for label, enabled in nodes]}


class AgentCliStepTest(unittest.TestCase):
    def test_page_fingerprint_is_stable_but_observation_instances_are_unique(self):
        page = tree((agent.FOLLOW_MARKER, 'true'), ('16:43', 'true'), ('Wi-Fi', 'true'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tree.json'
            first = agent.observe(page, device=DEVICE, run_id='run', path=path)
            second = agent.observe(page, device=DEVICE, run_id='run', path=path)
        self.assertNotEqual(first['observation_id'], second['observation_id'])
        self.assertEqual(first['page_fingerprint'], second['page_fingerprint'])

    def test_feed_loading_content_does_not_stale_a_unchanged_navigation_target(self):
        before = tree(('推荐', 'true'), ('关注', 'true'), ('附近', 'true'),
                      ('加载失败', 'true'), ('Network request failed', 'true'))
        after = tree(('推荐', 'true'), ('关注', 'true'), ('附近', 'true'),
                     ('加载中', 'true'), ('正在加载最新动态...', 'true'))
        first = agent.observe(before, device=DEVICE, run_id='run', path=Path('before.json'))
        second = agent.observe(after, device=DEVICE, run_id='run', path=Path('after.json'))
        self.assertEqual(first['anchor'], second['anchor'])
        self.assertEqual(first['candidate_count'], second['candidate_count'])
        self.assertEqual(first['page_fingerprint'], second['page_fingerprint'])

    def test_page_fingerprint_changes_when_navigation_target_changes(self):
        home = tree(('推荐', 'true'), ('关注', 'true'), ('附近', 'true'))
        gate = tree((agent.FOLLOW_MARKER, 'true'), (agent.FOLLOW_ACTION, 'true'))
        first = agent.observe(home, device=DEVICE, run_id='run', path=Path('home.json'))
        second = agent.observe(gate, device=DEVICE, run_id='run', path=Path('gate.json'))
        self.assertNotEqual(first['page_fingerprint'], second['page_fingerprint'])

    def test_journal_exposes_all_three_candidates_and_varies_order(self):
        page = tree(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        orders = []
        for index in range(8):
            values = agent.candidates(page, 'journal_options', task='journal', run_id=f'run-{index}', observation_number=index)
            self.assertEqual(len(values), 3)
            self.assertEqual({value['label'].split('，')[0] for value in values}, set(agent.JOURNAL_LABELS))
            orders.append(tuple(value['label'].split('，')[0] for value in values))
        self.assertGreater(len(set(orders)), 1)

    def test_decision_is_bound_to_request_observation_device_page_and_label(self):
        page = tree((agent.FOLLOW_MARKER, 'true'), (agent.FOLLOW_ACTION, 'true'))
        observation = agent.observe(page, device=DEVICE, run_id='run', path=Path('tree.json'))
        decision = {'request_id': 'request', 'observation_id': observation['observation_id'], 'device_id': DEVICE,
                    'page_fingerprint': observation['page_fingerprint'], 'candidate': 0, 'label': agent.FOLLOW_ACTION}
        self.assertEqual(agent.validate_decision(decision, observation, 'request', DEVICE)['label'], agent.FOLLOW_ACTION)
        for field, wrong in [('request_id', 'other'), ('observation_id', 'replay'), ('device_id', 'other'),
                             ('page_fingerprint', 'stale'), ('label', '关注')]:
            altered = dict(decision, **{field: wrong})
            with self.subTest(field=field), self.assertRaises(agent.AgentStepError):
                agent.validate_decision(altered, observation, 'request', DEVICE)

    def test_wrong_page_and_empty_page_have_no_candidate(self):
        self.assertEqual(agent.classify(tree((agent.MESSAGE_MARKER, 'true'), (agent.FOLLOW_ACTION, 'true'))), 'wrong_page_messages')
        self.assertEqual(agent.candidates(tree((agent.MESSAGE_MARKER, 'true'), (agent.FOLLOW_ACTION, 'true')), 'wrong_page_messages'), [])
        self.assertEqual(agent.classify(tree()), 'empty_tree')

    def test_journal_selected_candidate_controls_actual_tap_and_verifier(self):
        page = tree(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'), ('记录课程，保存课程日记', 'true'))
        modal = tree(('需要登录', 'true'), ('记录比赛需要登录后继续', 'true'), ('先看看', 'true'))
        restored = page
        pages = [page, page, modal, modal, restored]
        count = {'value': 0}
        def capture(device, path, env):
            value = pages[count['value']]
            count['value'] += 1
            raw = json.dumps(value, ensure_ascii=False).encode()
            path.write_bytes(raw)
            return raw, value
        taps = []
        def tap(device, label, env, output, timeout=300):
            taps.append(label)
            return {'return_code': 0, 'label': label}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / 'run'
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=tap))
                # Synthesize the decision from the exact observation emitted to the agent input.
                def make_decision():
                    events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()] if (artifact / 'transcript.jsonl').exists() else []
                    observed = events[0]
                    index = next(i for i, item in enumerate(observed['candidates']) if item['label'].startswith('记录比赛'))
                    return {'request_id': observed['request_id'], 'observation_id': observed['observation_id'],
                            'device_id': DEVICE, 'page_fingerprint': observed['page_fingerprint'],
                            'candidate': index, 'label': observed['candidates'][index]['label']}
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=make_decision))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='match')
            transcript = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 0, transcript)
        self.assertTrue(taps[0].startswith('记录比赛'))
        self.assertEqual(taps[1], '先看看')
        self.assertEqual(transcript[-1]['type'], 'passed')

    def test_navigation_runs_from_home_through_follow_login_and_close(self):
        home = tree(('推荐', 'true'), ('关注', 'true'), ('附近', 'true'))
        follow = tree((agent.FOLLOW_MARKER, 'true'), (agent.FOLLOW_ACTION, 'true'))
        login = tree((agent.LOGIN_TITLE, 'true'), (agent.CLOSE_ACTION, 'true'))
        pages = [home, home, follow, follow, login, login, follow]
        cursor = {'value': 0}
        def capture(device, path, env):
            page = pages[cursor['value']]
            cursor['value'] += 1
            raw = json.dumps(page, ensure_ascii=False).encode()
            path.write_bytes(raw)
            return raw, page
        actions = []
        def tap(device, label, env, output, timeout=300):
            actions.append(label)
            return {'return_code': 0, 'label': label}
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            def decision():
                events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
                observation = [value for value in events if value['type'] == 'observation'][-1]
                choice = observation['candidates'][0]
                return {'request_id': observation['request_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=tap))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=decision))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {})
            transcript = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 0, transcript)
        self.assertEqual(actions, ['关注', agent.FOLLOW_ACTION, agent.CLOSE_ACTION])
        self.assertEqual(sum(item['type'] == 'navigation_verification' and item['assertion'] for item in transcript), 3)
        self.assertEqual(transcript[-1]['start_anchor'], 'home_feed')

    def test_wrong_request_decision_is_rejected_before_any_action(self):
        page = tree(('推荐', 'true'), ('关注', 'true'), ('附近', 'true'))
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            taps = []
            def capture(device, path, env):
                raw = json.dumps(page, ensure_ascii=False).encode()
                path.write_bytes(raw)
                return raw, page
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda *args: taps.append(args)))
                stack.enter_context(patch.object(agent, 'read_decision', return_value={'request_id': 'wrong'}))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {})
            transcript = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual(taps, [])
        self.assertEqual(transcript[-1]['failure'], 'decision_identity_mismatch')

    def test_each_journal_goal_selects_and_verifies_its_visible_candidate(self):
        page = tree(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        for goal, expected in agent.JOURNAL_GOALS.items():
            with self.subTest(goal=goal), tempfile.TemporaryDirectory() as directory:
                artifact = Path(directory) / 'run'
                gate = tree(('需要登录', 'true'), (agent.JOURNAL_GATE[expected], 'true'), ('先看看', 'true'))
                pages = [page, page, gate, gate, page]
                cursor, taps = {'value': 0}, []
                def capture(device, path, env):
                    current = pages[cursor['value']]
                    cursor['value'] += 1
                    raw = json.dumps(current, ensure_ascii=False).encode()
                    path.write_bytes(raw)
                    return raw, current
                def decision():
                    observation = next(json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()
                                       if json.loads(line)['type'] == 'observation')
                    choice = next(item for item in observation['candidates'] if item['label'].startswith(expected))
                    return {'request_id': observation['request_id'], 'observation_id': observation['observation_id'],
                            'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                            'candidate': choice['index'], 'label': choice['label']}
                with contextlib.ExitStack() as stack:
                    stack.enter_context(patch.object(agent, 'preflight'))
                    stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                    stack.enter_context(patch.object(agent, 'capture_screenshot'))
                    stack.enter_context(patch.object(agent, 'read_decision', side_effect=decision))
                    stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda d, label, *a, **k: taps.append(label) or {'return_code': 0, 'label': label}))
                    stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                    code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal=goal)
                events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
                self.assertEqual(code, 0, events)
                self.assertTrue(taps[0].startswith(expected))
                self.assertEqual(taps[1], '先看看')
                self.assertTrue(next(item for item in events if item['type'] == 'journal_verification')['assertion'])

    def test_missing_journal_category_is_rejected_before_decision_or_tap(self):
        page = tree(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录比赛，保存另一个比赛日记', 'true'))
        pages, cursor, taps = [page], {'value': 0}, []
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            def capture(device, path, env):
                current = pages[cursor['value']]
                cursor['value'] += 1
                raw = json.dumps(current, ensure_ascii=False).encode()
                path.write_bytes(raw)
                return raw, current
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                decision = stack.enter_context(patch.object(agent, 'read_decision'))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda *args: taps.append(args)))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='practice')
            events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        decision.assert_not_called()
        self.assertEqual(taps, [])
        self.assertEqual(events[-1]['failure'], 'candidate_set_missing_ambiguous_or_disabled')

    def test_wrong_journal_candidate_is_not_reselected(self):
        page = tree(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        gate = tree(('需要登录', 'true'), (agent.JOURNAL_GATE['记录比赛'], 'true'), ('先看看', 'true'))
        pages, cursor = [page, page, gate], {'value': 0}
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            taps = []
            def capture(device, path, env):
                current = pages[cursor['value']]
                cursor['value'] += 1
                raw = json.dumps(current, ensure_ascii=False).encode()
                path.write_bytes(raw)
                return raw, current
            def wrong_decision():
                observation = json.loads((artifact / 'transcript.jsonl').read_text().splitlines()[0])
                choice = next(item for item in observation['candidates'] if item['label'].startswith('记录比赛'))
                return {'request_id': observation['request_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=wrong_decision))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda d, label, *a, **k: taps.append(label) or {'return_code': 0, 'label': label}))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='practice')
            events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual(len(taps), 1)
        self.assertTrue(taps[0].startswith('记录比赛'))
        self.assertEqual(sum(item['type'] == 'decision' for item in events), 1)
        self.assertEqual(events[-1]['failure'], 'selection_or_login_gate_mismatch')

    def test_changed_page_after_decision_is_rejected_without_dispatch(self):
        home = tree(('推荐', 'true'), ('关注', 'true'), ('附近', 'true'))
        changed = tree((agent.MESSAGE_MARKER, 'true'))
        pages, cursor = [home, changed], {'value': 0}
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            taps = []
            def capture(device, path, env):
                current = pages[cursor['value']]
                cursor['value'] += 1
                raw = json.dumps(current, ensure_ascii=False).encode()
                path.write_bytes(raw)
                return raw, current
            def decision():
                observation = json.loads((artifact / 'transcript.jsonl').read_text().splitlines()[0])
                choice = observation['candidates'][0]
                return {'request_id': observation['request_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=decision))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda *args: taps.append(args)))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {})
            events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual(taps, [])
        self.assertEqual(events[-1]['failure'], 'stale_page_fingerprint')

    def test_partial_decision_times_out_without_blocking_device_owner(self):
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, 'r') as reader, os.fdopen(write_fd, 'wb') as writer:
            writer.write(b'{')
            writer.flush()
            with self.assertRaisesRegex(agent.AgentStepError, 'decision_timeout'):
                agent.read_decision(timeout=0.05, stream=reader)

    def test_host_overlay_blocks_visible_app_navigation(self):
        overlaid = tree(('Bottom Sheet', 'true'), ('推荐', 'true'), ('关注', 'true'), ('附近', 'true'))
        observation = agent.observe(overlaid, device=DEVICE, run_id='run', path=Path('tree.json'))
        self.assertEqual(observation['anchor'], 'host_overlay')
        self.assertEqual(observation['candidate_count'], 0)


if __name__ == '__main__':
    unittest.main()
