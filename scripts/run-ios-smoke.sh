#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

fail() { printf 'iOS smoke: %s\n' "$*" >&2; exit 1; }

[[ $# == 1 && -d "$1/app" ]] || fail 'Usage: bash scripts/run-ios-smoke.sh /absolute/product/checkout'
app_repo="$(cd "$1" && pwd)"

[[ -x "$app_repo/app/node_modules/.bin/expo" ]] || fail 'Run npm ci --prefix app first.'
[[ "${TENNIS_APP_NETWORK_CONFIG:-}" = /* && -f "${TENNIS_APP_NETWORK_CONFIG:-}" ]] ||
  fail 'Set TENNIS_APP_NETWORK_CONFIG to the isolated iOS smoke config used by Metro.'
[[ "${IOS_DEVICE_ID:-}" =~ ^[A-Fa-f0-9-]{20,}$ ]] ||
  fail 'Set IOS_DEVICE_ID to a dedicated booted Simulator UDID.'

command -v xcrun >/dev/null || fail 'Xcode command-line tools (xcrun) are missing from PATH.'
[[ "$(xcrun simctl list devices | grep -F "$IOS_DEVICE_ID" | grep -c '(Booted)' || true)" == 1 ]] ||
  fail "The selected Simulator is not booted: $IOS_DEVICE_ID"

export EXPO_NO_TELEMETRY=1 MAESTRO_CLI_NO_ANALYTICS=1
bundle_id="$(cd "$app_repo/app" && ./node_modules/.bin/expo config --type public --json | node -e '
  const { ios, extra } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
  const id = ios?.bundleIdentifier;
  const apiOrigin = extra?.network?.public?.apiBaseUrl;
  if (!/^[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9-]+)+$/.test(id ?? "")) {
    console.error("iOS smoke: Expo must resolve ios.bundleIdentifier from a confirmed mobile build configuration.");
    process.exit(1);
  }
  if (!/^https?:\/\/(127\.0\.0\.1|localhost):\d+$/.test(apiOrigin ?? "")) {
    console.error("iOS smoke: configure public.apiBaseUrl as http://127.0.0.1:<local-port> for the Simulator.");
    process.exit(1);
  }
  console.log(id);
')"

xcrun simctl get_app_container "$IOS_DEVICE_ID" "$bundle_id" app >/dev/null 2>&1 ||
  fail "Install the local iOS debug build ($bundle_id) on $IOS_DEVICE_ID first."

command -v maestro >/dev/null || fail 'Maestro CLI 2.14.0 is missing from PATH.'
maestro --version | grep -Fx '2.14.0' >/dev/null || fail 'Use Maestro CLI 2.14.0 with JDK 17.'

umask 077
mkdir -p artifacts/maestro
artifacts="$(mktemp -d "$PWD/artifacts/maestro/ios-guest.XXXXXX")"
printf 'Maestro artifacts: %s\n' "$artifacts"
maestro test --device "$IOS_DEVICE_ID" -e "MAESTRO_IOS_APP_ID=$bundle_id" \
  --debug-output "$artifacts/debug" --flatten-debug-output \
  --test-output-dir "$artifacts/screenshots" \
  --format junit --output "$artifacts/junit.xml" \
  maestro/ios-guest-smoke.yaml 2>&1 | tee "$artifacts/maestro.log"
