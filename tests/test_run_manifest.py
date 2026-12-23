"""Run manifest evidence and finalization invariants."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("run_manifest", ROOT / "scripts/run_manifest.py")
manifest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(manifest)


class RunManifestTest(unittest.TestCase):
    def args(self):
        return dict(request_id="12345678-1234-5678-1234-567812345678", run_id="012345abcdef",
                    platform="ios", task="two-account-message-foreground", app_id="example.tennis.app",
                    api_origin="http://127.0.0.1:18080", product_commit="a" * 40,
                    autotest_commit="b" * 40, build_id="c" * 64, build_source="verified:synthetic-build",
                    fixture={"run_id":"012345abcdef","schema":"test_mobile_012345abcdef","database":"tennis_mobile_e2e_test"},
                    devices={"A":{"device_id":"sim-a"},"B":{"device_id":"sim-b"}},
                    flow_revision="b" * 40, owner="test-owner")

    def test_manifest_has_claimed_status_and_evidence_slots(self):
        value=manifest.create_run_manifest(**self.args())
        self.assertEqual(value["status"],"claimed")
        manifest.add_evidence(value,"junit","b-ready/junit.xml")
        self.assertEqual(value["evidence"]["junit"],["b-ready/junit.xml"])

    def test_evidence_cannot_escape_artifact_directory(self):
        value=manifest.create_run_manifest(**self.args())
        with self.assertRaises(manifest.ManifestError): manifest.add_evidence(value,"screenshots","../outside.png")
        with self.assertRaises(manifest.ManifestError): manifest.add_evidence(value,"screenshots","/tmp/outside.png")

    def test_invalid_request_or_commit_is_rejected(self):
        args=self.args(); args["request_id"]="not-a-uuid"
        with self.assertRaises(manifest.ManifestError): manifest.create_run_manifest(**args)
        args=self.args(); args["product_commit"]="short"
        with self.assertRaises(manifest.ManifestError): manifest.create_run_manifest(**args)

    def test_write_manifest_is_private_and_atomic(self):
        value=manifest.create_run_manifest(**self.args())
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"manifest.json"; manifest.write_manifest(path,value)
            self.assertEqual(path.stat().st_mode & 0o777,0o600)

    def _prepare(self, root: Path):
        value=manifest.create_run_manifest(**self.args()); value["status"]="verified"; value["stage_results"]=[]
        value["evidence"]["verify"]="verify.log"
        stages=[("b-ready","B"),("a-send","A"),("b-receive","B")]
        junit=[]
        for stage,role in stages:
            directory=root/stage; directory.mkdir(parents=True)
            report=directory/"junit.xml"; report.write_text(
                f'<testsuites tests="1" failures="0" errors="0" skipped="0"><testsuite tests="1" failures="0" errors="0" skipped="0"><testcase file="maestro/message/{stage}.yaml" status="SUCCESS"/></testsuite></testsuites>')
            (directory/"stage-result.json").write_text(json.dumps({"stage":stage,"device_alias":role,"status":"passed","exit_code":0}),encoding="utf-8")
            for path in (report,directory/"stage-result.json"): path.chmod(0o600)
            value["stage_results"].append({"stage":stage,"device_alias":role,"status":"passed","exit_code":0,"junit":f"{stage}/junit.xml"})
            junit.append(f"{stage}/junit.xml")
        value["evidence"]["junit"]=junit
        manifest.write_manifest(root/"manifest.json",value)
        manifest.write_manifest(root/"run.json",value)
        verify={"run_id":"012345abcdef","schema":"test_mobile_012345abcdef","count":1,"message_id":"message-1","client_message_id":"client-1"}
        for name,data in (("verify.log",verify),("result.json",{"run_id":"012345abcdef","gate":"foreground","verified":True,"message_id":"message-1","client_message_id":"client-1","schema":"test_mobile_012345abcdef","platform":"ios","app_id":"example.tennis.app","build_id":"c"*64,"database":"tennis_mobile_e2e_test"}),("cleanup.json",{"run_id":"012345abcdef","schema":"test_mobile_012345abcdef","schema_absent":True,"fixture_files_absent":True})):
            path=root/name; path.write_text(json.dumps(data)); path.chmod(0o600)
        return root/"manifest.json", root/"cleanup.json"

    def test_missing_reports_and_verify_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); value=manifest.create_run_manifest(**self.args()); value["status"]="verified"; value["evidence"]["verify"]="verify.log"; value["evidence"]["junit"]=["b-ready/junit.xml"]; manifest.write_manifest(root/"manifest.json",value)
            cleanup=root/"cleanup.json"; cleanup.write_text(json.dumps({"run_id":"012345abcdef","schema":"test_mobile_012345abcdef","schema_absent":True,"fixture_files_absent":True})); cleanup.chmod(0o600)
            with self.assertRaises(manifest.ManifestError): manifest.finalize_manifest(root/"manifest.json",cleanup)

    def test_complete_evidence_can_finalize_and_repeat_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path,cleanup=self._prepare(Path(directory)); result=manifest.finalize_manifest(path,cleanup)
            self.assertEqual(result["status"],"passed"); self.assertEqual(result["evidence"]["cleanup"],"cleanup.json")
            with self.assertRaises(manifest.ManifestError): manifest.finalize_manifest(path,cleanup)

    def test_manifest_commit_with_compatibility_write_failure_is_recoverable(self):
        with tempfile.TemporaryDirectory() as directory:
            path,cleanup=self._prepare(Path(directory)); original=manifest.write_manifest; state={"failed":False}
            def fail_compat_once(target,value):
                if Path(target).name=="run.json" and value.get("status")=="passed" and not state["failed"]:
                    state["failed"]=True; raise OSError("synthetic interruption")
                return original(target,value)
            manifest.write_manifest=fail_compat_once
            try:
                with self.assertRaises(OSError): manifest.finalize_manifest(path,cleanup)
            finally: manifest.write_manifest=original
            self.assertEqual(json.loads(path.read_text())["status"],"passed")
            self.assertEqual(json.loads((path.parent/"run.json").read_text())["status"],"verified")
            recovered=manifest.finalize_manifest(path,cleanup)
            self.assertEqual(recovered["status"],"passed")
            self.assertEqual(json.loads((path.parent/"run.json").read_text())["status"],"passed")

    def test_wrong_verify_result_cleanup_and_flow_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path,cleanup=self._prepare(Path(directory)); root=path.parent
            verify=json.loads((root/"verify.log").read_text()); verify["message_id"]="other"; (root/"verify.log").write_text(json.dumps(verify)); (root/"verify.log").chmod(0o600)
            with self.assertRaises(manifest.ManifestError): manifest.finalize_manifest(path,cleanup)
            path,cleanup=self._prepare(Path(directory)/"second"); bad=json.loads(cleanup.read_text()); bad["run_id"]="abcdef012345"; cleanup.write_text(json.dumps(bad)); cleanup.chmod(0o600)
            with self.assertRaises(manifest.ManifestError): manifest.finalize_manifest(path,cleanup)

    def test_ui_or_business_failure_cannot_be_finalized(self):
        value=manifest.create_run_manifest(**self.args()); value["status"]="failed"
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); path=root/"manifest.json"; manifest.write_manifest(path,value); cleanup=root/"cleanup.json"; cleanup.write_text("{}"); cleanup.chmod(0o600)
            with self.assertRaises(manifest.ManifestError): manifest.finalize_manifest(path,cleanup)

    def test_manifest_writer_refuses_symlinks(self):
        value=manifest.create_run_manifest(**self.args())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); target=root/"target.json"; target.write_text("preserve"); link=root/"manifest.json"; link.symlink_to(target)
            with self.assertRaises(manifest.ManifestError): manifest.write_manifest(link,value)
            self.assertEqual(target.read_text(),"preserve")

if __name__=="__main__": unittest.main()
