"""Isolated private Activity gate with independent HTTP, DB and cleanup outcomes."""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).with_name("mobile_message_fixture.py")
sys.path.insert(0, str(FIXTURE.parent))
from local_network import PLATFORMS, NetworkError, matching_network
from mobile_message_fixture import FixtureError, check_cleanup, local_database, write_private_json
from probe_message_api import await_fixture


class ProbeFailure(FixtureError):
    """Safe failure code for result summaries."""


class HttpFailure(ProbeFailure):
    def __init__(self, status):
        super().__init__("unexpected_http_status")
        self.status = status


class InvalidResponseBody(ProbeFailure):
    def __init__(self, status):
        super().__init__("invalid_http_json_body")
        self.status = status


def require(condition, code):
    if not condition:
        raise ProbeFailure(code)


def read_activity_state(dsn, schema, *, title=None, activity_id=None):
    import psycopg
    from psycopg import sql

    require(isinstance(schema, str) and re.fullmatch(r"test_mobile_[0-9a-f]{12}", schema), "invalid_schema")
    require((title is None) != (activity_id is None), "one_lookup_key_required")
    predicate, value = ("title", title) if title is not None else ("tennis_activity_id", activity_id)
    with psycopg.connect(dsn, connect_timeout=5, options="-c statement_timeout=5000") as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        rows = connection.execute(sql.SQL(
            "SELECT tennis_activity_id, owner_user_id, activity_type, default_visibility, title, deleted_at "
            "FROM {}.tennis_activities WHERE {}=%s"
        ).format(sql.Identifier(schema), sql.Identifier(predicate)), (value,)).fetchall()
        videos = connection.execute(sql.SQL(
            "SELECT count(*) FROM {}.videos WHERE tennis_activity_id = ANY(%s)"
        ).format(sql.Identifier(schema)), ([row[0] for row in rows],)).fetchone()[0]
    return rows, videos


def request(port, method, path, expected, *, payload=None, token=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        connection.request(method, path, json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        if response.status != expected:
            raise HttpFailure(response.status)
        body = response.read(65536)
        try:
            return json.loads(body) if body else None
        except json.JSONDecodeError:
            raise InvalidResponseBody(response.status) from None
    finally:
        connection.close()


def write_once(report, name, persist, port, method, path, expected, **kwargs):
    # Intent survives process death. A partial run cannot leave a success receipt.
    record = {"http_result": "response_unknown", "attempts": 1, "replayed": False}
    report[name] = record
    persist()
    try:
        result = request(port, method, path, expected, **kwargs)
    except HttpFailure as error:
        record.update(http_result="confirmed_failure", status=error.status)
        raise
    except InvalidResponseBody as error:
        record.update(http_result="confirmed_success" if error.status == expected else "confirmed_failure",
                      status=error.status, response_body="invalid_json")
        raise
    except (OSError, http.client.HTTPException, KeyboardInterrupt, SystemExit) as error:
        record.update(status="response_unknown", reason=type(error).__name__)
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            report["interrupted"] = True
        return None
    else:
        record.update(http_result="confirmed_success", status=expected)
        return result
    finally:
        persist()


def verify_state(dsn, fixture, title, activity_id, deleted, report):
    # The run title lookup includes deleted rows and detects duplicate IDs too.
    rows, videos = read_activity_state(dsn, fixture["schema"], title=title)
    require(len(rows) == 1, "activity_count_mismatch")
    row = rows[0]
    require(len(row) == 6 and row[0] and (activity_id is None or row[0] == activity_id)
            and row[1] == fixture["accounts"]["A"]["user_id"]
            and list(row[2:5]) == ["casual_hit", "private", title], "identity_or_permission_mismatch")
    require(bool(row[5]) == deleted and videos == 0, "activity_state_mismatch")
    receipt = {"run_id": fixture["run_id"], "schema": fixture["schema"], "title": title,
               "activity_id": row[0], "owner_user_id": row[1], "activity_type": row[2],
               "default_visibility": row[3], "deleted_at": row[5], "video_count": videos,
               "status": "activity_soft_deleted" if deleted else "activity_exists_private"}
    report["business"]["receipts"].append(receipt)
    report["business"]["status"] = receipt["status"]
    return row[0]


def verify_fixture_state(dsn, database, fixture, title, expected_status):
    """Read-only verifier for UI-owned writes; never infers HTTP success."""
    require(expected_status in {"activity_exists_private", "activity_soft_deleted"}, "invalid_expected_status")
    require(fixture.get("database") == database, "fixture_database_mismatch")
    run_id = fixture.get("run_id")
    require(re.fullmatch(r"[0-9a-f]{12}", str(run_id)) and fixture.get("schema") == f"test_mobile_{run_id}",
            "fixture_identity_mismatch")
    require(title == f"AutoTest private practice {run_id}", "title_run_identity_mismatch")
    rows, videos = read_activity_state(dsn, fixture["schema"], title=title)
    require(len(rows) == 1, "activity_count_mismatch")
    row = rows[0]
    require(len(row) == 6 and row[0] and row[1] == fixture["accounts"]["A"]["user_id"] and row[2] == "casual_hit"
            and row[3] == "private" and row[4] == title, "identity_or_permission_mismatch")
    deleted = bool(row[5])
    require(videos == 0 and deleted == (expected_status == "activity_soft_deleted"), "activity_state_mismatch")
    receipt = {"run_id": run_id, "schema": fixture["schema"], "title": title, "activity_id": row[0],
               "owner_user_id": row[1], "status": expected_status, "video_count": videos,
               "database_read_only": True}
    if deleted:
        receipt.update(count=len(rows), deleted_at=str(row[5]))
    return receipt


def _verify_private_practice(activity, summary, receipt):
    require(isinstance(activity, dict) and isinstance(summary, dict)
            and activity.get("tennis_activity_id") == receipt["activity_id"]
            and activity.get("owner_user_id") == receipt["owner_user_id"]
            and activity.get("title") == receipt["title"]
            and activity.get("activity_type") == "casual_hit"
            and activity.get("default_visibility") == "private"
            and type(summary.get("video_count")) is int and summary["video_count"] == 0
            and summary.get("analysis_status") == "none", "identity_or_permission_mismatch")


def _verify_owner_detail(detail, receipt):
    require(isinstance(detail, dict) and isinstance(detail.get("permissions"), dict)
            and detail["permissions"].get("can_manage") is True
            and detail.get("videos") == [], "identity_or_permission_mismatch")
    _verify_private_practice(detail.get("activity"), detail.get("summary"), receipt)


def verify_profile_activity(port, token, receipt):
    """Compare two authenticated GETs to the read-only verifier's UI receipt."""
    require(isinstance(token, str) and token.strip(), "owner_token_missing")
    require(isinstance(receipt, dict) and receipt.get("database_read_only") is True,
            "activity_verifier_receipt_required")
    run_id = receipt.get("run_id")
    activity_id = receipt.get("activity_id")
    owner = receipt.get("owner_user_id")
    status = receipt.get("status")
    require(isinstance(run_id, str) and re.fullmatch(r"[0-9a-f]{12}", run_id)
            and receipt.get("schema") == f"test_mobile_{run_id}"
            and receipt.get("title") == f"AutoTest private practice {run_id}"
            and isinstance(activity_id, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", activity_id)
            and isinstance(owner, str) and owner.strip()
            and type(receipt.get("video_count")) is int and receipt["video_count"] == 0
            and status in ("activity_exists_private", "activity_soft_deleted"), "invalid_activity_receipt")

    deleted = status == "activity_soft_deleted"
    detail_status = 404 if deleted else 200
    detail = request(port, "GET", f"/api/v1/tennis-activities/{activity_id}", detail_status, token=token)
    if deleted:
        require(isinstance(detail, dict) and isinstance(detail.get("detail"), dict)
                and detail["detail"].get("code") == "TENNIS_ACTIVITY_NOT_FOUND", "unexpected_activity_404")
    else:
        _verify_owner_detail(detail, receipt)

    profile = request(port, "GET", "/api/v1/me/profile-content", 200, token=token)
    training = profile.get("training") if isinstance(profile, dict) else None
    require(isinstance(training, list), "invalid_profile_training")
    matches = []
    for row in training:
        require(isinstance(row, dict) and isinstance(row.get("tennis_activity_id"), str)
                and row["tennis_activity_id"].strip() and "title" in row
                and (row["title"] is None or isinstance(row["title"], str)), "invalid_profile_training")
        # Count either key so a duplicate title or a renamed ID cannot look absent.
        if row["tennis_activity_id"] == activity_id or row["title"] == receipt["title"]:
            matches.append(row)
    require(len(matches) == (0 if deleted else 1), "profile_training_count_mismatch")
    if not deleted:
        _verify_private_practice(matches[0], matches[0], receipt)
    return {"run_id": run_id, "schema": receipt["schema"], "title": receipt["title"], "activity_id": activity_id,
            "owner_user_id": owner, "status": status, "detail_status": detail_status, "profile_status": 200,
            "training_matches": len(matches), "detail_error_code": detail["detail"]["code"] if deleted else None}


def exercise(port, dsn, fixture, report, persist):
    run_id = fixture["run_id"]
    require(re.fullmatch(r"[0-9a-f]{12}", run_id) and fixture["schema"] == f"test_mobile_{run_id}",
            "fixture_identity_mismatch")
    tokens = {}
    for role in ("A", "B"):
        account = fixture["accounts"][role]
        login = request(port, "POST", "/api/v1/auth/phone-login", 200,
                        payload={"phone": account["phone"], "code": fixture["code"]})
        require(login.get("user", {}).get("user_id") == account["user_id"], "login_identity_mismatch")
        tokens[role] = login["access_token"]
    require(fixture["accounts"]["A"]["user_id"] != fixture["accounts"]["B"]["user_id"], "account_roles_overlap")
    title = f"AutoTest private practice {run_id}"
    created = write_once(report, "create", persist, port, "POST", "/api/v1/tennis-activities", 201,
                         token=tokens["A"], payload={"title": title, "activity_type": "casual_hit",
                         "default_visibility": "private", "note": f"run_id={run_id}"})
    activity_id = created.get("tennis_activity_id") if isinstance(created, dict) else None
    if report["create"]["http_result"] == "confirmed_success":
        require(activity_id, "create_response_identity_missing")
    activity_id = verify_state(dsn, fixture, title, activity_id, False, report)
    report["create"]["activity_id"] = activity_id
    if report["create"]["http_result"] == "response_unknown":
        report["recovered_or_state_confirmed"] = True
        return

    endpoint = f"/api/v1/tennis-activities/{activity_id}"
    detail = request(port, "GET", endpoint, 200, token=tokens["A"])
    _verify_owner_detail(detail, report["business"]["receipts"][-1])
    report["owner_read"] = {"status": 200, "can_manage": True, "videos": 0}
    denied = request(port, "GET", endpoint, 404, token=tokens["B"])
    require(isinstance(denied, dict) and isinstance(denied.get("detail"), dict)
            and denied["detail"].get("code") == "TENNIS_ACTIVITY_NOT_FOUND"
            and title not in json.dumps(denied)
            and fixture["accounts"]["A"]["user_id"] not in json.dumps(denied), "identity_or_permission_mismatch")
    report["cross_account_read"] = {"status": 404, "code": "TENNIS_ACTIVITY_NOT_FOUND", "private_data_absent": True}
    again = request(port, "GET", endpoint, 200, token=tokens["A"])
    require(again.get("activity", {}).get("tennis_activity_id") == activity_id, "identity_or_permission_mismatch")
    deleted = write_once(report, "delete", persist, port, "DELETE", endpoint, 200, token=tokens["A"])
    if report["delete"]["http_result"] == "confirmed_success":
        require(isinstance(deleted, dict) and deleted.get("success") is True
                and deleted.get("tennis_activity_id") == activity_id and deleted.get("deleted_at"), "delete_response_mismatch")
    verify_state(dsn, fixture, title, activity_id, True, report)
    if report["delete"]["http_result"] == "response_unknown":
        report["recovered_or_state_confirmed"] = True
        return
    request(port, "GET", endpoint, 404, token=tokens["A"])
    report["owner_read_after_delete"] = {"status": 404}


def summarize(report):
    receipts = report["business"]["receipts"]
    valid = len(receipts) == 2 and [r.get("status") for r in receipts] == ["activity_exists_private", "activity_soft_deleted"]
    valid = valid and all(r.get("run_id") == report.get("run_id") and r.get("schema") == report.get("schema")
                          and r.get("title") == f"AutoTest private practice {report.get('run_id')}"
                          and r.get("activity_id") == report.get("create", {}).get("activity_id")
                          and r.get("owner_user_id") == receipts[0].get("owner_user_id") for r in receipts)
    report["business_verify"] = bool(valid)
    report["api_passed"] = (all(report.get(name, {}).get("http_result") == "confirmed_success" for name in ("create", "delete"))
                            and all(name in report for name in ("owner_read", "cross_account_read", "owner_read_after_delete"))
                            and not report.get("failure") and not report.get("interrupted"))
    report["cleanup_passed"] = report["cleanup"]["status"] == "cleaned"
    report["overall"] = "passed" if report["api_passed"] and valid and report["cleanup_passed"] else "failed"
    return 0 if report["overall"] == "passed" else 1


def run(app_repo: Path, platform: str):
    require(os.environ.get("TENNIS_API_ENV") == "development", "development_environment_required")
    dsn, database = local_database()
    port, origin = matching_network(app_repo, os.environ.get("TENNIS_APP_NETWORK_CONFIG", ""), platform)
    parent = ROOT / "artifacts/backend"
    parent.mkdir(parents=True, exist_ok=True)
    artifacts = Path(tempfile.mkdtemp(prefix="activity-probe-", dir=parent))
    log = artifacts / "fixture.log"
    report = {"kind": "activity_api", "platform": platform, "api_origin": origin,
              "business": {"status": "unknown", "receipts": []}, "cleanup": {"status": "cleanup_unknown"},
              "overall": "running", "api_passed": False, "business_verify": False, "cleanup_passed": False}
    def persist():
        write_private_json(artifacts / "result.json", report)
    process = None
    persist()
    try:
        report["commits"] = {label: subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True, timeout=5).strip()
                             for label, repo in (("autotest_head", ROOT), ("product_head", app_repo))}
        with log.open("wb") as output:
            process = subprocess.Popen([sys.executable, str(FIXTURE), "--app-repo", str(app_repo), "serve", "--platform", platform],
                                       env=dict(os.environ, TMPDIR=str(artifacts)), stdout=output, stderr=subprocess.STDOUT)
            fixture_file, run_id = await_fixture(process, log, artifacts, port)
            fixture = json.loads(fixture_file.read_text())
            report.update(run_id=run_id, schema=f"test_mobile_{run_id}")
            require(fixture.get("run_id") == run_id and fixture.get("schema") == report["schema"], "fixture_identity_mismatch")
            require(fixture.get("database") == database, "fixture_database_mismatch")
            exercise(port, dsn, fixture, report, persist)
    except (Exception, KeyboardInterrupt, SystemExit) as error:
        code = str(error) if isinstance(error, ProbeFailure) else type(error).__name__
        report["failure"] = {"type": type(error).__name__, "code": code}
        if code in {"identity_or_permission_mismatch", "fixture_database_mismatch", "login_identity_mismatch"}:
            report["business"]["status"] = code
    finally:
        if process is not None:
            if process.poll() is None:
                process.terminate()
                report["stop_signal"] = "SIGTERM"
            try:
                report["fixture_exit"] = process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                report["cleanup"]["reason"] = "fixture_timeout"
        prepared = re.search(r"^Preparing run_id=([0-9a-f]{12}) schema=(test_mobile_[0-9a-f]{12})$",
                             log.read_text() if log.exists() else "", re.MULTILINE)
        if prepared and prepared[2] == f"test_mobile_{prepared[1]}" and report.get("run_id", prepared[1]) == prepared[1]:
            report.update(run_id=prepared[1], schema=prepared[2])
            try:
                receipt = check_cleanup(dsn, database, prepared[1], artifacts)
                cleaned = (receipt.get("run_id") == prepared[1] and receipt.get("schema") == prepared[2]
                           and receipt.get("schema_absent") is True and receipt.get("fixture_files_absent") is True
                           and report.get("stop_signal") == "SIGTERM" and report.get("fixture_exit") in (0, 130)
                           and not report["cleanup"].get("reason"))
                report["cleanup"].update(status="cleaned" if cleaned else "cleanup_failed", receipt=receipt)
            except Exception as error:
                report["cleanup"].update(status="cleanup_failed", reason=type(error).__name__)
        report["fixture_log"] = str(log)
        code = summarize(report)
        persist()
        print(json.dumps({"artifacts": str(artifacts), "overall": report["overall"],
                          "api_passed": report["api_passed"], "business_verify": report["business_verify"],
                          "cleanup_passed": report["cleanup_passed"]}, ensure_ascii=False))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-repo", required=True, type=Path)
    parser.add_argument("--platform", choices=PLATFORMS, default="ios")
    args = parser.parse_args()
    os.umask(0o077)
    def interrupt(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    try:
        return run(args.app_repo.expanduser().resolve(), args.platform)
    except (FixtureError, NetworkError) as error:
        print(f"Activity probe: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
