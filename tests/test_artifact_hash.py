"""Regression coverage for deterministic artifact hashing on Python 3.9."""

import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.artifact_hash import sha256_path


class ArtifactHashTest(unittest.TestCase):
    def test_directory_hash_does_not_require_hashlib_file_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "nested").mkdir()
            (root / "nested/value.txt").write_bytes(b"fixture bytes")

            expected = hashlib.sha256()
            relative = os.fsencode("nested")
            for part in (relative, b"directory", b""):
                expected.update(len(part).to_bytes(8, "big"))
                expected.update(part)
            file_digest = hashlib.sha256(b"fixture bytes").digest()
            relative = os.fsencode("nested/value.txt")
            for part in (relative, b"file", file_digest):
                expected.update(len(part).to_bytes(8, "big"))
                expected.update(part)

            def unavailable(*_args, **_kwargs):
                raise AssertionError("hashlib.file_digest must not be required")

            with patch.dict(hashlib.__dict__, {"file_digest": unavailable}, clear=False):
                actual = sha256_path(root)

            self.assertEqual(actual, expected.hexdigest())


if __name__ == "__main__":
    unittest.main()
