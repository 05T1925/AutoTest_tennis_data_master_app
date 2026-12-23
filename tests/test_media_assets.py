"""Fixed synthetic media signatures and SHA-256 manifest stay reproducible."""

import hashlib
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "fixtures/media"


class MediaAssetsTest(unittest.TestCase):
    def test_fixed_png_and_mp4_hashes_match_the_manifest(self):
        entries = {}
        for line in (MEDIA / "manifest.sha256").read_text().splitlines():
            digest, name = line.split(maxsplit=1)
            entries[name.strip()] = digest
        self.assertEqual(set(entries), {"synthetic-tennis-court.png", "synthetic-tennis-rally.mp4"})
        for name, expected in entries.items():
            self.assertEqual(hashlib.sha256((MEDIA / name).read_bytes()).hexdigest(), expected)

    def test_assets_have_decodable_container_signatures(self):
        png = (MEDIA / "synthetic-tennis-court.png").read_bytes()
        mp4 = (MEDIA / "synthetic-tennis-rally.mp4").read_bytes()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreaterEqual(len(mp4), 12)
        self.assertEqual(mp4[4:8], b"ftyp")
        self.assertLess(len(mp4), 128 * 1024)


if __name__ == "__main__":
    unittest.main()
