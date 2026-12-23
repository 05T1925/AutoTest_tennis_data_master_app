"""Run an isolated, no-video private Activity API gate and verify cleanup."""
from __future__ import annotations
import argparse, http.client, json, os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
FIXTURE=Path(__file__).with_name("mobile_message_fixture.py")
sys.path.insert(0,str(Path(__file__).parent))
from local_network import PLATFORMS, matching_network, NetworkError
from mobile_message_fixture import FixtureError, check_cleanup, local_database
from probe_message_api import await_fixture


def read_activity_state(dsn, schema, *, title=None, activity_id=None):
    import psycopg
    from psycopg import sql
    assert re.fullmatch(r"test_mobile_[0-9a-f]{12}", schema)
    predicate = "title" if title is not None else "tennis_activity_id"
    value = title if title is not None else activity_id
    with psycopg.connect(dsn) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        rows = connection.execute(sql.SQL(
            "SELECT tennis_activity_id, owner_user_id, activity_type, default_visibility, title, deleted_at "
            "FROM {}.tennis_activities WHERE {}=%s"
        ).format(sql.Identifier(schema), sql.Identifier(predicate)), (value,)).fetchall()
        active_videos = connection.execute(sql.SQL(
            "SELECT count(*) FROM {}.videos WHERE tennis_activity_id=%s AND deleted_at IS NULL"
        ).format(sql.Identifier(schema)), (activity_id or (rows[0][0] if len(rows)==1 else ""),)).fetchone()[0]
    return rows, active_videos

def request(port,method,path,expected,*,payload=None,token=None):
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
    headers={"Content-Type":"application/json"} if payload is not None else {}
    if token: headers["Authorization"]=f"Bearer {token}"
    try:
        conn.request(method,path,json.dumps(payload) if payload is not None else None,headers)
        response=conn.getresponse(); body=response.read(65536)
        try: data=json.loads(body) if body else None
        except json.JSONDecodeError: data=None
        if response.status!=expected:
            error=data.get("detail",data.get("error",{})) if isinstance(data,dict) else {}
            code=error.get("code") if isinstance(error,dict) else None
            raise FixtureError(f"{method} expected HTTP {expected}; received {response.status}; code={code or 'unknown'}.")
        return data
    finally: conn.close()

def run(app_repo:Path, platform:str):
    if os.environ.get("TENNIS_API_ENV")!="development": raise FixtureError("Set TENNIS_API_ENV=development explicitly.")
    dsn,database=local_database(); port,origin=matching_network(app_repo,os.environ.get("TENNIS_APP_NETWORK_CONFIG",""),platform)
    parent=ROOT/"artifacts/backend"; parent.mkdir(parents=True,exist_ok=True); artifacts=Path(tempfile.mkdtemp(prefix="activity-probe-",dir=parent)); log=artifacts/"fixture.log"
    env=dict(os.environ,TMPDIR=str(artifacts)); command=[sys.executable,str(FIXTURE),"--app-repo",str(app_repo)]
    report={"kind":"activity_api","platform":platform,"api_origin":origin,"api_passed":False,"business_verify":False,"cleanup_passed":False}
    process=None; fixture_file=None; run_id=None; activity_id=None; owner_token=None
    try:
        report["commits"]={label:subprocess.check_output(["git","rev-parse","HEAD"],cwd=repo,text=True,timeout=5).strip() for label,repo in (("autotest_head",ROOT),("product_head",app_repo))}
        with log.open("wb") as output:
            process=subprocess.Popen([*command,"serve","--platform",platform],env=env,stdout=output,stderr=subprocess.STDOUT)
            fixture_file,run_id=await_fixture(process,log,artifacts,port); fixture=json.loads(fixture_file.read_text()); report["run_id"]=run_id; report["health"]={"status":"ok","environment":"development","database":"ok"}
            account_a,account_b=fixture["accounts"]["A"],fixture["accounts"]["B"]
            login_a=request(port,"POST","/api/v1/auth/phone-login",200,payload={"phone":account_a["phone"],"code":fixture["code"]}); owner_token=login_a["access_token"]
            login_b=request(port,"POST","/api/v1/auth/phone-login",200,payload={"phone":account_b["phone"],"code":fixture["code"]}); stranger_token=login_b["access_token"]
            title=f"AutoTest private practice {run_id}"
            try:
                created=request(port,"POST","/api/v1/tennis-activities",201,token=owner_token,payload={"title":title,"activity_type":"casual_hit","default_visibility":"private","note":f"run_id={run_id}"})
            except (OSError, http.client.HTTPException, TimeoutError):
                rows, _ = read_activity_state(dsn,fixture["schema"],title=title)
                report["create"]={"status":"response_unknown","state_query_count":len(rows),"replayed":False}
                if len(rows)!=1: raise FixtureError("Activity create result is unknown; read-only lookup did not find exactly one run record.") from None
                activity_id=rows[0][0]
            else:
                activity_id=created["tennis_activity_id"]; report["create"]={"status":201,"activity_id":activity_id}
            report["create"].setdefault("activity_id",activity_id)
            detail=request(port,"GET",f"/api/v1/tennis-activities/{activity_id}",200,token=owner_token)
            summary=detail["summary"]; permissions=detail["permissions"]
            assert detail["activity"]["owner_user_id"]==account_a["user_id"] and detail["activity"]["title"]==title and permissions["can_manage"] is True and detail["videos"]==[] and summary["video_count"]==0 and summary["analysis_status"]=="none"
            report["owner_read"]={"status":200,"videos":0,"can_manage":True}
            denied=request(port,"GET",f"/api/v1/tennis-activities/{activity_id}",404,token=stranger_token)
            error=denied.get("detail",{}) if isinstance(denied,dict) else {}
            if not isinstance(error,dict) or error.get("code")!="TENNIS_ACTIVITY_NOT_FOUND" or title in json.dumps(denied) or account_a["user_id"] in json.dumps(denied):
                raise FixtureError("B's denial code or private-data redaction differs.")
            report["cross_account_read"]={"status":404,"code":"TENNIS_ACTIVITY_NOT_FOUND","private_data_absent":True}
            again=request(port,"GET",f"/api/v1/tennis-activities/{activity_id}",200,token=owner_token); assert again["activity"]["tennis_activity_id"]==activity_id
            before_rows,before_videos=read_activity_state(dsn,fixture["schema"],activity_id=activity_id)
            if len(before_rows)!=1 or before_rows[0][0]!=activity_id or before_rows[0][1]!=account_a["user_id"] or before_rows[0][2]!="casual_hit" or before_rows[0][3]!="private" or before_rows[0][4]!=title or before_rows[0][5] is not None or before_videos!=0:
                raise FixtureError("Read-only pre-delete Activity state differs from the unique private practice.")
            report["db_before_delete"]={"count":1,"activity_id":activity_id,"active_video_count":before_videos,"deleted_at":None}
            try:
                deleted=request(port,"DELETE",f"/api/v1/tennis-activities/{activity_id}",200,token=owner_token)
                assert deleted["success"] and deleted["tennis_activity_id"]==activity_id and deleted["deleted_at"]
                deleted_at=deleted["deleted_at"]
                report["delete"]={"status":200,"deleted_at":deleted_at}
            except (OSError, http.client.HTTPException, TimeoutError):
                rows, _ = read_activity_state(dsn,fixture["schema"],activity_id=activity_id)
                if len(rows)!=1 or not rows[0][5]: raise FixtureError("Activity delete result is unknown; read-only lookup could not confirm soft deletion.") from None
                deleted_at=rows[0][5]
                report["delete"]={"status":"response_unknown","state":"soft_deleted","deleted_at":deleted_at,"replayed":False}
            request(port,"GET",f"/api/v1/tennis-activities/{activity_id}",404,token=owner_token); report["owner_read_after_delete"]={"status":404}
            rows, video_count = read_activity_state(dsn,fixture["schema"],activity_id=activity_id)
            assert len(rows)==1
            activity=rows[0]
            assert activity[0] == activity_id and activity[1] == account_a["user_id"] and activity[2] == "casual_hit" and activity[3] == "private" and activity[4] == title and activity[5] and video_count == 0
            report["business_verify"] = True
            report["business_verify_receipt"] = {"activity_id":activity_id,"owner_user_id":activity[1],"activity_type":activity[2],"default_visibility":activity[3],"deleted_at":activity[5],"active_video_count":video_count}
            report["api_passed"]=True
    except Exception as error:
        report["failure"]={"type":type(error).__name__}
    finally:
        if process is not None:
            if process.poll() is None: process.terminate(); report["stop_signal"]="SIGTERM"
            try: report["fixture_exit"]=process.wait(timeout=20)
            except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5); report["cleanup_error"]="fixture_timeout"
        stages=log.read_text() if log.exists() else ""
        import re
        prepared=re.search(r"^Preparing run_id=([0-9a-f]{12}) schema=(test_mobile_[0-9a-f]{12})$",stages,re.MULTILINE)
        if prepared and prepared.group(2) == f"test_mobile_{prepared.group(1)}":
            report["run_id"],report["schema"]=prepared.groups()
            try:
                receipt=check_cleanup(dsn,database,report["run_id"],artifacts); report["cleanup"]=receipt; report["cleanup_passed"]=report.get("stop_signal")=="SIGTERM" and report.get("fixture_exit") in (0,130) and receipt["schema_absent"] and receipt["fixture_files_absent"]
            except Exception as error: report["cleanup_error"]={"type":type(error).__name__}
        report["fixture_log"]=str(ROOT/"artifacts/backend/fixture-lifecycle"/str(report.get("run_id",run_id))/"fixture.log") if (run_id or report.get("run_id")) else None
        (artifacts/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n"); print(json.dumps({"artifacts":str(artifacts),"api_passed":report["api_passed"],"business_verify":report["business_verify"],"cleanup_passed":report["cleanup_passed"]},ensure_ascii=False))
    if not (report["api_passed"] and report["business_verify"] and report["cleanup_passed"]): return 1
    return 0

def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument("--app-repo",required=True,type=Path); parser.add_argument("--platform",choices=PLATFORMS,default="ios"); args=parser.parse_args(); os.umask(0o077)
    try: return run(args.app_repo.expanduser().resolve(),args.platform)
    except (FixtureError,NetworkError) as error: print(f"Activity probe: {error}",file=sys.stderr); return 1
if __name__=="__main__": raise SystemExit(main())
