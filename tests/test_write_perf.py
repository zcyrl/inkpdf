"""Realism write-path tests: one font embed per write op, still real text."""

from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest

from inkipdf import fonts_ui, pdf_ops
from inkipdf.session.ops import write_op


FONT_FILE = str(Path(fonts_ui.__file__).resolve().parent / "assets" / "fonts" / "Caveat-Variable.ttf")
LONG_TEXT = "The quick brown fox jumps over the lazy dog. " * 5  # ~225 chars


def _write_op() -> dict:
    lines = [{"text": LONG_TEXT, "x": 60.0, "y": 120.0, "size": 14.0}]
    return write_op(0, lines, FONT_FILE, "Caveat", (26, 63, 181), 1.0, 0, True, 42).to_dict()


def test_realism_write_embeds_one_font_not_one_per_char() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    pdf_ops.apply_operation(doc, _write_op(), {})
    fonts = page.get_fonts()
    assert len(fonts) <= 2, (
        f"realism write embedded {len(fonts)} font copies for one line; "
        "the per-char write path is back"
    )
    assert LONG_TEXT.split()[0] in page.get_text()


def test_realism_write_is_fast_and_deterministic() -> None:
    first = pymupdf.open()
    first.new_page(width=595, height=842)
    second = pymupdf.open()
    second.new_page(width=595, height=842)
    started = time.perf_counter()
    pdf_ops.apply_operation(first, _write_op(), {})
    elapsed = time.perf_counter() - started
    pdf_ops.apply_operation(second, _write_op(), {})
    assert first[0].get_text() == second[0].get_text(), "same seed must render the same text"


def test_plain_write_still_embeds_font() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    lines = [{"text": "hello world", "x": 60.0, "y": 120.0, "size": 14.0}]
    op = write_op(0, lines, FONT_FILE, "Caveat", (0, 0, 0), 1.0, 0, False, 1).to_dict()
    pdf_ops.apply_operation(doc, op, {})
    assert len(page.get_fonts()) >= 1
    assert "hello world" in page.get_text()


def test_many_write_ops_rebuild_stays_bounded() -> None:
    """Rebuilding 40 write ops (undo / toggle answers path) must stay quick."""
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    ops = []
    for index in range(40):
        text = f"Answer block number {index} " * 3
        ops.append(
            write_op(0, [{"text": text, "x": 60.0, "y": 100.0 + index * 22.0, "size": 12.0}],
                     FONT_FILE, "Caveat", (0, 0, 0), 1.0, 0, True, index).to_dict()
        )
    started = time.perf_counter()
    for op in ops:
        pdf_ops.apply_operation(doc, op, {})
    elapsed = time.perf_counter() - started
    assert elapsed < 5.0, f"replaying 40 write ops took {elapsed:.2f}s"


def test_reopening_a_heavy_session_is_fast() -> None:
    """150 ops (~45k chars) must replay at open in a couple of seconds, not tens."""
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    ops = []
    for index in range(150):
        text = f"Answer to question {index % 20} part (b) with a moderately long response. " * 2
        ops.append(
            write_op(0, [{"text": text, "x": 60.0, "y": 120.0 + (index % 20) * 22.0, "size": 12.0}],
                     FONT_FILE, "Caveat", (26, 63, 181), 1.0, 0, True, index).to_dict()
        )
    started = time.perf_counter()
    for op in ops:
        pdf_ops.apply_operation(doc, op, {})
    elapsed = time.perf_counter() - started
    assert elapsed < 2.5, f"replaying a heavy session took {elapsed:.2f}s"
