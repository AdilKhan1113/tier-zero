"""Download small ONNX models once, check their SHA-256, and keep them in the cache folder."""

from __future__ import annotations

import hashlib
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    archive: bool = False


def fetch(files: tuple[ModelFile, ...], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for f in files:
        marker = directory / f"{f.name}.ok"
        if marker.exists() and marker.read_text() == f.sha256:
            continue
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            target = Path(tmp) / "download"
            digest = hashlib.sha256()
            with (
                httpx.stream("GET", f.url, follow_redirects=True, timeout=120) as response,
                target.open("wb") as out,
            ):
                response.raise_for_status()
                for part in response.iter_bytes():
                    digest.update(part)
                    out.write(part)
            if digest.hexdigest() != f.sha256:
                raise RuntimeError(f"{f.url}: checksum mismatch, got {digest.hexdigest()}")
            if f.archive:
                with tarfile.open(target) as tar:
                    tar.extractall(directory, filter="data")
            else:
                target.replace(directory / f.name)
        marker.write_text(f.sha256)
    return directory
