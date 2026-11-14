"""Tests for worker PDF operations: write, edit_text, highlight, and delete_annot."""

from __future__ import annotations

import pymupdf
import pytest

from inkipdf import pdf_ops
from inkipdf.analysis.text_style import extract_text_lines
from inkipdf.session.ops import annot_delete_op, annot_op, edit_op, write_op
from tests.make_samples import KALAM_FONT_PATH


def test_apply_write_embeds_font_and_saves_selectable_text() -> None:
    """apply_write writes selectable text with an embedded TTF that survives save/reload."""
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)

    op = write_op(
        page=0,
        lines=[{"text": "Handwritten answer 42", "x": 80.0, "y": 160.0, "size": 15.0}],
        fontfile=str(KALAM_FONT_PATH),
        fontname="Kalam",
        color=(26, 63, 181),
        opacity=1.0,
        rotation=0,
        realism=False,
        seed=0,
    )
    pdf_ops.apply_write(doc, op.to_dict())

    raw = doc.tobytes(garbage=3, deflate=True)
    doc.close()

    reloaded = pymupdf.open(stream=raw, filetype="pdf")
    try:
        rpage = reloaded[0]
        text = rpage.get_text("text")
        assert "Handwritten answer 42" in text
        fonts = rpage.get_fonts()
        assert len(fonts) >= 1
    finally:
        reloaded.close()


def test_apply_edit_text_replaces_text_and_preserves_baseline() -> None:
    """apply_edit masks old text and writes new text within ~1.5pt of original baseline."""
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)
    page.insert_text(
        (72.0, 180.0),
        "Original Helvetica sentence",
        fontsize=13.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )

    before_lines = extract_text_lines(page)
    assert len(before_lines) == 1
    before_span = before_lines[0].spans[0]
    orig_x, orig_y = before_span.origin

    op = edit_op(
        page=0,
        old_text=before_span.text,
        new_text="Updated Helvetica sentence",
        bbox=before_span.bbox,
        origin=before_span.origin,
        fontfile=None,
        fontname="helv",
        size=before_span.size,
        color=before_span.color,
        background=(255, 255, 255),
        rotation=0,
    )
    annot_map: dict[str, list[pymupdf.Annot]] = {}
    pdf_ops.apply_operation(doc, op.to_dict(), annot_map)

    raw = doc.tobytes(garbage=3, deflate=True)
    doc.close()

    reloaded = pymupdf.open(stream=raw, filetype="pdf")
    try:
        rpage = reloaded[0]
        full_text = rpage.get_text("text")
        assert "Original Helvetica sentence" not in full_text
        assert "Updated Helvetica sentence" in full_text

        after_lines = extract_text_lines(rpage)
        assert len(after_lines) >= 1
        after_span = after_lines[0].spans[0]
        assert after_span.origin[0] == pytest.approx(orig_x, abs=1.5)
        assert after_span.origin[1] == pytest.approx(orig_y, abs=1.5)
    finally:
        reloaded.close()


def test_apply_highlight_and_delete_annot() -> None:
    """apply_operation adds a Highlight annotation and delete_annot removes it."""
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=595.0, height=842.0)
        page.insert_text((72.0, 120.0), "Important highlighted phrase", fontsize=12.0)

        annot_map: dict[str, list[pymupdf.Annot]] = {}
        hl_op = annot_op(
            page=0,
            subtype="Highlight",
            quads=[(72.0, 108.0, 220.0, 124.0)],
            color=(255, 224, 40),
            opacity=0.4,
            content="Key exam point",
        )
        pdf_ops.apply_operation(doc, hl_op.to_dict(), annot_map)
        assert hl_op.id in annot_map
        assert len(list(page.annots() or [])) == 1

        del_op = annot_delete_op(page=0, target_id=hl_op.id)
        pdf_ops.apply_operation(doc, del_op.to_dict(), annot_map)
        assert hl_op.id not in annot_map
        assert len(list(page.annots() or [])) == 0
    finally:
        doc.close()
