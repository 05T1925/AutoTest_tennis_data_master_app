#!/usr/bin/env bash
set -euo pipefail

main() {
cd "$(dirname "${BASH_SOURCE[0]}")/.."
fail() { printf 'iOS smoke: %s\n' "$*" >&2; exit 1; }

[[ -d "${1:-}/app" ]] || fail 'Usage: bash scripts/run-ios-smoke.sh /absolute/product/checkout [--expo-go port]'
app_repo="$(cd "$1" && pwd -P)"
mode=native
flow=maestro/ios-guest-smoke.yaml
if [[ $# == 3 && $2 == --expo-go ]]; then
  mode=expo-go
  flow=maestro/ios-expo-go.yaml
elif [[ $# == 3 && $2 == --journal-agent-prepare ]]; then
  mode=expo-go
  flow=maestro/ios-agent-journal-prepare.yaml
elif [[ $# != 1 ]]; then
  fail 'Expected a checkout and optional --expo-go or --journal-agent-prepare port.'
fi

[[ -x "$app_repo/app/node_modules/.bin/expo" ]] || fail 'Run npm ci --prefix app first.'
[[ "${TENNIS_APP_NETWORK_CONFIG:-}" = /* && -f "${TENNIS_APP_NETWORK_CONFIG:-}" ]] ||
  fail 'Set TENNIS_APP_NETWORK_CONFIG to the isolated iOS smoke config used by Metro.'
export EXPO_NO_TELEMETRY=1 MAESTRO_CLI_NO_ANALYTICS=1
bundle_id="$(node scripts/ios-target.cjs "$app_repo" "$mode" "${3:-}")"

command -v xcrun >/dev/null || fail 'Xcode command-line tools (xcrun) are missing from PATH.'
[[ "${IOS_DEVICE_ID:-}" =~ ^[A-Fa-f0-9-]{36}$ ]] || fail 'Set IOS_DEVICE_ID to a dedicated Simulator UDID.'
runtime="$(xcrun simctl list devices --json | node -e '
  const { devices } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
  const match = Object.entries(devices).find(([runtime, list]) =>
    runtime.includes(".iOS-") && list.some(device => device.udid === process.env.IOS_DEVICE_ID &&
      device.isAvailable === true && device.state === "Booted"));
  if (!match) process.exit(1);
  console.log(match[0]);
')" || fail 'The selected iOS Simulator is missing, unavailable or not booted.'
container="$(xcrun simctl get_app_container "$IOS_DEVICE_ID" "$bundle_id" app)" ||
  fail "Install $bundle_id on the selected Simulator first."
plist="$container/Info.plist"
[[ "$(plutil -extract CFBundleIdentifier raw "$plist")" == "$bundle_id" ]] || fail 'Installed app ID mismatch.'
version="$(plutil -extract CFBundleShortVersionString raw "$plist")"
build="$(plutil -extract CFBundleVersion raw "$plist")"
if [[ $mode == expo-go && $version != 54.* ]]; then
  fail 'Install Expo Go SDK 54 for iOS Simulator.'
fi

maestro_bin="${MAESTRO_BIN:-maestro}"
command -v "$maestro_bin" >/dev/null || fail 'Set MAESTRO_BIN to the installed Maestro CLI 2.14.0 executable.'
"$maestro_bin" --version | grep -Fx '2.14.0' >/dev/null || fail 'Use Maestro CLI 2.14.0 with JDK 17.'

umask 077
mkdir -p artifacts/maestro
artifacts="$(mktemp -d "$PWD/artifacts/maestro/ios-guest-$mode.XXXXXX")"
printf 'Maestro artifacts: %s\n' "$artifacts"
printf 'mode=%s\nruntime=%s\nudid=%s\nbundle=%s\nversion=%s\nbuild=%s\n' \
  "$mode" "$runtime" "$IOS_DEVICE_ID" "$bundle_id" "$version" "$build" > "$artifacts/target.txt"
if [[ $mode == expo-go ]]; then
  # A running Expo session can retain another project's screen. ESRCH means it was already stopped.
  xcrun simctl terminate "$IOS_DEVICE_ID" "$bundle_id" 2>"$artifacts/terminate.log" ||
    [[ $? == 3 ]] || fail 'Could not stop the previous Expo Go session.'
  xcrun simctl openurl "$IOS_DEVICE_ID" "exp://127.0.0.1:$3"
fi
"$maestro_bin" test --device "$IOS_DEVICE_ID" -e "MAESTRO_IOS_APP_ID=$bundle_id" \
  --debug-output "$artifacts/debug" --flatten-debug-output \
  --test-output-dir "$artifacts/screenshots" \
  --format junit --output "$artifacts/junit.xml" \
  "$flow" 2>&1 | tee "$artifacts/maestro.log"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  script_path="$(cd "$(dirname "$0")" && pwd -P)/$(basename "$0")"
  if [[ "${IOS_DEVICE_ID:-}" =~ ^[A-Fa-f0-9-]{36}$ ]]; then
    exec python3 "$(dirname "$script_path")/device_lock.py" --platform ios --device "$IOS_DEVICE_ID" -- \
      bash -c 'source "$1"; main "${@:2}"' _ "$script_path" "$@"
  fi
  main "$@"
fi
