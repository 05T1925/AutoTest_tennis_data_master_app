"""Identity gate tests never invoke a device or invent an application ID."""

import importlib.util
import json
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_manifest", ROOT / "scripts/build_manifest.py")
manifest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(manifest)


class BuildManifestTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.app = self.root / "product"
        (self.app / "app").mkdir(parents=True)
        (self.app / "config").mkdir()
        (self.app / "app/package.json").write_text("{}")
        (self.app / "config/network.json").write_text(json.dumps({
            "backend": {"host": "127.0.0.1", "port": 18080},
            "public": {"apiBaseUrl": "http://127.0.0.1:18080"},
        }))
        self.override = self.root / "network.json"
        self.override.write_text(self.app.joinpath("config/network.json").read_text())

    def test_missing_native_ids_report_product_handoff(self):
        with (
            patch.object(manifest, "expo_config", return_value={"sdkVersion": "54.0.0", "version": "1.0.0"}),
            patch.object(manifest, "product_commit", return_value="a" * 40),
        ):
            result = manifest.handoff_checklist(self.app, "ios", self.override)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("ios.bundleIdentifier", result["missing"])
        self.assertIn("confirmed iOS Simulator .app", result["missing"])

    def test_artifact_inventory_is_platform_specific_and_skips_dependencies(self):
        ios = self.app / "app/build/Tennis.app"
        ios.mkdir(parents=True)
        android = self.app / "app/build/debug.apk"
        android.write_bytes(b"apk")
        ignored = self.app / "app/node_modules/library/sample.apk"
        ignored.parent.mkdir(parents=True)
        ignored.write_bytes(b"not a product build")
        self.assertEqual(manifest.artifact_candidates(self.app, "ios"), [ios.resolve()])
        self.assertEqual(manifest.artifact_candidates(self.app, "android"), [android.resolve()])

    def test_ios_manifest_matches_plist_and_embedded_bundle(self):
        app = self.root / "Tennis.app"
        app.mkdir()
        (app / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "example.tennis.app",
            "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "7",
        }))
        (app / "main.jsbundle").write_bytes(b"bundle")
        config = {"ios": {"bundleIdentifier": "example.tennis.app"},
                  "version": "1.0.0", "extra": {"network": {"public": {"apiBaseUrl": "http://127.0.0.1:18080"}}}}
        with (
            patch.object(manifest, "expo_config", return_value=config),
            patch.object(manifest, "product_commit", return_value="a" * 40),
        ):
            result = manifest.build_manifest(self.app, "ios", self.override, artifact=app,
                                             runtime="iOS 27.0", source="local:product-build@a123456")
        self.assertTrue(result["ready_for_device"])
        self.assertEqual(result["app_id"], "example.tennis.app")
        self.assertEqual(result["version_name"], "1.0.0")
        self.assertEqual(result["build_number"], "7")
        self.assertEqual(len(result["artifact_sha256"]), 64)

    def test_ios_manifest_rejects_non_simulator_or_missing_bundle(self):
        app = self.root / "Tennis.app"
        app.mkdir()
        (app / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "example.tennis.app",
            "CFBundleSupportedPlatforms": ["iPhoneOS"],
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "7",
        }))
        config = {"ios": {"bundleIdentifier": "example.tennis.app"},
                  "version": "1.0.0", "extra": {"network": {"public": {"apiBaseUrl": "http://127.0.0.1:18080"}}}}
        with (
            patch.object(manifest, "expo_config", return_value=config),
            patch.object(manifest, "product_commit", return_value="a" * 40),
            self.assertRaises(manifest.BuildIdentityError),
        ):
            manifest.build_manifest(self.app, "ios", self.override, artifact=app,
                                    runtime="iOS 27.0", source="local:product-build@a123456")

    def test_manifest_without_artifact_is_not_ready_for_device(self):
        config = {"ios": {"bundleIdentifier": "example.tennis.app"},
                  "version": "1.0.0", "extra": {"network": {"public": {"apiBaseUrl": "http://127.0.0.1:18080"}}}}
        with (
            patch.object(manifest, "expo_config", return_value=config),
            patch.object(manifest, "product_commit", return_value="a" * 40),
        ):
            result = manifest.build_manifest(self.app, "ios", self.override)
        self.assertFalse(result["ready_for_device"])
        self.assertIsNone(result["artifact_sha256"])

    def test_artifact_manifest_requires_confirmed_source(self):
        app = self.root / "Tennis.app"
        app.mkdir()
        (app / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "example.tennis.app",
            "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "7",
        }))
        (app / "main.jsbundle").write_bytes(b"bundle")
        config = {"ios": {"bundleIdentifier": "example.tennis.app"},
                  "version": "1.0.0", "extra": {"network": {"public": {"apiBaseUrl": "http://127.0.0.1:18080"}}}}
        with (
            patch.object(manifest, "expo_config", return_value=config),
            patch.object(manifest, "product_commit", return_value="a" * 40),
            self.assertRaisesRegex(manifest.BuildIdentityError, "Record the confirmed artifact source"),
        ):
            manifest.build_manifest(self.app, "ios", self.override, artifact=app, runtime="iOS 27.0")

    def test_android_apk_identity_version_and_sha_are_checked(self):
        apk = self.root / "debug.apk"
        apk.write_bytes(b"synthetic apk bytes")
        with (
            patch.object(manifest.shutil, "which", return_value="/sdk/apkanalyzer"),
            patch.object(manifest, "capture", side_effect=["example.tennis", "1.0.0", "12"]),
        ):
            result = manifest.android_artifact_manifest(apk, "example.tennis")
        self.assertEqual(result["artifact_kind"], "android-apk")
        self.assertEqual(result["version_name"], "1.0.0")
        self.assertEqual(result["build_number"], "12")
        self.assertEqual(result["artifact_sha256"], manifest.sha256_path(apk))
        with (
            patch.object(manifest.shutil, "which", return_value="/sdk/apkanalyzer"),
            patch.object(manifest, "capture", return_value="other.package"),
        ):
            with self.assertRaisesRegex(manifest.BuildIdentityError, "application ID differs"):
                manifest.android_artifact_manifest(apk, "example.tennis")


if __name__ == "__main__":
    unittest.main()
