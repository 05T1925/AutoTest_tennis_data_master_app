"""State, identity, candidate and no-replay tests for the observation-driven runner."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('agent_cli_step', ROOT / 'scripts/agent_cli_step.py')
agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent)
DEVICE = '00000000-0000-4000-8000-000000000003'


def tree(*nodes):
    return {'attributes': {'enabled': 'true'}, 'children': [
        {'attributes': {'accessibilityText': label, 'enabled': enabled}} for label, enabled in nodes]}


def journal(*nodes):
    return tree(('先选择这次记录的类型', 'true'), *nodes)


def mock_maestro(command, *, device=DEVICE, flow=None, **kwargs):
    output = Path(command[command.index('--output') + 1])
    output.write_text(f'<testsuite tests="1" device="Guest - iOS - {device}">'
                      f'<testcase file="{flow or command[-1]}" status="SUCCESS"/></testsuite>')
    return subprocess.CompletedProcess(command, 0, b'1/1 Flow Passed', b'')


class AgentCliStepTest(unittest.TestCase):
    def test_journal_gate_text_changes_page_fingerprint(self):
        practice = tree((agent.JOURNAL_DIALOG_TITLE, 'true'),
                        (agent.JOURNAL_GATE['记录练习'], 'true'), ('先看看', 'true'))
        match = tree((agent.JOURNAL_DIALOG_TITLE, 'true'),
                     (agent.JOURNAL_GATE['记录比赛'], 'true'), ('先看看', 'true'))
        first = agent.observe(practice, device=DEVICE, run_id='run', path=Path('practice.json'), task='journal', goal='practice')
        second = agent.observe(match, device=DEVICE, run_id='run', path=Path('match.json'), task='journal', goal='match')
        self.assertNotEqual(first['page_fingerprint'], second['page_fingerprint'])

    def test_interactive_decision_budget_is_bounded_and_configurable(self):
        self.assertEqual(agent.decision_timeout_seconds({}), 600)
        self.assertEqual(agent.decision_timeout_seconds({'AUTOTEST_AGENT_DECISION_TIMEOUT_SECONDS': '300'}), 300)
        for value in ('29', '901', 'unbounded'):
            with self.subTest(value=value), self.assertRaisesRegex(agent.AgentStepError, 'invalid_decision_timeout'):
                agent.decision_timeout_seconds({'AUTOTEST_AGENT_DECISION_TIMEOUT_SECONDS': value})

    def test_device_inventory_rejects_another_booted_simulator(self):
        others = {'devices': {'ios': [{'udid': DEVICE, 'state': 'Booted'},
                                     {'udid': '00000000-0000-4000-8000-000000000004', 'state': 'Booted'}]}}
        completed = __import__('subprocess').CompletedProcess(['xcrun'], 0, json.dumps(others), '')
        with patch.object(agent.subprocess, 'run', return_value=completed):
            with self.assertRaisesRegex(agent.AgentStepError, 'single_booted_simulator_required'):
                agent.require_single_booted_simulator(DEVICE, {})
            others['devices']['ios'][1]['state'] = 'Shutdown'
            completed.stdout = json.dumps(others)
            agent.require_single_booted_simulator(DEVICE, {})

    def test_startup_gate_uses_bounded_home_anchor_and_keeps_junit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stdout = b"1/1 Flow Passed"
            with patch.object(agent.subprocess, 'run', side_effect=mock_maestro) as run:
                agent.wait_for_home_page(DEVICE, root, {'MAESTRO_BIN': 'maestro'})
            command = run.call_args.args[0]
            self.assertIn('--format', command)
            flow = Path(command[-1]).read_text()
            self.assertIn("visible: '^推荐$'", flow)
            self.assertIn('timeout: 90000', flow)
            self.assertIn("assertNotVisible: '^Bottom Sheet$'", flow)
            self.assertEqual(root.joinpath('startup-home.maestro.log').read_bytes(), stdout)

    def test_tap_requires_one_junit_case_for_this_flow_and_device(self):
        for error in ('missing', 'wrong_device', 'wrong_flow'):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as directory:
                def simulated(command, **kwargs):
                    if error == 'missing':
                        return subprocess.CompletedProcess(command, 0, b'', b'')
                    return mock_maestro(command, device='other' if error == 'wrong_device' else DEVICE,
                                        flow='previous-step.yaml' if error == 'wrong_flow' else None)

                with patch.object(agent.subprocess, 'run', side_effect=simulated) as call:
                    with self.assertRaisesRegex(agent.AgentStepError, 'junit'):
                        agent._run_single_tap(DEVICE, '先看看', {}, Path(directory) / 'cancel')
                call.assert_called_once()

    def test_startup_timeout_is_retained_and_never_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            expired = __import__('subprocess').TimeoutExpired(['maestro'], 420, output=b'partial startup', stderr=b'driver log')
            with patch.object(agent.subprocess, 'run', side_effect=expired) as run:
                with self.assertRaisesRegex(agent.AgentStepError, 'home_startup_timeout'):
                    agent.wait_for_home_page(DEVICE, root, {'MAESTRO_BIN': 'maestro'})
            run.assert_called_once()
            self.assertEqual((root / 'startup-home.timeout.stdout.log').read_bytes(), b'partial startup')
            self.assertEqual((root / 'startup-home.timeout.stderr.log').read_bytes(), b'driver log')

    def test_hierarchy_budget_exceeds_configured_driver_startup_window(self):
        self.assertEqual(agent.hierarchy_timeout_seconds({}), 180)
        self.assertEqual(agent.hierarchy_timeout_seconds({'MAESTRO_DRIVER_STARTUP_TIMEOUT': '240000'}), 300)
        for value in ('0', 'not-a-number', '600001'):
            with self.subTest(value=value), self.assertRaisesRegex(agent.AgentStepError, 'invalid_driver_startup_timeout'):
                agent.hierarchy_timeout_seconds({'MAESTRO_DRIVER_STARTUP_TIMEOUT': value})

    def test_hierarchy_timeout_preserves_partial_driver_output_without_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'observation-000.json'
            command = ['maestro', '--device', DEVICE, 'hierarchy']
            expired = __import__('subprocess').TimeoutExpired(command, 300, output=b'partial hierarchy', stderr=b'xctest launch waiting')
            with patch.object(agent.subprocess, 'run', side_effect=expired) as run:
                with self.assertRaisesRegex(agent.AgentStepError, 'hierarchy_timeout'):
                    agent.capture_hierarchy(DEVICE, output, {'MAESTRO_DRIVER_STARTUP_TIMEOUT': '240000', 'MAESTRO_BIN': 'maestro'})
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs['timeout'], 300)
            self.assertEqual(output.with_suffix('.timeout.stdout.log').read_bytes(), b'partial hierarchy')
            self.assertEqual(output.with_suffix('.timeout.stderr.log').read_bytes(), b'xctest launch waiting')
            metadata = json.loads(output.with_suffix('.timeout.json').read_text())
            self.assertEqual(metadata['driver_startup_timeout_ms'], '240000')
            self.assertEqual(metadata['timeout_seconds'], 300)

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
        page = journal(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'), ('记录课程，保存课程日记', 'true'))
        modal = tree((agent.JOURNAL_DIALOG_TITLE, 'true'), ('记录比赛需要登录后继续', 'true'), ('先看看', 'true'))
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
                    return {'request_id': observed['request_id'], 'run_id': observed['run_id'], 'observation_id': observed['observation_id'],
                            'device_id': DEVICE, 'page_fingerprint': observed['page_fingerprint'],
                            'candidate': index, 'label': observed['candidates'][index]['label']}
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=lambda **_: make_decision()))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='match')
            transcript = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 0, transcript)
        self.assertTrue(taps[0].startswith('记录比赛'))
        self.assertEqual(taps[1], '先看看')
        self.assertEqual(transcript[-1]['type'], 'passed')
        self.assertEqual([item['action_number'] for item in transcript if item['type'] == 'action_intent'], [1, 2])
        self.assertEqual([item['action_number'] for item in transcript if item['type'] == 'action_dispatched'], [1, 2])
        self.assertTrue(any(item['type'] == 'post_action_observation' for item in transcript))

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
                return {'request_id': observation['request_id'], 'run_id': observation['run_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=tap))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=lambda **_: decision()))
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
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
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
        page = journal(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        for goal, expected in agent.JOURNAL_GOALS.items():
            with self.subTest(goal=goal), tempfile.TemporaryDirectory() as directory:
                artifact = Path(directory) / 'run'
                gate = tree((agent.JOURNAL_DIALOG_TITLE, 'true'), (agent.JOURNAL_GATE[expected], 'true'), ('先看看', 'true'))
                pages = [page, page, gate, gate, page]
                cursor = {'value': 0}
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
                    return {'request_id': observation['request_id'], 'run_id': observation['run_id'], 'observation_id': observation['observation_id'],
                            'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                            'candidate': choice['index'], 'label': choice['label']}
                with contextlib.ExitStack() as stack:
                    stack.enter_context(patch.object(agent, 'preflight'))
                    stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                    stack.enter_context(patch.object(agent, 'capture_screenshot'))
                    stack.enter_context(patch.object(agent, 'read_decision', side_effect=lambda **_: decision()))
                    cli = stack.enter_context(patch.object(agent.subprocess, 'run', side_effect=mock_maestro))
                    stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                    code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal=goal)
                events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
                self.assertEqual(code, 0, events)
                self.assertEqual(cli.call_count, 2)
                events_by_action = [item for item in events if item['type'] == 'action_dispatched']
                actions = [item['action'] for item in events_by_action]
                self.assertTrue(actions[0]['label'].startswith(expected))
                self.assertEqual(actions[1]['label'], '先看看')
                self.assertEqual([item['junit'] for item in actions], ['step-001.junit.xml', 'step-002-cancel.junit.xml'])
                for action in actions:
                    self.assertTrue((artifact / action['junit']).is_file())
                    self.assertRegex(action['junit_sha256'], r'^[0-9a-f]{64}$')
                    self.assertRegex(action['flow_sha256'], r'^[0-9a-f]{64}$')
                decision_event = next(item for item in events if item['type'] == 'decision')
                self.assertEqual(decision_event['device_id'], DEVICE)
                self.assertEqual(decision_event['goal'], goal)
                self.assertEqual(events[0]['observation_id'], decision_event['observation_id'])
                self.assertEqual(events[0]['run_id'], decision_event['run_id'])
                self.assertTrue(next(item for item in events if item['type'] == 'journal_verification')['assertion'])

    def test_missing_journal_category_is_rejected_before_decision_or_tap(self):
        page = journal(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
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
        page = journal(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        gate = tree((agent.JOURNAL_DIALOG_TITLE, 'true'), (agent.JOURNAL_GATE['记录比赛'], 'true'), ('先看看', 'true'))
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
                return {'request_id': observation['request_id'], 'run_id': observation['run_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=lambda **_: wrong_decision()))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda d, label, *a, **k: taps.append(label) or {'return_code': 0, 'label': label}))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='practice')
            events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual(len(taps), 1)
        self.assertTrue(taps[0].startswith('记录比赛'))
        self.assertEqual(sum(item['type'] == 'decision' for item in events), 1)
        self.assertEqual(events[-1]['failure'], 'selection_or_login_gate_mismatch')

    def test_match_goal_with_practice_gate_fails_before_cancel(self):
        page = journal(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        gate = tree((agent.JOURNAL_DIALOG_TITLE, 'true'),
                    (agent.JOURNAL_GATE['记录练习'], 'true'), ('先看看', 'true'))
        pages, cursor, taps = [page, page, gate], {'value': 0}, []
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            def capture(device, path, env):
                value = pages[cursor['value']]
                cursor['value'] += 1
                raw = json.dumps(value, ensure_ascii=False).encode()
                path.write_bytes(raw)
                return raw, value
            def decision(**_):
                observation = json.loads((artifact / 'transcript.jsonl').read_text().splitlines()[0])
                choice = next(item for item in observation['candidates'] if item['label'].startswith('记录比赛'))
                return {'request_id': observation['request_id'], 'run_id': observation['run_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=decision))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda d, label, *a, **k: taps.append(label) or {'return_code': 0, 'label': label}))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='match')
            events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual(taps, ["记录比赛，保存比赛日记"])
        self.assertEqual(events[-1]['failure'], 'selection_or_login_gate_mismatch')

    def test_cancel_restore_with_one_candidate_fails_and_keeps_two_actions(self):
        page = journal(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        gate = tree((agent.JOURNAL_DIALOG_TITLE, 'true'),
                    (agent.JOURNAL_GATE['记录比赛'], 'true'), ('先看看', 'true'))
        restored = journal(('记录练习，保存练习日记', 'true'))
        pages, cursor, taps = [page, page, gate, gate, restored], {'value': 0}, []
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            def capture(device, path, env):
                value = pages[cursor['value']]
                cursor['value'] += 1
                raw = json.dumps(value, ensure_ascii=False).encode()
                path.write_bytes(raw)
                return raw, value
            def decision(**_):
                observation = next(json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()
                                   if json.loads(line)['type'] == 'observation')
                choice = next(item for item in observation['candidates'] if item['label'].startswith('记录比赛'))
                return {'request_id': observation['request_id'], 'run_id': observation['run_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=decision))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda d, label, *a, **k: taps.append(label) or {'return_code': 0, 'label': label}))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='match')
            events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual(taps, ['记录比赛，保存比赛日记', '先看看'])
        self.assertEqual(events[-1]['failure'], 'journal_page_not_restored')
        self.assertEqual([item['action_number'] for item in events if item['type'] == 'action_intent'], [1, 2])

    def test_cancel_fresh_observation_from_old_page_is_rejected_before_cancel(self):
        page = journal(('记录练习，保存练习日记', 'true'), ('记录比赛，保存比赛日记', 'true'),
                    ('记录课程，保存课程日记', 'true'))
        gate = tree((agent.JOURNAL_DIALOG_TITLE, 'true'),
                    (agent.JOURNAL_GATE['记录比赛'], 'true'), ('先看看', 'true'))
        pages, cursor, taps = [page, page, gate, page], {'value': 0}, []
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / 'run'
            def capture(device, path, env):
                value = pages[cursor['value']]
                cursor['value'] += 1
                raw = json.dumps(value, ensure_ascii=False).encode()
                path.write_bytes(raw)
                return raw, value
            def decision(**_):
                observation = next(json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()
                                   if json.loads(line)['type'] == 'observation')
                choice = next(item for item in observation['candidates'] if item['label'].startswith('记录比赛'))
                return {'request_id': observation['request_id'], 'run_id': observation['run_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=decision))
                stack.enter_context(patch.object(agent, '_run_single_tap', side_effect=lambda d, label, *a, **k: taps.append(label) or {'return_code': 0, 'label': label}))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                code = agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='match')
            events = [json.loads(line) for line in (artifact / 'transcript.jsonl').read_text().splitlines()]
        self.assertEqual(code, 1)
        self.assertEqual(taps, ['记录比赛，保存比赛日记'])
        self.assertEqual(events[-1]['failure'], 'stale_page_before_cancel')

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
                return {'request_id': observation['request_id'], 'run_id': observation['run_id'], 'observation_id': observation['observation_id'],
                        'device_id': DEVICE, 'page_fingerprint': observation['page_fingerprint'],
                        'candidate': choice['index'], 'label': choice['label']}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', side_effect=capture))
                stack.enter_context(patch.object(agent, 'read_decision', side_effect=lambda **_: decision()))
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

    def test_journal_overlay_missing_anchor_and_wrong_page_reject_all_three_labels(self):
        choices = [(label + '，保存日记', 'true') for label in agent.JOURNAL_LABELS]
        pages = [journal(('Bottom Sheet', 'true'), *choices), journal((agent.MESSAGE_MARKER, 'true'), *choices),
                 tree(*choices)]
        for page in pages:
            with self.subTest(page=page), tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(agent, 'preflight'))
                stack.enter_context(patch.object(agent, 'capture_hierarchy', return_value=(b'', page)))
                stack.enter_context(patch.object(agent, 'capture_screenshot'))
                decision = stack.enter_context(patch.object(agent, 'read_decision', return_value={}))
                tap = stack.enter_context(patch.object(agent, '_run_single_tap'))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                artifact = Path(directory) / 'run'
                self.assertEqual(agent.run_interactive(DEVICE, artifact, {}, task='journal', goal='practice'), 1)
                decision.assert_not_called()
                tap.assert_not_called()

    def test_journal_accepts_duplicate_parent_and_child_heading_but_counts_actual_buttons(self):
        choices = [(label + '，保存日记', 'true') for label in agent.JOURNAL_LABELS]
        page = journal(*choices)
        page['children'][0]['children'] = [{'attributes': dict(page['children'][0]['attributes'])}]
        observed = agent.observe(page, device=DEVICE, run_id='run', path=Path('tree.json'), task='journal', goal='lesson')
        self.assertEqual(observed['anchor'], 'journal_options')
        self.assertEqual(observed['candidate_count'], 3)

    def test_journal_decision_rejects_an_old_observation_even_on_same_page(self):
        choices = [(label + '，保存日记', 'true') for label in agent.JOURNAL_LABELS]
        args = dict(device=DEVICE, run_id='abcdef123456', path=Path('page.json'), task='journal', goal='practice')
        old = agent.observe(journal(*choices), **args)
        new = agent.observe(journal(*choices), **args)
        decision = {key: old[key] for key in ('observation_id', 'run_id', 'device_id', 'page_fingerprint')}
        decision.update(request_id='request', candidate=0, label=old['candidates'][0]['label'])
        with self.assertRaisesRegex(agent.AgentStepError, 'decision_identity_mismatch'):
            agent.validate_decision(decision, new, 'request', DEVICE)


if __name__ == '__main__':
    unittest.main()
