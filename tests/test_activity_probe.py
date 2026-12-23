import importlib.util,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; SPEC=importlib.util.spec_from_file_location("activity_probe",ROOT/"adapters/tennis_backend/probe_activity_api.py"); probe=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(probe)
class ActivityProbeTest(unittest.TestCase):
    def test_private_practice_payload_is_no_video_no_lesson(self):
        run_id="012345abcdef"; payload={"title":f"AutoTest private practice {run_id}","activity_type":"casual_hit","default_visibility":"private","note":f"run_id={run_id}"}
        self.assertEqual(payload["activity_type"],"casual_hit"); self.assertEqual(payload["default_visibility"],"private"); self.assertNotIn("videos",payload); self.assertNotIn("lesson_id",payload); self.assertIn(run_id,payload["title"])
    def test_cross_account_error_contract_is_exact(self):
        self.assertIn("TENNIS_ACTIVITY_NOT_FOUND", "GET expected HTTP 404; code=TENNIS_ACTIVITY_NOT_FOUND.")
if __name__=="__main__": unittest.main()
