"""Exercise the Bash entry point with synthetic Expo, Simulator and Maestro commands."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
UDID = '12345678-1234-1234-1234-123456789ABC'


class IosSmokeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        scripts = self.root / 'scripts'
        scripts.mkdir()
        for name in ('run-ios-smoke.sh', 'ios-target.cjs', 'device_lock.py'):
            shutil.copy(ROOT / 'scripts' / name, scripts)
        app = self.root / 'app'
        self.command('app/node_modules/.bin/expo', 'cat "$TEST_ROOT/config.json"')
        self.command('curl', 'cat "$TEST_ROOT/manifest.json"')
        self.command('xcrun', '''
case "$2" in
  list) cat "$TEST_ROOT/devices.json" ;;
  get_app_container) echo "$TEST_ROOT/App.app" ;;
  terminate) exit 3 ;;
  openurl) echo "$4" > "$TEST_ROOT/opened" ;;
  *) exit 1 ;;
esac''')
        self.command('plutil', '''
case "$2" in
  CFBundleIdentifier) echo "$INSTALLED_ID" ;;
  CFBundleShortVersionString) echo 54.0.7 ;;
  CFBundleVersion) echo 1 ;;
esac''')
        self.command('local-maestro', '''
if [ "$1" = --version ]; then echo 2.14.0; exit 0; fi
printf '%s\n' "$@" > "$TEST_ROOT/args"
exit "$TEST_EXIT"''')
        self.config = {'sdkVersion': '54.0.0', 'ios': {'bundleIdentifier': 'test.example.guest'},
                       'extra': {'network': {'public': {'apiBaseUrl': 'http://localhost:18080'}}}}
        self.manifest = {
            'extra': {'expoGo': {'developer': {'projectRoot': str(app)}}, 'expoClient': self.config},
            'launchAsset': {'url': 'http://127.0.0.1:8003/entry.bundle?platform=ios&dev=false'},
        }
        self.device = {'udid': UDID, 'isAvailable': True, 'state': 'Booted'}
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", TEST_ROOT=str(self.root),
                        TENNIS_APP_NETWORK_CONFIG=str(self.root / 'config.json'), IOS_DEVICE_ID=UDID,
                        MAESTRO_BIN=str(self.root / 'local-maestro'), TEST_EXIT='0', INSTALLED_ID='test.example.guest')

    def command(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o700)

    def smoke(self, *args):
        devices = {'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-27-0': [self.device]}}
        for name, value in [('config', self.config), ('manifest', self.manifest), ('devices', devices)]:
            (self.root / f'{name}.json').write_text(json.dumps(value))
        return subprocess.run(['bash', 'scripts/run-ios-smoke.sh', str(self.root), *args],
                              cwd=self.root, env=self.env, text=True, capture_output=True, timeout=15)

    def test_guest_navigation_checks_both_sides_of_return(self):
        flow = (ROOT / 'maestro/ios-guest-navigation.yaml').read_text()
        after_close = flow.split("- tapOn: '^关闭登录$'")[1]
        self.assertIn("notVisible: '^登录网球账户$'", after_close)
        self.assertIn("visible: '^关注内容需要登录$'", after_close)
        self.assertNotIn('inputText', flow)
        self.assertNotIn('clearState', (ROOT / 'maestro/ios-expo-go.yaml').read_text())

    def test_native_requires_identity_before_device_selection(self):
        del self.config['ios']
        del self.env['IOS_DEVICE_ID']
        result = self.smoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ios.bundleIdentifier', result.stderr)

    def test_invalid_api_origin(self):
        for origin in ('http://10.0.2.2:18080', 'https://example.com:443', 'http://localhost:65536'):
            with self.subTest(origin=origin):
                self.config['extra']['network']['public']['apiBaseUrl'] = origin
                self.assertIn('loopback', self.smoke().stderr)

    def test_device_must_match_and_be_available(self):
        for change in ({'state': 'Shutdown'}, {'udid': UDID + '0'}, {'isAvailable': False}):
            with self.subTest(change=change):
                self.device = dict(udid=UDID, state='Booted', isAvailable=True) | change
                self.assertIn('not booted', self.smoke().stderr)
        self.assertFalse((self.root / 'args').exists())

    def test_native_passes_selected_target_and_propagates_failure(self):
        self.env['TEST_EXIT'] = '7'
        result = self.smoke()
        self.assertEqual(result.returncode, 7, result.stderr)
        args = (self.root / 'args').read_text().splitlines()
        self.assertEqual(args[:3], ['test', '--device', UDID])
        self.assertIn('MAESTRO_IOS_APP_ID=test.example.guest', args)
        self.assertEqual(args[-1], 'maestro/ios-guest-smoke.yaml')

    def test_wrong_installed_bundle_blocks_launch(self):
        self.assertIn('Installed app ID mismatch', self.smoke('--expo-go', '8003').stderr)
        self.assertFalse((self.root / 'opened').exists())

    def test_metro_must_serve_selected_checkout_and_api(self):
        self.env['INSTALLED_ID'] = 'host.exp.Exponent'
        self.manifest['extra']['expoGo']['developer']['projectRoot'] = '/other'
        self.assertIn('mismatch', self.smoke('--expo-go', '8003').stderr)
        self.manifest['extra']['expoGo']['developer']['projectRoot'] = str(self.root / 'app')
        self.manifest['extra']['expoClient'] = dict(self.config, extra={})
        self.assertIn('mismatch', self.smoke('--expo-go', '8003').stderr)
        self.assertFalse((self.root / 'opened').exists())

    def test_expo_go_opens_only_local_ios_bundle(self):
        self.env['INSTALLED_ID'] = 'host.exp.Exponent'
        del self.config['ios']
        self.assertIn('local iOS Metro', self.smoke('--expo-go', '8004').stderr)
        result = self.smoke('--expo-go', '8003')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'opened').read_text().strip(), 'exp://127.0.0.1:8003')
        self.assertIn('maestro/ios-expo-go.yaml', (self.root / 'args').read_text())

    def test_journal_agent_prepare_opens_current_metro_and_stops_before_choice(self):
        self.env['INSTALLED_ID'] = 'host.exp.Exponent'
        result = self.smoke('--journal-agent-prepare', '8003')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'opened').read_text().strip(), 'exp://127.0.0.1:8003')
        self.assertIn('maestro/ios-agent-journal-prepare.yaml', (self.root / 'args').read_text())
        flow = (ROOT / 'maestro/ios-agent-journal-prepare.yaml').read_text()
        self.assertIn("assertVisible: '^记录练习，.+$'", flow)
        self.assertIn("assertVisible: '^记录比赛，.+$'", flow)
        self.assertIn("assertVisible: '^记录课程，.+$'", flow)
        self.assertNotIn("tapOn: '^记录练习", flow)
        self.assertNotIn("tapOn: '^记录比赛", flow)
        self.assertNotIn("tapOn: '^记录课程", flow)
