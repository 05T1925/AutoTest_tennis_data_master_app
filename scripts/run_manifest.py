"""Safe, versioned manifests shared by device runners and AI evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import xml.etree.ElementTree as ET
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


def _private_json(path: Path, label: str) -> dict[str, Any]:
    require(not path.is_symlink(), f"The {label} cannot be a symlink.")
    try:
        info = path.stat()
    except OSError:
        raise ManifestError(f"Missing {label}.") from None
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 1024 * 1024,
            f"The {label} must be a private current-user regular file (0600).")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ManifestError(f"The {label} is missing or corrupt.") from None
    require(isinstance(value, dict), f"The {label} must contain a JSON object.")
    return value


def _evidence_path(root: Path, relative: Any, label: str) -> Path:
    require(isinstance(relative, str) and relative and not Path(relative).is_absolute()
            and ".." not in Path(relative).parts, f"Invalid {label} evidence path.")
    target = (root / relative).resolve()
    require(target.is_relative_to(root.resolve()), f"{label} evidence escapes the run directory.")
    return target


def _validate_stage_junit(path: Path, stage: str, record: dict[str, Any]) -> None:
    require(record.get("status") == "passed" and record.get("exit_code") == 0,
            f"Stage {stage} did not finish successfully.")
    stage_receipt = _private_json(path.parent / "stage-result.json", f"{stage} stage receipt")
    require(stage_receipt.get("stage") == stage and stage_receipt.get("status") == "passed"
            and stage_receipt.get("exit_code") == 0,
            f"Stage {stage} receipt does not match the manifest.")
    try:
        info = path.stat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 1024 * 1024,
                f"Stage {stage} JUnit must be private and bounded.")
        content = path.read_bytes()
    except OSError:
        raise ManifestError(f"Stage {stage} JUnit is missing or corrupt.") from None
    validate_junit_case(content, stage, f"maestro/message/{stage}.yaml")


def validate_junit_case(content: bytes, stage: str, flow: str, *, device: str | None = None,
                        passed: bool = True) -> None:
    """Validate the precise Maestro case, including a retained failed attempt."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        raise ManifestError(f"Stage {stage} JUnit is corrupt.") from None
    suites = list(root.iter("testsuite"))
    cases = list(root.iter("testcase"))
    require(root.tag in {"testsuite", "testsuites"} and len(suites) == len(cases) == 1
            and suites[0].find("testcase") is cases[0], f"Stage {stage} JUnit must contain one testcase.")
    suite, case = suites[0], cases[0]
    if device is not None:
        require(suite.get("device", "").endswith(" - " + device), f"Stage {stage} JUnit device mismatch.")
    try:
        counts = tuple(int(suite.get(key, "0")) for key in ("tests", "failures", "errors", "skipped"))
    except ValueError:
        raise ManifestError(f"Stage {stage} JUnit has invalid counts.") from None
    require(counts == (1, int(not passed), 0, 0), f"Stage {stage} JUnit count mismatch.")
    actual_file = case.get("file", "").replace("\\", "/")
    expected_flow = Path(__file__).resolve().parents[1] / flow
    exact_flow = (actual_file == Path(flow).as_posix()
                  or Path(actual_file).is_absolute() and Path(actual_file).resolve() == expected_flow.resolve())
    require(".." not in Path(actual_file).parts and exact_flow,
            f"Stage {stage} JUnit flow identity does not match.")
    failures = [node.tag for node in case.iter() if node.tag in {"failure", "error", "skipped"}]
    require(case.get("status", "").upper() == ("SUCCESS" if passed else "ERROR")
            and failures == ([] if passed else ["failure"]), f"Stage {stage} JUnit outcome mismatch.")


def _validate_run_evidence(root: Path, manifest: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    fixture = manifest.get("fixture")
    require(isinstance(fixture, dict), "Manifest fixture identity is missing.")
    run_id, schema = fixture.get("run_id"), fixture.get("schema")
    require(re.fullmatch(r"[0-9a-f]{12}", str(run_id or ""))
            and schema == f"test_mobile_{run_id}", "Manifest fixture identity is invalid.")
    expected = ([("b-ready", "B"), ("a-send", "A"), ("b-receive", "B")]
                if manifest.get("task") == "two-account-message-foreground" else
                [("b-ready", "B"), ("b-background", "B"), ("a-send", "A"), ("b-restore", "B")]
                if manifest.get("task") == "two-account-message-background" else None)
    require(expected is not None, "Manifest task has no supported message stage contract.")
    stages = manifest.get("stage_results")
    require(isinstance(stages, list) and [(x.get("stage"), x.get("device_alias")) for x in stages] == expected,
            "Manifest stage order or device identity is incomplete.")
    evidence = manifest.get("evidence")
    require(isinstance(evidence, dict) and isinstance(evidence.get("junit"), list),
            "Manifest JUnit evidence list is missing.")
    root = root.resolve()
    expected_junit = [f"{stage}/junit.xml" for stage, _role in expected]
    require(evidence["junit"] == expected_junit,
            "Manifest JUnit evidence must match the exact stage order.")
    for stage, _role in expected:
        record = next((item for item in stages if item.get("stage") == stage), None)
        require(isinstance(record, dict), f"Missing {stage} stage receipt.")
        expected_role = next(role for name, role in expected if name == stage)
        require(record.get("device_alias") == expected_role, f"Stage {stage} ran on the wrong device role.")
        relative = record.get("junit")
        path = _evidence_path(root, relative, f"{stage} JUnit")
        require(relative in evidence["junit"], f"Manifest does not reference {stage} JUnit.")
        _validate_stage_junit(path, stage, record)
    verify_path = _evidence_path(root, evidence.get("verify"), "verify")
    verify = _private_json(verify_path, "verify.log")
    require(verify.get("run_id") == run_id and verify.get("schema") == schema
            and type(verify.get("count")) is int and verify.get("count") == 1
            and isinstance(verify.get("message_id"), str) and verify["message_id"]
            and isinstance(verify.get("client_message_id"), str) and verify["client_message_id"],
            "verify.log does not match this run's unique message.")
    result = _private_json(root / "result.json", "result.json")
    expected_gate = "foreground" if manifest["task"].endswith("foreground") else "background"
    require(result.get("run_id") == run_id and result.get("gate") == expected_gate
            and result.get("verified") is True and result.get("message_id") == verify["message_id"]
            and result.get("client_message_id") == verify["client_message_id"]
            and result.get("schema") == schema
            and result.get("platform") == manifest.get("platform")
            and result.get("app_id") == manifest.get("app_id")
            and result.get("build_id") == manifest.get("build_id")
            and result.get("database") == fixture.get("database"),
            "result.json does not match manifest and verify.log.")
    return verify, result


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
    manifest = _private_json(path, "run manifest")
    require(manifest.get("manifest_version") == RUN_MANIFEST_VERSION,
            "Unsupported run manifest version.")
    status = manifest.get("status")
    require(status in {"verified", "passed"},
            "Only a verified run can be finalized.")
    verify, result = _validate_run_evidence(path.parent, manifest)
    fixture = manifest["fixture"]
    receipt = _private_json(cleanup_path, "cleanup receipt")
    require(cleanup_path.parent == path.parent
            and receipt.get("run_id") == fixture["run_id"]
            and receipt.get("schema") == fixture["schema"]
            and receipt.get("schema_absent") is True
            and receipt.get("fixture_files_absent") is True,
            "Cleanup receipt does not belong to this run.")
    compatibility_path = path.with_name("run.json")
    require(compatibility_path.is_file(), "The compatibility run.json is missing.")
    if status == "passed":
        # Recover a crash/failure after manifest.json committed but before the
        # compatibility run.json write. A fully completed second finalize is
        # rejected, while this specific partial state is repaired without UI.
        compatibility = _private_json(compatibility_path, "compatibility run.json")
        require(compatibility.get("status") == "verified"
                and compatibility.get("run_id") == manifest.get("run_id"),
                "Finalization already completed or compatibility evidence is mismatched.")
        write_manifest(compatibility_path, manifest)
        return manifest
    manifest["status"] = "passed"
    manifest.setdefault("evidence", {})["cleanup"] = cleanup_path.relative_to(path.parent).as_posix()
    write_manifest(path, manifest)
    if compatibility_path.is_file():
        write_manifest(compatibility_path, manifest)
    return manifest
