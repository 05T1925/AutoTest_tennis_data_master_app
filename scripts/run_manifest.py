"""Safe, versioned manifests shared by device runners and AI evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
from typing import Any
from uuid import UUID


RUN_MANIFEST_VERSION = 1


class ManifestError(ValueError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ManifestError(message)


def _uuid(value: str, label: str) -> str:
    try:
        parsed = str(UUID(value))
    except (ValueError, AttributeError):
        raise ManifestError(f"{label} must be a UUID.") from None
    return parsed


def create_run_manifest(*, request_id: str, run_id: str, platform: str, task: str,
                        app_id: str, api_origin: str, product_commit: str,
                        autotest_commit: str, build_id: str, build_source: str,
                        fixture: dict[str, Any],
                        devices: dict[str, Any], flow_revision: str, owner: str) -> dict[str, Any]:
    require(platform in {"ios", "android"}, "manifest platform must be ios or android.")
    require(task and flow_revision and owner, "manifest task, flow revision and owner are required.")
    require(len(run_id) == 12 and all(char in "0123456789abcdef" for char in run_id),
            "manifest run_id must be a 12-character lowercase hex value.")
    require(re.fullmatch(r"[0-9a-f]{64}", build_id) is not None,
            "manifest build_id must be a 64-character SHA-256 digest.")
    require(re.fullmatch(r"[0-9a-f]{40}", product_commit) is not None
            and re.fullmatch(r"[0-9a-f]{40}", autotest_commit) is not None,
            "manifest commits must be full Git SHA-1 values.")
    require(app_id and api_origin and re.match(r"^https?://", api_origin)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{2,199}", build_source.strip()) is not None,
            "manifest app ID, API origin and build source are required.")
    require(re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", owner) is not None,
            "manifest owner must be a short non-secret label.")
    require(isinstance(fixture, dict) and isinstance(devices, dict),
            "manifest fixture and devices must be objects.")
    return {
        "manifest_version": RUN_MANIFEST_VERSION,
        "request_id": _uuid(request_id, "request_id"),
        "run_id": run_id,
        "task": task,
        "flow_revision": flow_revision,
        "owner": owner,
        "platform": platform,
        "app_id": app_id,
        "api_origin": api_origin,
        "product_commit": product_commit,
        "autotest_commit": autotest_commit,
        "build_id": build_id,
        "build_source": build_source.strip(),
        "fixture": fixture,
        "devices": devices,
        "status": "claimed",
        "evidence": {
            "junit": [],
            "screenshots": [],
            "page_trees": [],
            "fixture_log": None,
            "verify": None,
            "cleanup": None,
        },
    }


def write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    require(manifest.get("manifest_version") == RUN_MANIFEST_VERSION,
            "Unsupported run manifest version.")
    path = path.expanduser()
    require(not path.is_symlink(), "Refusing to overwrite a symlinked run manifest path.")
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def add_evidence(manifest: dict[str, Any], category: str, relative_path: str) -> None:
    require(category in {"junit", "screenshots", "page_trees"},
            "Evidence category must be junit, screenshots or page_trees.")
    require(relative_path and not Path(relative_path).is_absolute() and ".." not in Path(relative_path).parts,
            "Evidence paths must be relative to the run artifact directory.")
    evidence = manifest.setdefault("evidence", {}).setdefault(category, [])
    if relative_path not in evidence:
        evidence.append(relative_path)


def finalize_manifest(path: Path, cleanup_path: Path) -> dict[str, Any]:
    path = path.expanduser()
    cleanup_path = cleanup_path.expanduser()
    require(not path.is_symlink() and not cleanup_path.is_symlink(),
            "Manifest and cleanup receipt paths must be regular local paths.")
    path = path.resolve()
    cleanup_path = cleanup_path.resolve()
    for label, target in (("run manifest", path), ("cleanup receipt", cleanup_path)):
        info = target.stat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600,
                f"The {label} must be a private current-user regular file (0600).")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    receipt = json.loads(cleanup_path.read_text(encoding="utf-8"))
    require(manifest.get("manifest_version") == RUN_MANIFEST_VERSION,
            "Unsupported run manifest version.")
    require(manifest.get("status") == "verified"
            and manifest.get("evidence", {}).get("verify")
            and manifest.get("evidence", {}).get("junit"),
            "Only a UI and business verified run with JUnit evidence can be finalized.")
    fixture = manifest.get("fixture", {})
    require(receipt.get("run_id") == fixture.get("run_id")
            and receipt.get("schema") == fixture.get("schema")
            and receipt.get("schema_absent") is True
            and receipt.get("fixture_files_absent") is True,
            "Cleanup receipt does not confirm this run's schema and fixture directory are absent.")
    try:
        relative = cleanup_path.relative_to(path.parent).as_posix()
    except ValueError:
        raise ManifestError("Cleanup receipt must live under the run artifact directory.") from None
    manifest["status"] = "passed"
    manifest.setdefault("evidence", {})["cleanup"] = relative
    write_manifest(path, manifest)
    compatibility_path = path.with_name("run.json")
    if compatibility_path.is_file():
        write_manifest(compatibility_path, manifest)
    return manifest
