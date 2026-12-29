import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import activity_guest as guest
from scripts.agent_cli_step import AgentStepError
from tests.test_activity_delete import node


class ActivityGuestTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = node('Expo Go', node('我的, tab, 5 of 5', selected='true'),
                            node('登录后使用我的页'), node('登录 / 注册'), node('首页, tab, 1 of 5'))
        self.home = node('Expo Go', node('首页, tab, 1 of 5', selected='true'),
                         node('打开创建菜单'), node('推荐'))
        self.tap = self.enterContext(patch.object(guest, 'run_maestro', return_value={'status': 'passed'}))
        self.enterContext(patch.object(guest, 'capture_screenshot'))

    def observe(self, *trees):
        with patch.object(guest, 'capture_hierarchy', side_effect=trees):
            guest.check_guest('device', self.folder, {})

    def test_two_guest_observations_then_home(self):
        self.observe((None, self.profile), (None, self.profile), (None, self.home))
        self.assertEqual(self.tap.call_count, 2)

    def test_late_session_dialog_and_overlay_block_navigation(self):
        for stale in ('Mobile A abcdef123456', '编辑资料', 'Bottom Sheet', 'Developer Menu',
                      '退出登录', '取消', '登录 / 注册', 'Development servers', '不允许', 'Don’t Allow'):
            with self.subTest(stale=stale), self.assertRaises(guest.FlowError):
                self.observe((None, self.profile), (None, node('', self.profile, node(stale))))
        self.assertEqual(self.tap.call_count, 10)

    def test_timeout_never_taps(self):
        with self.assertRaises(AgentStepError):
            self.observe((None, self.profile), AgentStepError('hierarchy_timeout'))
        self.assertEqual(self.tap.call_count, 1)

    def test_background_home_is_rejected(self):
        with self.assertRaises(guest.FlowError):
            self.observe((None, self.profile), (None, self.profile), (None, node('', self.home, node('Bottom Sheet'))))

    def test_failed_home_navigation_stops_before_home_capture(self):
        self.tap.side_effect = [{'status': 'passed'}, {'status': 'failed'}]
        with self.assertRaisesRegex(guest.FlowError, 'guest_home_navigation_failed'):
            self.observe((None, self.profile), (None, self.profile))
        self.assertEqual(self.tap.call_count, 2)
