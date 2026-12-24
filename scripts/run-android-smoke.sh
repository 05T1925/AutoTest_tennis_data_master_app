#!/usr/bin/env bash
set -euo pipefail

main() {
cd "$(dirname "${BASH_SOURCE[0]}")/.."

fail() { printf 'Android smoke: %s\n' "$*" >&2; exit 1; }

[[ $# == 1 && -d "$1/app" ]] || fail 'Usage: bash scripts/run-android-smoke.sh /absolute/product/checkout'
app_repo="$(cd "$1" && pwd)"

[[ -x "$app_repo/app/node_modules/.bin/expo" ]] || fail 'Run npm ci --prefix app first.'
[[ "${TENNIS_APP_NETWORK_CONFIG:-}" = /* && -f "${TENNIS_APP_NETWORK_CONFIG:-}" ]] ||
  fail 'Set TENNIS_APP_NETWORK_CONFIG to the absolute path of the isolated smoke config used by Metro.'

# Use the resolved Expo config so a missing package or a remote API never falls back to a default.
export EXPO_NO_TELEMETRY=1 MAESTRO_CLI_NO_ANALYTICS=1
app_id="$(cd "$app_repo/app" && ./node_modules/.bin/expo config --type public --json | node -e '
  const { android, extra } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
  const id = android?.package;
  const apiOrigin = extra?.network?.public?.apiBaseUrl;
  if (!/^([A-Za-z][A-Za-z0-9_]*\.)+[A-Za-z][A-Za-z0-9_]*$/.test(id ?? "")) {
    console.error("Android smoke: Expo must resolve android.package from a confirmed mobile build configuration.");
    process.exit(1);
  }
  if (!/^http:\/\/10\.0\.2\.2:\d+$/.test(apiOrigin ?? "")) {
    console.error("Android smoke: configure public.apiBaseUrl as http://10.0.2.2:<local-port> in the smoke config.");
    process.exit(1);
  }
  console.log(id);
')"

[[ "${ANDROID_SERIAL:-}" =~ ^emulator-[0-9]+$ ]] || fail 'Set ANDROID_SERIAL to a dedicated emulator serial from adb devices.'
command -v adb >/dev/null || fail 'Android SDK platform-tools (adb) is missing from PATH.'
[[ "$(adb -s "$ANDROID_SERIAL" get-state 2>/dev/null)" == device &&
   "$(adb -s "$ANDROID_SERIAL" shell getprop sys.boot_completed | tr -d '\r')" == 1 ]] ||
  fail 'The selected emulator is not booted.'
adb -s "$ANDROID_SERIAL" shell pm path "$app_id" | grep '^package:' >/dev/null ||
  fail "Install the local Android debug build ($app_id) on $ANDROID_SERIAL first."

command -v maestro >/dev/null || fail 'Maestro CLI 2.14.0 is missing from PATH.'
maestro --version | grep -Fx '2.14.0' >/dev/null || fail 'Use Maestro CLI 2.14.0 with JDK 17.'

umask 077
mkdir -p artifacts/maestro
artifacts="$(mktemp -d "$PWD/artifacts/maestro/android-guest.XXXXXX")"
printf 'Maestro artifacts: %s\n' "$artifacts"
maestro test --device "$ANDROID_SERIAL" -e "MAESTRO_APP_ID=$app_id" \
  --debug-output "$artifacts/debug" --flatten-debug-output \
  --test-output-dir "$artifacts/screenshots" \
  --format junit --output "$artifacts/junit.xml" \
  maestro/android-guest-smoke.yaml 2>&1 | tee "$artifacts/maestro.log"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  script_path="$(cd "$(dirname "$0")" && pwd -P)/$(basename "$0")"
  if [[ "${ANDROID_SERIAL:-}" =~ ^emulator-[0-9]+$ ]]; then
    exec python3 "$(dirname "$script_path")/device_lock.py" --platform android --device "$ANDROID_SERIAL" -- \
      bash -c 'source "$1"; main "${@:2}"' _ "$script_path" "$@"
  fi
  main "$@"
fi
