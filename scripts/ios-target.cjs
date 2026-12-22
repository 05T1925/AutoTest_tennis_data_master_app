// Resolve the target from Expo. Expo Go also needs a live Metro manifest.
const { execFileSync } = require('node:child_process');
const { realpathSync } = require('node:fs');
const path = require('node:path');

const [repo, mode, port] = process.argv.slice(2);
const app = realpathSync(path.join(repo, 'app'));
const config = JSON.parse(execFileSync('./node_modules/.bin/expo', ['config', '--type', 'public', '--json'], {
  cwd: app, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'],
}));
const id = config.ios?.bundleIdentifier;
const apiOrigin = config.extra?.network?.public?.apiBaseUrl;

function fail(message) {
  console.error('iOS smoke: ' + message);
  process.exit(1);
}

if (mode === 'native' && !/^[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9-]+)+$/.test(id ?? '')) {
  fail('Expo must resolve ios.bundleIdentifier from a confirmed mobile build configuration.');
}
const match = /^https?:\/\/(127\.0\.0\.1|localhost):([1-9]\d{0,4})$/.exec(apiOrigin);
if (!match || Number(match[2]) > 65535) {
  fail('Use a loopback public.apiBaseUrl with a valid local port.');
}
if (mode === 'native') {
  console.log(id);
  process.exit(0);
}
if (mode !== 'expo-go' || !/^[1-9]\d{0,4}$/.test(port) || Number(port) > 65535 || port === match[2]) {
  fail('Specify a local Metro port distinct from the API port.');
}
const origin = 'http://127.0.0.1:' + port;
const manifest = JSON.parse(execFileSync('curl', [
  '-q', '--noproxy', '*', '-fsS', '--max-time', '5', '-H', 'expo-platform: ios',
  '-H', 'accept: application/expo+json', origin + '/',
], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));
const { expoGo, expoClient } = manifest.extra ?? {};
if (expoGo?.developer?.projectRoot !== app || expoClient?.sdkVersion !== config.sdkVersion ||
    !config.sdkVersion?.startsWith('54.') || expoClient?.extra?.network?.public?.apiBaseUrl !== apiOrigin) {
  fail('Metro checkout, SDK 54 or API origin mismatch.');
}
const bundle = new URL(manifest.launchAsset.url);
if (bundle.origin !== origin || bundle.searchParams.get('platform') !== 'ios' ||
    bundle.username || bundle.password || bundle.searchParams.get('dev') !== 'false') {
  fail('Expected a local iOS Metro bundle started with --no-dev.');
}
console.log('host.exp.Exponent');
