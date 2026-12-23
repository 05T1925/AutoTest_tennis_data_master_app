"""Validate product build identity without guessing native application IDs."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "adapters" / "tennis_backend"))
sys.path.insert(0, str(ROOT / "scripts"))
from artifact_hash import sha256_path  # noqa: E402
from local_network import NetworkError, matching_network  # noqa: E402


PLATFORMS = ("ios", "android")
ID_KEYS = {"ios": "bundleIdentifier", "android": "package"}
ID_PATTERNS = {
    "ios": re.compile(r"[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)+\Z"),
    "android": re.compile(r"(?:[A-Za-z][A-Za-z0-9_]*\.)+[A-Za-z][A-Za-z0-9_]*\Z"),
}


class BuildIdentityError(ValueError):
    """A product identity or build artifact cannot be trusted for device tests."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise BuildIdentityError(message)


def capture(args: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None,
            timeout: int = 30) -> str:
    try:
        return subprocess.run(args, cwd=cwd, env=env, check=True, capture_output=True,
                              text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        raise BuildIdentityError("Could not read the product build identity command output.") from None


def product_commit(app_repo: Path) -> str:
    value = capture(["git", "rev-parse", "HEAD"], cwd=app_repo)
    require(re.fullmatch(r"[0-9a-f]{40}", value), "Product checkout HEAD is not a full commit SHA.")
    return value


def expo_config(app_repo: Path, env: dict[str, str] | None = None) -> dict[str, Any]:
    app_dir = app_repo / "app"
    require((app_dir / "package.json").is_file(), "--app-repo must contain app/package.json.")
    try:
        config = json.loads(capture(["./node_modules/.bin/expo", "config", "--type", "public", "--json"],
                                   cwd=app_dir, env=env))
    except json.JSONDecodeError:
        raise BuildIdentityError("Expo public configuration is not valid JSON.") from None
    require(isinstance(config, dict), "Expo public configuration must be an object.")
    return config


def _origin(config: dict[str, Any], platform: str) -> str:
    value = config.get("extra", {}).get("network", {}).get("public", {}).get("apiBaseUrl")
    host = r"127\.0\.0\.1" if platform == "ios" else r"10\.0\.2\.2"
    require(isinstance(value, str) and re.fullmatch(rf"http://{host}:[1-9][0-9]{{0,4}}", value),
            f"Expo must expose a local {platform} API origin.")
    return value


def _native_identity(config: dict[str, Any], platform: str) -> str:
    key = ID_KEYS[platform]
    section = config.get(platform)
    value = section.get(key) if isinstance(section, dict) else None
    require(isinstance(value, str) and ID_PATTERNS[platform].fullmatch(value)
            and value not in {"host.exp.Exponent", "com.smile.gifmaker"},
            f"Product handoff required: confirm Expo {platform}.{key}; no ID was guessed.")
    return value


def artifact_candidates(app_repo: Path, platform: str) -> list[Path]:
    suffix = ".app" if platform == "ios" else ".apk"
    found: list[Path] = []
    for current, dirs, files in os.walk(app_repo):
        dirs[:] = [name for name in dirs if name not in {
            ".git", "node_modules", "artifacts", ".expo", "Pods", "DerivedData",
        }]
        here = Path(current)
        if platform == "ios" and here.suffix == ".app":
            found.append(here)
            dirs[:] = []
            continue
        for filename in files:
            candidate = here / filename
            if candidate.suffix == suffix and not candidate.is_symlink():
                found.append(candidate)
    return sorted(path.resolve() for path in found)


def _ios_artifact(path: Path, app_id: str) -> dict[str, Any]:
    require(path.suffix == ".app" and path.is_dir(), "iOS build artifact must be a Simulator .app directory.")
    plist_path = path / "Info.plist"
    require(plist_path.is_file(), "iOS Simulator .app is missing Info.plist.")
    try:
        with plist_path.open("rb") as stream:
            info = plistlib.load(stream)
    except (OSError, plistlib.InvalidFileException):
        raise BuildIdentityError("Could not read the iOS Simulator .app Info.plist.") from None
    require(info.get("CFBundleIdentifier") == app_id, "The iOS .app bundle ID differs from Expo configuration.")
    require("iPhoneSimulator" in info.get("CFBundleSupportedPlatforms", []),
            "The iOS artifact is not marked as an iPhone Simulator build.")
    require((path / "main.jsbundle").is_file(),
            "The iOS Simulator .app must contain an embedded main.jsbundle.")
    version, build = info.get("CFBundleShortVersionString"), info.get("CFBundleVersion")
    require(isinstance(version, str) and isinstance(build, str) and version and build,
            "The iOS .app must contain CFBundleShortVersionString and CFBundleVersion.")
    try:
        digest = sha256_path(path)
    except (OSError, ValueError):
        raise BuildIdentityError("Could not hash the iOS Simulator .app contents.") from None
    return {"artifact_kind": "ios-simulator-app", "version_name": version,
            "build_number": build, "artifact_sha256": digest}


def android_artifact_manifest(path: Path, app_id: str) -> dict[str, Any]:
    require(path.suffix == ".apk" and path.is_file(), "Android build artifact must be an APK file.")
    tool = shutil.which("apkanalyzer") or shutil.which("aapt")
    require(tool is not None, "Install Android build-tools/apkanalyzer to read APK application ID and version.")
    if Path(tool).name == "apkanalyzer":
        application_id = capture([tool, "manifest", "application-id", str(path)])
        version_name = capture([tool, "manifest", "version-name", str(path)])
        build_number = capture([tool, "manifest", "version-code", str(path)])
    else:
        output = capture([tool, "dump", "badging", str(path)])
        match = re.search(r"package: name='([^']+)' versionCode='([^']*)' versionName='([^']*)'", output)
        require(match is not None, "aapt did not report an Android APK package and version.")
        application_id, build_number, version_name = match.groups()
    require(application_id == app_id, "The Android APK application ID differs from Expo configuration.")
    require(version_name and build_number, "The Android APK must report version name and version code.")
    return {"artifact_kind": "android-apk", "version_name": version_name,
            "build_number": build_number, "artifact_sha256": sha256_path(path)}


def build_manifest(app_repo: Path, platform: str, network_config: Path, *,
                   artifact: Path | None = None, runtime: str | None = None,
                   source: str | None = None,
                   env: dict[str, str] | None = None) -> dict[str, Any]:
    require(platform in PLATFORMS, "Platform must be ios or android.")
    app_repo = app_repo.expanduser().resolve()
    network_config = network_config.expanduser().resolve()
    config = expo_config(app_repo, env)
    app_id = _native_identity(config, platform)
    api_origin = _origin(config, platform)
    try:
        port, expected_origin = matching_network(app_repo, str(network_config), platform)
    except NetworkError as error:
        raise BuildIdentityError(str(error)) from None
    require(expected_origin == api_origin, "Expo and product network configuration expose different API origins.")
    result: dict[str, Any] = {
        "manifest_version": 1,
        "product_commit": product_commit(app_repo),
        "platform": platform,
        "app_id": app_id,
        "expo_sdk_version": config.get("sdkVersion"),
        "version_name": config.get("version"),
        "build_number": config.get(platform, {}).get("buildNumber")
        if platform == "ios" else config.get("android", {}).get("versionCode"),
        "api_origin": api_origin,
        "backend_port": port,
        "runtime": runtime,
        "artifact_path": None,
        "artifact_kind": None,
        "artifact_sha256": None,
        "ready_for_device": False,
    }
    if artifact is None:
        return result
    artifact = artifact.expanduser()
    require(runtime is not None and runtime.strip(), "Pass the confirmed device runtime when recording a build artifact.")
    details = _ios_artifact(artifact, app_id) if platform == "ios" else android_artifact_manifest(artifact, app_id)
    require(isinstance(source, str) and source.strip(),
            "Record the confirmed artifact source, such as a product CI build URL or local build command.")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{2,199}", source.strip()) is not None,
            "Use a short build provenance label without credentials, query parameters or whitespace.")
    result.update(details, artifact_path=str(artifact), artifact_source=source.strip(),
                  runtime=runtime, ready_for_device=True)
    require(result["version_name"] in (None, details["version_name"]),
            "Build artifact version differs from Expo configuration.")
    if result["build_number"] is not None:
        require(str(result["build_number"]) == str(details["build_number"]),
                "Build artifact number differs from Expo configuration.")
    return result


def handoff_checklist(app_repo: Path, platform: str, network_config: Path | None,
                      env: dict[str, str] | None = None,
                      artifact: Path | None = None) -> dict[str, Any]:
    missing: list[str] = []
    observed: dict[str, Any] = {"platform": platform}
    try:
        app_repo = app_repo.expanduser().resolve()
        if network_config is not None:
            env = dict(os.environ, **(env or {}),
                       TENNIS_APP_NETWORK_CONFIG=str(network_config.expanduser().resolve()))
        config = expo_config(app_repo, env)
        observed.update({"product_commit": product_commit(app_repo),
                         "sdk_version": config.get("sdkVersion"),
                         "version_name": config.get("version")})
        candidates = [artifact.expanduser().resolve()] if artifact is not None else artifact_candidates(app_repo, platform)
        observed["artifact_candidates"] = [str(path) for path in candidates]
        key = ID_KEYS.get(platform)
        value = config.get(platform, {}).get(key) if key else None
        observed["app_id"] = value
        if not isinstance(value, str) or not ID_PATTERNS[platform].fullmatch(value):
            missing.append(f"{platform}.{key}")
        if network_config is None:
            missing.append("isolated TENNIS_APP_NETWORK_CONFIG")
        else:
            observed["api_origin"] = _origin(config, platform)
    except BuildIdentityError as error:
        missing.append(str(error))
    if not observed.get("artifact_candidates"):
        missing.append("confirmed iOS Simulator .app" if platform == "ios" else "confirmed Android debug APK")
    else:
        missing.append("artifact identity, build source and runtime must be confirmed before device use")
    if platform == "android":
        missing.append("Android emulator image/license decision")
    return {"manifest_version": 1, "status": "blocked" if missing else "ready",
            "missing": list(dict.fromkeys(missing)), "observed": observed,
            "next_actions": [
                "Product owner confirms the native application ID from an existing build configuration.",
                "Provide a build artifact whose embedded identity matches that configuration.",
                "Record the runtime, API origin, commit and SHA-256 before any device write.",
            ]}


def write_json(path: Path, value: dict[str, Any]) -> None:
    path = path.expanduser()
    require(not path.is_symlink(), "Refusing to overwrite a symlinked build manifest path.")
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="Write a product handoff checklist without controlling a device")
    check.add_argument("--app-repo", required=True, type=Path)
    check.add_argument("--platform", choices=PLATFORMS, required=True)
    check.add_argument("--network-config", type=Path)
    check.add_argument("--artifact", type=Path,
                       help="Explicit product artifact to include in the handoff inventory")
    check.add_argument("--output", required=True, type=Path)
    create = sub.add_parser("create", help="Create a trusted build identity manifest")
    create.add_argument("--app-repo", required=True, type=Path)
    create.add_argument("--platform", choices=PLATFORMS, required=True)
    create.add_argument("--network-config", required=True, type=Path)
    create.add_argument("--artifact", required=True, type=Path)
    create.add_argument("--runtime", required=True)
    create.add_argument("--source", required=True,
                        help="Verified build provenance, such as a CI build URL or local build command")
    create.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "check":
            value = handoff_checklist(args.app_repo, args.platform, args.network_config,
                                      artifact=args.artifact)
            write_json(args.output, value)
            print(json.dumps(value, ensure_ascii=False))
            return 0 if value["status"] == "ready" else 1
        env = dict(os.environ, TENNIS_APP_NETWORK_CONFIG=str(args.network_config.expanduser().resolve()))
        value = build_manifest(args.app_repo, args.platform, args.network_config,
                               artifact=args.artifact, runtime=args.runtime, source=args.source, env=env)
        write_json(args.output, value)
        print(json.dumps(value, ensure_ascii=False))
        return 0
    except BuildIdentityError as error:
        print(f"Build identity: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
