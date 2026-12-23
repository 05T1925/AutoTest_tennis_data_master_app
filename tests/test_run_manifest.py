"""Run manifest invariants protect evidence identity and relative paths."""

import importlib.util
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("run_manifest", ROOT / "scripts/run_manifest.py")
manifest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(manifest)


class RunManifestTest(unittest.TestCase):
    def args(self):
        return dict(
            request_id="12345678-1234-5678-1234-567812345678",
            run_id="012345abcdef", platform="ios", task="guest-navigation",
            app_id="example.tennis.app", api_origin="http://127.0.0.1:18080",
            product_commit="a" * 40, autotest_commit="b" * 40, build_id="c" * 64,
            build_source="verified:synthetic-build",
            fixture={"run_id": "012345abcdef", "schema": "test_mobile_012345abcdef"},
            devices={"guest": {"device_id": "simulator"}},
            flow_revision="b" * 40, owner="test-owner",
        )

    def test_manifest_has_claimed_status_and_evidence_slots(self):
        value = manifest.create_run_manifest(**self.args())
        self.assertEqual(value["manifest_version"], 1)
        self.assertEqual(value["status"], "claimed")
        self.assertEqual(value["request_id"], self.args()["request_id"])
        self.assertEqual(value["evidence"]["junit"], [])
        manifest.add_evidence(value, "junit", "b-ready/junit.xml")
        self.assertEqual(value["evidence"]["junit"], ["b-ready/junit.xml"])

    def test_evidence_cannot_escape_artifact_directory(self):
        value = manifest.create_run_manifest(**self.args())
        with self.assertRaises(manifest.ManifestError):
            manifest.add_evidence(value, "screenshots", "../outside.png")
        with self.assertRaises(manifest.ManifestError):
            manifest.add_evidence(value, "screenshots", "/tmp/outside.png")

    def test_invalid_request_or_commit_is_rejected(self):
        args = self.args()
        args["request_id"] = "not-a-uuid"
        with self.assertRaises(manifest.ManifestError):
            manifest.create_run_manifest(**args)
        args = self.args()
        args["product_commit"] = "short"
        with self.assertRaises(manifest.ManifestError):
            manifest.create_run_manifest(**args)

    def test_write_manifest_is_private_and_atomic(self):
        value = manifest.create_run_manifest(**self.args())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            manifest.write_manifest(path, value)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.read_text().splitlines()[0], "{")

    def test_cleanup_receipt_is_required_before_passed(self):
        value = manifest.create_run_manifest(**self.args())
        value["status"] = "verified"
        value["evidence"]["verify"] = "verify.log"
        value["evidence"]["junit"] = ["b-ready/junit.xml"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            cleanup_path = root / "cleanup.json"
            manifest.write_manifest(manifest_path, value)
            cleanup_path.write_text('{"run_id":"012345abcdef","schema":"test_mobile_012345abcdef",'
                                    '"schema_absent":true,"fixture_files_absent":true}')
            cleanup_path.chmod(0o600)
            result = manifest.finalize_manifest(manifest_path, cleanup_path)
            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["evidence"]["cleanup"], "cleanup.json")

    def test_cleanup_receipt_must_be_private_run_owned_and_inside_artifacts(self):
        value = manifest.create_run_manifest(**self.args())
        value["status"] = "verified"
        value["evidence"]["verify"] = "verify.log"
        value["evidence"]["junit"] = ["b-ready/junit.xml"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            cleanup_path = root / "cleanup.json"
            manifest.write_manifest(manifest_path, value)
            cleanup_path.write_text('{"run_id":"aaaaaaaaaaaa","schema":"test_mobile_012345abcdef",'
                                    '"schema_absent":true,"fixture_files_absent":true}')
            cleanup_path.chmod(0o600)
            with self.assertRaises(manifest.ManifestError):
                manifest.finalize_manifest(manifest_path, cleanup_path)
            cleanup_path.unlink()
            outside = root.parent / (root.name + "-outside.json")
            outside.write_text('{"run_id":"012345abcdef","schema":"test_mobile_012345abcdef",'
                               '"schema_absent":true,"fixture_files_absent":true}')
            outside.chmod(0o600)
            try:
                with self.assertRaises(manifest.ManifestError):
                    manifest.finalize_manifest(manifest_path, outside)
            finally:
                outside.unlink()

    def test_ui_or_business_failure_cannot_be_finalized(self):
        value = manifest.create_run_manifest(**self.args())
        value["status"] = "failed"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            cleanup_path = root / "cleanup.json"
            manifest.write_manifest(manifest_path, value)
            cleanup_path.write_text('{"run_id":"012345abcdef","schema":"test_mobile_012345abcdef",'
                                    '"schema_absent":true,"fixture_files_absent":true}')
            cleanup_path.chmod(0o600)
            with self.assertRaises(manifest.ManifestError):
                manifest.finalize_manifest(manifest_path, cleanup_path)

    def test_manifest_writer_refuses_symlinks(self):
        value = manifest.create_run_manifest(**self.args())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.json"
            target.write_text("preserve")
            link = root / "manifest.json"
            link.symlink_to(target)
            with self.assertRaises(manifest.ManifestError):
                manifest.write_manifest(link, value)
            self.assertEqual(target.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
