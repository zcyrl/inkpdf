"""Edge-case tests: encrypted PDFs, mixed page sizes, rotated words, scanned pages, 50-page doc."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from inkipdf.analysis.text_style import extract_text_lines
from inkipdf.pdf_thread import _normalized_rect, _qimage


def test_encrypted_pdf_password_handling(tmp_path: Path) -> None:
    """Encrypted PDF fails authentication with wrong password and succeeds with right password."""
    enc_path = tmp_path / "encrypted.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=400.0, height=300.0)
    page.insert_text((50.0, 100.0), "Confidential exam paper", fontsize=12.0)
    doc.save(
        str(enc_path),
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="studentpass",
        owner_pw="teacherpass",
    )
    doc.close()

    reopened = pymupdf.open(enc_path)
    try:
        assert reopened.is_encrypted
        assert reopened.needs_pass
        assert not reopened.authenticate("wrongpass")
        assert reopened.authenticate("studentpass")
        assert "Confidential exam paper" in reopened[0].get_text("text")
    finally:
        reopened.close()


def test_mixed_page_sizes_and_no_text_layer() -> None:
    """Mixed page sizes keep distinct dimensions, and a graphics-only page yields [] words."""
    doc = pymupdf.open()
    try:
        doc.new_page(width=595.0, height=842.0)   # A4 portrait
        doc.new_page(width=842.0, height=595.0)   # A4 landscape
        doc.new_page(width=320.0, height=480.0)   # Custom size

        p0, p1, p2 = doc[0], doc[1], doc[2]

        # Draw vector art only on p0 (no text layer)
        shape = p0.new_shape()
        shape.draw_rect(pymupdf.Rect(40.0, 40.0, 200.0, 120.0))
        shape.finish(fill=(0.8, 0.85, 0.9), color=(0.2, 0.2, 0.2))
        shape.commit()

        assert (p0.rect.width, p0.rect.height) == (595.0, 842.0)
        assert (p1.rect.width, p1.rect.height) == (842.0, 595.0)
        assert (p2.rect.width, p2.rect.height) == (320.0, 480.0)

        assert p0.get_text("words") == []
        assert extract_text_lines(p0) == []
    finally:
        doc.close()


def test_rotated_page_words_inside_page_rect_and_qimage_helper(
    sample_paths: dict[str, Path],
) -> None:
    """Normalized word rects on a 90-degree rotated page lie inside page.rect, and _qimage renders."""
    doc = pymupdf.open(sample_paths["e"])
    try:
        page = doc[0]
        assert page.rotation == 90
        rect = page.rect
        raw_words = page.get_text("words")
        assert len(raw_words) > 0

        for item in raw_words:
            x0, y0, x1, y1 = _normalized_rect(page, pymupdf.Rect(item[:4]))
            assert rect.x0 <= x0 < x1 <= rect.x1
            assert rect.y0 <= y0 < y1 <= rect.y1

        pix = page.get_pixmap(matrix=pymupdf.Matrix(0.25, 0.25), alpha=False, colorspace=pymupdf.csRGB)
        for mode in ("normal", "invert", "sepia"):
            img = _qimage(pix, mode)
            assert not img.isNull()
            assert img.width() == pix.width
            assert img.height() == pix.height
    finally:
        doc.close()


def test_fifty_page_document_opens() -> None:
    """A 50-page document opens cleanly and reports page_count == 50."""
    doc = pymupdf.open()
    for i in range(50):
        page = doc.new_page(width=595.0, height=842.0)
        page.insert_text((72.0, 72.0), f"Page {i + 1} of 50", fontsize=11.0)
    raw = doc.tobytes(garbage=3, deflate=True)
    doc.close()

    reopened = pymupdf.open(stream=raw, filetype="pdf")
    try:
        assert reopened.page_count == 50
        assert "Page 50 of 50" in reopened[49].get_text("text")
    finally:
        reopened.close()
