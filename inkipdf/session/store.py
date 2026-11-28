"""Sidecar files, the pristine base cache and crash recovery."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..settings import cache_dir
from .ops import Operation

SIDECAR_SUFFIX = ".inkpdf.json"
SIDECAR_VERSION = 1


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def base_cache_path(sha: str) -> Path:
    return cache_dir() / sha / "base.pdf"


def sidecar_path(pdf_path: Path) -> Path:
    return pdf_path.with_name(pdf_path.name + SIDECAR_SUFFIX)


def recovery_path(sha: str) -> Path:
    return cache_dir() / sha / "recovery.json"


@dataclass
class SessionData:
    ops: list[Operation] = field(default_factory=list)
    bookmarks: list[dict[str, Any]] = field(default_factory=list)
    marks: dict[str, Any] = field(default_factory=dict)
    source_sha256: str = ""
    saved_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": SIDECAR_VERSION,
            "source_sha256": self.source_sha256,
            "saved_at": time.time(),
            "ops": [op.to_dict() for op in self.ops],
            "bookmarks": self.bookmarks,
            "marks": self.marks,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SessionData":
        return cls(
            ops=[Operation.from_dict(item) for item in raw.get("ops", [])],
            bookmarks=list(raw.get("bookmarks", [])),
            marks=dict(raw.get("marks", {})),
            source_sha256=str(raw.get("source_sha256", "")),
            saved_at=float(raw.get("saved_at", 0.0) or 0.0),
        )


def ensure_base_copy(pdf_path: Path, sha: str) -> Path:
    """Keep an untouched copy of the opened PDF in the cache directory."""
    target = base_cache_path(sha)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        shutil.copyfile(pdf_path, tmp)
        os.replace(tmp, target)
    return target


def load_sidecar(pdf_path: Path) -> SessionData | None:
    path = sidecar_path(pdf_path)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    try:
        return SessionData.from_dict(raw)
    except (KeyError, TypeError, ValueError):
        return None


def save_sidecar(pdf_path: Path, session: SessionData) -> Path:
    path = sidecar_path(pdf_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(session.to_dict(), indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return path


def save_recovery(sha: str, session: SessionData) -> Path:
    path = recovery_path(sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(session.to_dict()), encoding="utf-8")
    os.replace(tmp, path)
    return path


def load_recovery(sha: str) -> SessionData | None:
    path = recovery_path(sha)
    if not path.exists() or path.stat().st_size < 2:
        return None
    try:
        return SessionData.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return None


def clear_recovery(sha: str) -> None:
    try:
        recovery_path(sha).unlink(missing_ok=True)
    except OSError:
        pass
