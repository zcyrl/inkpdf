"""Tests for sidecar session persistence, pristine base caching, and crash recovery."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from inkipdf.session.ops import annot_op, write_op
from inkipdf.session.store import (
    SessionData,
    clear_recovery,
    ensure_base_copy,
    load_recovery,
    load_sidecar,
    save_recovery,
    save_sidecar,
    sha256_file,
)


def _create_dummy_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=400.0, height=400.0)
    page.insert_text((50.0, 80.0), "Session store test PDF", fontsize=12.0)
    doc.save(str(path), garbage=3, deflate=True, no_new_id=True)
    doc.close()
    return path


def test_sidecar_save_and_load_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Saving and loading a sidecar preserves operation IDs, kinds, data, and metadata."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    pdf_path = _create_dummy_pdf(tmp_path / "paper.pdf")
    sha = sha256_file(pdf_path)

    op1 = write_op(
        page=0,
        lines=[{"text": "My answer", "x": 72.0, "y": 140.0, "size": 14.0}],
        fontfile="/tmp/font.ttf",
        fontname="Kalam",
        color=(26, 63, 181),
        opacity=1.0,
        rotation=0,
    )
    op2 = annot_op(
        page=0,
        subtype="Highlight",
        rect=[72.0, 100.0, 200.0, 115.0],
        color=[255, 224, 40],
        content="Review this",
    )
    session = SessionData(
        ops=[op1, op2],
        bookmarks=[{"page": 0, "title": "Question 1"}],
        marks={"q1": 4},
        source_sha256=sha,
    )

    sidecar = save_sidecar(pdf_path, session)
    assert sidecar.is_file()

    loaded = load_sidecar(pdf_path)
    assert loaded is not None
    assert loaded.source_sha256 == sha
    assert loaded.bookmarks == [{"page": 0, "title": "Question 1"}]
    assert loaded.marks == {"q1": 4}
    assert len(loaded.ops) == 2
    assert [op.id for op in loaded.ops] == [op1.id, op2.id]
    assert [op.kind for op in loaded.ops] == ["write", "annot"]
    assert [op.data for op in loaded.ops] == [op1.data, op2.data]


def test_ensure_base_copy_and_sha256_stability(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """sha256_file is deterministic and ensure_base_copy stores identical bytes."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    pdf_path = _create_dummy_pdf(tmp_path / "original.pdf")

    sha1 = sha256_file(pdf_path)
    sha2 = sha256_file(pdf_path, chunk_size=128)
    assert len(sha1) == 64
    assert sha1 == sha2

    cached_base = ensure_base_copy(pdf_path, sha1)
    assert cached_base.is_file()
    assert cached_base.read_bytes() == pdf_path.read_bytes()


def test_recovery_roundtrip_and_clear(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """save_recovery, load_recovery, and clear_recovery round-trip SessionData cleanly."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    sha = "a" * 64
    op = annot_op(page=0, subtype="Text", point=[50.0, 60.0], content="Crash recovery note")
    session = SessionData(ops=[op], source_sha256=sha)

    rec_file = save_recovery(sha, session)
    assert rec_file.is_file()

    restored = load_recovery(sha)
    assert restored is not None
    assert restored.source_sha256 == sha
    assert len(restored.ops) == 1
    assert restored.ops[0].id == op.id
    assert restored.ops[0].data == op.data

    clear_recovery(sha)
    assert load_recovery(sha) is None
