"""Deterministic content hash for regular build files and app bundles."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def sha256_path(path: Path) -> str:
    path = path.expanduser()
    if path.is_symlink():
        raise ValueError("Artifact root may not be a symlink.")
    path = path.resolve(strict=True)
    if path.is_file():
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    if not path.is_dir():
        raise ValueError("Artifact must be a regular file or directory.")
    digest = hashlib.sha256()
    for child in sorted(path.rglob("*")):
        relative = os.fsencode(child.relative_to(path).as_posix())
        if child.is_symlink():
            kind = b"symlink"
            value = os.fsencode(os.readlink(child))
        elif child.is_dir():
            kind, value = b"directory", b""
        elif child.is_file():
            kind = b"file"
            with child.open("rb") as stream:
                value = hashlib.file_digest(stream, "sha256").digest()
        else:
            raise ValueError("Artifact contains an unsupported special file.")
        for part in (relative, kind, value):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()
