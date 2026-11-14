"""Tests for text line/span style extraction and coordinate hit-testing."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from inkipdf.analysis.text_style import extract_text_lines, line_at, style_at


def test_extract_text_lines_normal_sample(sample_paths: dict[str, Path]) -> None:
    """extract_text_lines extracts styled spans and hit-testing works at span centers."""
    doc = pymupdf.open(sample_paths["d"])
    try:
        page = doc[0]
        lines = extract_text_lines(page)
        assert len(lines) >= 4
        spans = [span for line in lines for span in line.spans]
        assert len(spans) >= 4

        for span in spans:
            assert span.font.strip() != ""
            assert span.size > 0.0
            assert span.color == (255, 255, 255)
            cx = 0.5 * (span.bbox[0] + span.bbox[2])
            cy = 0.5 * (span.bbox[1] + span.bbox[3])
            hit_ln = line_at(lines, cx, cy)
            hit_st = style_at(lines, cx, cy)
            assert hit_ln is not None
            assert hit_st is not None
            assert hit_st.text == span.text

        assert line_at(lines, 5.0, 5.0) is None
        assert style_at(lines, 5.0, 5.0) is None
    finally:
        doc.close()


def test_extract_text_lines_rotated_sample(sample_paths: dict[str, Path]) -> None:
    """Rotated sample spans have non-empty fonts and display bboxes inside page.rect."""
    doc = pymupdf.open(sample_paths["e"])
    try:
        page = doc[0]
        assert page.rotation == 90
        rect = page.rect
        lines = extract_text_lines(page)
        assert len(lines) >= 3

        for line in lines:
            lx0, ly0, lx1, ly1 = line.bbox
            assert rect.x0 <= lx0 < lx1 <= rect.x1
            assert rect.y0 <= ly0 < ly1 <= rect.y1
            for span in line.spans:
                assert span.font.strip() != ""
                sx0, sy0, sx1, sy1 = span.bbox
                assert rect.x0 <= sx0 < sx1 <= rect.x1
                assert rect.y0 <= sy0 < sy1 <= rect.y1
                cx = 0.5 * (sx0 + sx1)
                cy = 0.5 * (sy0 + sy1)
                assert line_at(lines, cx, cy) is not None
                assert style_at(lines, cx, cy) is not None
    finally:
        doc.close()
