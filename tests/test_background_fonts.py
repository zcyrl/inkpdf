"""Tests for background color resolution and font matching/extraction."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from inkipdf.analysis.background import background_color, sample_pixel
from inkipdf.analysis.fonts import (
    font_supports,
    resolve_style_font,
    strip_subset_prefix,
)
from inkipdf.analysis.text_style import extract_text_lines
from tests.make_samples import KALAM_FONT_PATH


def test_dark_page_background_and_sample_pixel(sample_paths: dict[str, Path]) -> None:
    """d_dark_notes background and sample_pixel return dark RGB values (< 80 per channel)."""
    doc = pymupdf.open(sample_paths["d"])
    try:
        page = doc[0]
        lines = extract_text_lines(page)
        assert lines
        first_span = lines[0].spans[0]

        bg = background_color(page, first_span.bbox)
        assert len(bg) == 3
        assert all(0 <= channel < 80 for channel in bg)

        px = sample_pixel(page, 12.0, 12.0)
        assert len(px) == 3
        assert all(0 <= channel < 80 for channel in px)
    finally:
        doc.close()


def test_resolve_style_font_on_dark_sample(sample_paths: dict[str, Path]) -> None:
    """resolve_style_font extracts and resolves a valid embedded fontfile on d_dark_notes."""
    doc = pymupdf.open(sample_paths["d"])
    try:
        page = doc[0]
        lines = extract_text_lines(page)
        span = lines[0].spans[0]

        resolved = resolve_style_font(doc, page, span)
        assert resolved.embedded is True
        assert resolved.fontfile is not None
        assert Path(resolved.fontfile).is_file()
        assert font_supports(resolved.fontfile, span.text)
    finally:
        doc.close()


def test_strip_subset_prefix_and_font_supports() -> None:
    """strip_subset_prefix removes 6-letter uppercase tags and font_supports checks cmap."""
    assert strip_subset_prefix("ABCDEF+Kalam-Regular") == "Kalam-Regular"
    assert strip_subset_prefix("XPYDQL+NotoSans") == "NotoSans"
    assert strip_subset_prefix("Helvetica-Bold") == "Helvetica-Bold"

    assert KALAM_FONT_PATH.is_file()
    assert font_supports(str(KALAM_FONT_PATH), "Hello InkPDF 123!") is True
    # U+4E2D (CJK ideograph) and U+FFFF are not in Kalam-Regular.ttf
    assert font_supports(str(KALAM_FONT_PATH), "Hello \u4e2d") is False
    assert font_supports(str(KALAM_FONT_PATH), "\uffff") is False
    assert font_supports("/nonexistent/font.ttf", "abc") is False
