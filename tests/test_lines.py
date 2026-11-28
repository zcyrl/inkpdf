"""Tests for answer-line detection, block grouping, snapping, and navigation."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from inkipdf.analysis.lines import (
    adjacent_line,
    detect_answer_blocks,
    detect_answer_lines,
    nearest_line,
)


@pytest.mark.parametrize("sample_key", ["a", "b", "c"])
def test_answer_line_counts_and_blocks(sample_paths: dict[str, Path], sample_key: str) -> None:
    """Samples a, b, and c each detect 8 merged answer lines grouped into 2 blocks."""
    doc = pymupdf.open(sample_paths[sample_key])
    try:
        page = doc[0]
        lines, blocks = detect_answer_blocks(page, page_number=0)
        direct_lines = detect_answer_lines(page, page_number=0)

        assert len(lines) == 8
        assert len(direct_lines) == 8
        assert len(blocks) == 2
        for block in blocks:
            assert block.pitch > 0.0
            assert len(block.lines) == 4
        for line in lines:
            assert line.block_id in (0, 1)
            assert line.pitch == pytest.approx(24.0, abs=1.0)
            assert line.x1 - line.x0 >= 40.0
    finally:
        doc.close()


def test_nearest_line_snapping_and_adjacent(sample_paths: dict[str, Path]) -> None:
    """nearest_line snaps within 14pt vertically and adjacent_line navigates within blocks."""
    doc = pymupdf.open(sample_paths["a"])
    try:
        lines = detect_answer_lines(doc[0], page_number=0)
        first = lines[0]
        mid_x = 0.5 * (first.x0 + first.x1)

        snapped = nearest_line(lines, mid_x, first.y + 11.5)
        assert snapped is not None
        assert abs(snapped.y - (first.y + 11.5)) <= 14.0
        assert snapped == first

        # Outside vertical tolerance (> 14pt from first and > 14pt from any line above)
        assert nearest_line(lines, mid_x, first.y - 20.0) is None
        # Outside horizontal margin
        assert nearest_line(lines, first.x0 - 20.0, first.y) is None

        # Adjacent navigation within block 0
        second = adjacent_line(lines, first, 1)
        assert second == lines[1]
        back_to_first = adjacent_line(lines, second, -1)
        assert back_to_first == first
        assert adjacent_line(lines, first, -1) is None
        assert adjacent_line(lines, first, 0) is None
        # End of block 0 (index 3) does not cross into block 1
        assert adjacent_line(lines, lines[3], 1) is None
    finally:
        doc.close()


def test_rotated_page_does_not_crash(sample_paths: dict[str, Path]) -> None:
    """Running line detection on a 90-degree rotated page completes without error."""
    doc = pymupdf.open(sample_paths["e"])
    try:
        lines, blocks = detect_answer_blocks(doc[0], page_number=0)
        assert isinstance(lines, list)
        assert isinstance(blocks, list)
    finally:
        doc.close()


def test_empty_page_returns_empty_list() -> None:
    """A page with no drawings and no text returns empty lists for lines and blocks."""
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=595.0, height=842.0)
        lines, blocks = detect_answer_blocks(page, page_number=0)
        assert lines == []
        assert blocks == []
        assert detect_answer_lines(page, page_number=0) == []
    finally:
        doc.close()


def test_scanned_page_finds_raster_answer_lines() -> None:
    """Image-only pages get answer lines from the rendered page, not text/vectors."""
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=595.0, height=842.0)
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 595, 842), False)
        pix.clear_with(255)
        # Dotted rules, like the scanned past-paper answer lines.
        for y in (300, 330, 360):
            for x in range(80, 520, 3):
                for dy in (0, 1):
                    pix.set_pixel(x, y + dy, (25, 25, 25))
        page.insert_image(page.rect, pixmap=pix)

        lines, blocks = detect_answer_blocks(page, page_number=0)
        assert len(lines) >= 3
        assert len({round(line.y, 1) for line in lines}) >= 3
        assert len(blocks) == 1
        for line in lines:
            assert line.x1 - line.x0 >= 300.0
            assert line.pitch > 0.0
    finally:
        doc.close()


def test_snap_line_prefers_the_line_below_a_click() -> None:
    """Clicking in the writing space above a line selects that line."""
    from inkipdf.analysis.lines import snap_line

    lines = [
        {"x0": 50.0, "x1": 500.0, "y": 100.0, "pitch": 22.0, "block_id": 0},
        {"x0": 50.0, "x1": 500.0, "y": 122.0, "pitch": 22.0, "block_id": 0},
        {"x0": 50.0, "x1": 500.0, "y": 144.0, "pitch": 22.0, "block_id": 0},
    ]
    # 15 pt above the second line (well inside its writing space).
    assert snap_line(lines, 200, 107)["y"] == 122.0
    # Just under a line still means that line.
    assert snap_line(lines, 200, 103)["y"] == 100.0
    # Far below the block, or outside it horizontally: free placement.
    assert snap_line(lines, 200, 175) is None
    assert snap_line(lines, 600, 120) is None


def test_dotted_line_after_a_label_starts_after_the_label() -> None:
    """'rate = ........' must give a line that starts at the dots, not at the label."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 200), "rate of reaction = " + "." * 60, fontsize=11)
    page.insert_text((72, 260), "." * 90, fontsize=11)
    page.insert_text((72, 284), "." * 90, fontsize=11)
    try:
        lines = detect_answer_lines(page, page_number=0)
        labelled = [ln for ln in lines if abs(ln.y - 200) < 2]
        assert len(labelled) == 1
        label_width = pymupdf.get_text_length("rate of reaction = ", fontsize=11)
        assert labelled[0].x0 >= 72 + label_width - 2
    finally:
        doc.close()
