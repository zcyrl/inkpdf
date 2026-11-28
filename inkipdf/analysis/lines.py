"""Automatic answer-line detection and block grouping for Direct-Write mode."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, replace
from typing import Iterable

import numpy as np
import pymupdf

_LINE_CHARS = frozenset("._…-—–‒―⋅·•")
_DY_TOL = 0.6
_Y_MERGE_TOL = 0.8
_GAP_MERGE_TOL = 6.0
_MIN_LINE_LEN = 40.0
_MAX_RECT_HEIGHT = 1.5
_DEFAULT_PITCH = 22.0


@dataclass(frozen=True)
class AnswerLine:
    """A single horizontal answer line detected on a PDF page."""

    page: int
    x0: float
    x1: float
    y: float          # baseline / the drawn line itself
    block_id: int = -1
    pitch: float = 0.0


@dataclass
class AnswerBlock:
    """A contiguous group of answer lines belonging to one question area."""

    block_id: int
    page: int
    lines: list[AnswerLine]
    pitch: float


def _extract_vector_segments(page: pymupdf.Page) -> list[tuple[float, float, float]]:
    """Extract raw horizontal segments (x0, x1, y) from vector drawings."""
    segments: list[tuple[float, float, float]] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        drawings = []

    for drawing in drawings:
        fill = drawing.get("fill")
        if fill is not None and all(float(channel) > 0.92 for channel in fill):
            # White watermark/background boxes are not answer lines.
            continue
        items = drawing.get("items") or []
        has_vertical_or_curve = False
        horiz_count = 0
        for item in items:
            if not item:
                continue
            kind = item[0]
            if kind == "c":
                has_vertical_or_curve = True
            elif kind == "l" and len(item) >= 3:
                p1, p2 = item[1], item[2]
                dx = abs(float(p2.x) - float(p1.x))
                dy = abs(float(p2.y) - float(p1.y))
                if dy > 6.0 and dx < 2.0:
                    has_vertical_or_curve = True
                elif dy < _DY_TOL and dx >= _MIN_LINE_LEN:
                    horiz_count += 1
        if has_vertical_or_curve and horiz_count <= 2:
            # Closed card/box border or badge outline rather than ruled lines.
            continue
        added_from_items = False
        for item in items:
            if not item:
                continue
            kind = item[0]
            if kind == "l" and len(item) >= 3:
                p1, p2 = item[1], item[2]
                dx = abs(float(p2.x) - float(p1.x))
                dy = abs(float(p2.y) - float(p1.y))
                if dy < _DY_TOL and dx > 0.05:
                    x0 = min(float(p1.x), float(p2.x))
                    x1 = max(float(p1.x), float(p2.x))
                    y = 0.5 * (float(p1.y) + float(p2.y))
                    segments.append((x0, x1, y))
                    added_from_items = True
            elif kind == "re" and len(item) >= 2:
                rect = pymupdf.Rect(item[1]).normalize()
                width = rect.width
                height = rect.height
                if 0.0 <= height < _MAX_RECT_HEIGHT and width > 0.05:
                    y = 0.5 * (float(rect.y0) + float(rect.y1))
                    segments.append((float(rect.x0), float(rect.x1), y))
                    added_from_items = True
            elif kind == "qu" and len(item) >= 2:
                rect = pymupdf.Quad(item[1]).rect.normalize()
                if 0.0 <= rect.height < _MAX_RECT_HEIGHT and rect.width > 0.05:
                    y = 0.5 * (float(rect.y0) + float(rect.y1))
                    segments.append((float(rect.x0), float(rect.x1), y))
                    added_from_items = True

        if not added_from_items:
            raw_rect = drawing.get("rect")
            if raw_rect is not None:
                rect = pymupdf.Rect(raw_rect).normalize()
                if 0.0 <= rect.height < _MAX_RECT_HEIGHT and rect.width > 0.05:
                    y = 0.5 * (float(rect.y0) + float(rect.y1))
                    segments.append((float(rect.x0), float(rect.x1), y))

    return segments


def _is_line_text(text: str) -> bool:
    """Return True if text is >= 8 chars and >= 70% dot/underscore/dash/ellipsis."""
    stripped = text.strip()
    if len(stripped) < 8:
        return False
    count = sum(1 for ch in stripped if ch in _LINE_CHARS)
    if count / len(stripped) >= 0.70:
        return True
    non_space = [ch for ch in stripped if not ch.isspace()]
    if len(non_space) >= 8 and all(ch in _LINE_CHARS for ch in non_space):
        return True
    return False


def _extract_text_segments(page: pymupdf.Page) -> list[tuple[float, float, float]]:
    """Extract horizontal segments from dotted/underscored/dashed text spans."""
    segments: list[tuple[float, float, float]] = []
    try:
        text_dict = page.get_text("dict")
    except Exception:
        return segments

    for block in text_dict.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = str(span.get("text", ""))
                if not _is_line_text(text):
                    continue
                bbox = span.get("bbox")
                if not bbox or len(bbox) < 4:
                    continue
                x0 = float(min(bbox[0], bbox[2]))
                x1 = float(max(bbox[0], bbox[2]))
                origin = span.get("origin")
                if origin and len(origin) >= 2 and bbox[1] <= float(origin[1]) <= bbox[3] + 2.0:
                    y = float(origin[1])
                else:
                    y = float(bbox[3])
                if x1 - x0 > 0.05:
                    segments.append((x0, x1, y))
    return segments


def _extract_raster_segments(page: pymupdf.Page) -> list[tuple[float, float, float]]:
    """Find answer lines in scanned/image-only pages.

    The page is rendered at a modest resolution, then each row is reduced to
    long dark horizontal runs (small gaps are merged so dotted and dashed
    lines become one span).  Text rows are rejected by their vertical
    thickness; raster lines are returned in PDF points.
    """
    if page.rotation:
        # Rotated scanned pages are uncommon; vector/text detection still
        # applies there.  Avoid returning display-space lines that would be
        # rotated twice by the worker.
        return []
    try:
        base_dpi = 150.0
        longest = max(page.rect.width, page.rect.height)
        dpi = min(base_dpi, 2300.0 * 72.0 / max(1.0, longest))
        dpi = max(96.0, dpi)
        dpi = int(round(dpi))
        pix = page.get_pixmap(dpi=dpi, alpha=False, colorspace=pymupdf.csRGB)
    except Exception:
        return []
    width, height, stride = pix.width, pix.height, pix.stride
    if width < 40 or height < 40:
        return []
    raw = np.frombuffer(pix.samples, dtype=np.uint8)
    if stride < width * 3:
        return []
    rgb = raw.reshape(height, stride)[:, : width * 3].reshape(height, width, 3)
    gray = rgb.astype(np.float32).mean(axis=2)
    sample = gray[:: max(1, height // 80), :: max(1, width // 80)]
    background = float(np.median(sample))
    if background >= 100.0:
        threshold = min(205.0, background - 42.0)
    else:
        threshold = min(235.0, background + 55.0)
    dark = gray < threshold
    scale = 72.0 / dpi
    min_span = max(80, int(width * 0.16))
    gap_px = max(6, int(round(6.0 * dpi / 72.0)))
    candidates: list[tuple[int, int, int]] = []
    row_counts = dark.sum(axis=1)
    for y in np.flatnonzero(row_counts >= 10):
        xs = np.flatnonzero(dark[y])
        if xs.size < 2:
            continue
        breaks = np.flatnonzero(np.diff(xs) > gap_px)
        starts = np.concatenate(([0], breaks + 1))
        ends = np.concatenate((breaks, [xs.size - 1]))
        best_x0 = best_x1 = 0
        best_len = 0
        for left, right in zip(starts, ends):
            x0 = int(xs[left])
            x1 = int(xs[right])
            length = x1 - x0
            if length > best_len:
                best_len = length
                best_x0, best_x1 = x0, x1
        if best_len >= min_span:
            candidates.append((int(y), best_x0, best_x1))
    if not candidates:
        return []
    groups: list[list[tuple[int, int, int]]] = []
    for item in candidates:
        if groups and item[0] - groups[-1][-1][0] <= 3:
            groups[-1].append(item)
        else:
            groups.append([item])
    segments: list[tuple[float, float, float]] = []
    for group in groups:
        # Text runs are >6 pixels tall at 150 dpi; a rule is 1-3 pixels.
        if len(group) > 6:
            continue
        best = max(group, key=lambda item: item[2] - item[1])
        x0, x1 = best[1], best[2]
        if x1 - x0 < max(min_span, width * 0.20):
            continue
        y = (group[0][0] + group[-1][0]) / 2.0
        segments.append((x0 * scale, x1 * scale, y * scale))
    return segments


def _merge_segments(
    segments: Iterable[tuple[float, float, float]],
    y_tol: float = _Y_MERGE_TOL,
    max_gap: float = _GAP_MERGE_TOL,
    min_len: float = _MIN_LINE_LEN,
) -> list[tuple[float, float, float]]:
    """Merge collinear segments within y_tol and horizontal gap < max_gap."""
    cleaned = [
        (min(x0, x1), max(x0, x1), y)
        for x0, x1, y in segments
        if abs(x1 - x0) > 0.05
    ]
    if not cleaned:
        return []

    cleaned.sort(key=lambda s: (s[2], s[0], s[1]))

    # Group into y-bands where segments share the same y within y_tol.
    y_bands: list[list[tuple[float, float, float]]] = []
    for seg in cleaned:
        if not y_bands:
            y_bands.append([seg])
            continue
        band = y_bands[-1]
        band_y = sum(item[2] for item in band) / len(band)
        if abs(seg[2] - band_y) <= y_tol or abs(seg[2] - band[-1][2]) <= y_tol:
            band.append(seg)
        else:
            y_bands.append([seg])

    merged: list[tuple[float, float, float]] = []
    for band in y_bands:
        band.sort(key=lambda s: (s[0], s[1]))
        cur_x0, cur_x1, cur_y = band[0]
        cur_weight = max(0.1, cur_x1 - cur_x0)
        for nx0, nx1, ny in band[1:]:
            gap = nx0 - cur_x1
            if gap < max_gap and abs(ny - cur_y) <= y_tol:
                w = max(0.1, nx1 - nx0)
                cur_y = (cur_y * cur_weight + ny * w) / (cur_weight + w)
                cur_weight += w
                cur_x0 = min(cur_x0, nx0)
                cur_x1 = max(cur_x1, nx1)
            else:
                if cur_x1 - cur_x0 >= min_len:
                    merged.append((cur_x0, cur_x1, cur_y))
                cur_x0, cur_x1, cur_y = nx0, nx1, ny
                cur_weight = max(0.1, cur_x1 - cur_x0)
        if cur_x1 - cur_x0 >= min_len:
            merged.append((cur_x0, cur_x1, cur_y))

    merged.sort(key=lambda s: (s[2], s[0]))
    return merged


def _similar_x_extent(a: AnswerLine, b: AnswerLine) -> bool:
    """Return True if two lines have similar horizontal extent."""
    width_a = max(1.0, a.x1 - a.x0)
    width_b = max(1.0, b.x1 - b.x0)
    overlap = min(a.x1, b.x1) - max(a.x0, b.x0)
    if overlap <= 0.0:
        return False
    min_width = min(width_a, width_b)
    if overlap / min_width < 0.60:
        return False
    return abs(a.x1 - b.x1) <= 45.0 and abs(a.x0 - b.x0) <= 75.0


def group_answer_blocks(lines: list[AnswerLine]) -> list[AnswerBlock]:
    """Group consecutive lines with similar x-extent and gap <= 1.4 * median pitch."""
    if not lines:
        return []

    ordered = sorted(lines, key=lambda ln: (ln.page, ln.y, ln.x0))

    # Compute candidate vertical gaps on the same page with similar x-extent.
    candidate_gaps: list[float] = []
    for prev, curr in zip(ordered, ordered[1:]):
        if prev.page != curr.page:
            continue
        dy = curr.y - prev.y
        if 5.0 <= dy <= 72.0 and _similar_x_extent(prev, curr):
            candidate_gaps.append(dy)

    median_pitch = float(statistics.median(candidate_gaps)) if candidate_gaps else _DEFAULT_PITCH
    max_gap = 1.4 * median_pitch

    raw_groups: list[list[AnswerLine]] = [[ordered[0]]]
    for curr in ordered[1:]:
        prev = raw_groups[-1][-1]
        dy = curr.y - prev.y
        if (
            curr.page == prev.page
            and 4.0 <= dy <= max_gap
            and _similar_x_extent(prev, curr)
        ):
            raw_groups[-1].append(curr)
        else:
            raw_groups.append([curr])

    blocks: list[AnswerBlock] = []
    for block_id, group in enumerate(raw_groups):
        if len(group) >= 2:
            gaps = [
                group[i + 1].y - group[i].y
                for i in range(len(group) - 1)
                if group[i + 1].y - group[i].y > 1.0
            ]
            pitch = float(statistics.median(gaps)) if gaps else median_pitch
        else:
            pitch = median_pitch

        updated_lines = [
            replace(ln, block_id=block_id, pitch=pitch)
            for ln in group
        ]
        blocks.append(
            AnswerBlock(
                block_id=block_id,
                page=updated_lines[0].page,
                lines=updated_lines,
                pitch=pitch,
            )
        )

    return blocks


_HANDWRITING_SPAN_TAGS = (
    "caveat", "patrick", "kalam", "homemade", "hand", "script",
    "indie", "architect", "dancing", "permanent", "gochi", "shortstack",
    "comic", "courgette", "marker", "pen", "write", "casual",
)


def _span_is_handwriting(span: dict) -> bool:
    """True for spans written by this app's handwriting fonts.

    InkPDF embeds the handwriting font (e.g. Kalam/Caveat) when committing
    answers.  Re-detecting lines on a page that already has writing must NOT
    treat those spans as printed text, otherwise every ruled line under the
    user's own answers is filtered out as an "underline" and Direct-Write
    stops following the lines.
    """
    font = str(span.get("font", "")).lower()
    return any(tag in font for tag in _HANDWRITING_SPAN_TAGS)


def _extract_non_line_text_boxes(
    page: pymupdf.Page,
) -> tuple[list[tuple[float, float, float, float]], bool]:
    """Return (non-line text span bboxes, has_large_image_block)."""
    boxes: list[tuple[float, float, float, float]] = []
    has_image = False
    try:
        text_dict = page.get_text("dict")
    except Exception:
        return boxes, False

    for block in text_dict.get("blocks", []):
        btype = block.get("type", 0)
        if btype == 1:
            bbox = block.get("bbox")
            if bbox and len(bbox) >= 4 and (bbox[2] - bbox[0]) > 100 and (bbox[3] - bbox[1]) > 20:
                has_image = True
            continue
        if btype != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                if _span_is_handwriting(span):
                    continue
                text = str(span.get("text", "")).strip()
                if not text or _is_line_text(text):
                    continue
                bbox = span.get("bbox")
                if bbox and len(bbox) >= 4:
                    boxes.append((float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])))
    if not has_image:
        try:
            has_image = len(page.get_images()) > 0
        except Exception:
            pass
    return boxes, has_image


def _filter_underlines_and_headers(
    segments: list[tuple[float, float, float]],
    text_boxes: list[tuple[float, float, float, float]],
    page_height: float,
) -> list[tuple[float, float, float]]:
    """Filter out segments that underline printed text spans or sit at extreme page edges."""
    out: list[tuple[float, float, float]] = []
    for x0, x1, y in segments:
        width = max(1.0, x1 - x0)
        if page_height > 200.0 and (y < 32.0 or y > page_height - 36.0):
            continue
        overlapped = 0.0
        for tx0, ty0, tx1, ty1 in text_boxes:
            if (ty0 - 1.5) <= y <= (ty1 + 10.5):
                ov = min(x1, tx1) - max(x0, tx0)
                if ov > 0:
                    overlapped += ov
        if overlapped / width >= 0.15 or overlapped >= 40.0:
            continue
        out.append((x0, x1, y))
    return out


def detect_answer_blocks(
    page: pymupdf.Page,
    page_number: int = 0,
) -> tuple[list[AnswerLine], list[AnswerBlock]]:
    """Detect answer lines on a page and group them into answer blocks."""
    text_boxes, has_image = _extract_non_line_text_boxes(page)
    raw_segments = _extract_vector_segments(page) + _extract_text_segments(page)
    merged = _merge_segments(raw_segments)
    merged = _filter_underlines_and_headers(merged, text_boxes, float(page.rect.height))
    # Raster scanning is used for image-only/scanned pages AND hybrid pages
    # (e.g., classified past papers where question cards are vector but answer
    # line areas are embedded images).
    if len(merged) < 2 or has_image:
        raster = _extract_raster_segments(page)
        raster = _filter_underlines_and_headers(raster, text_boxes, float(page.rect.height))
        if raster:
            for x0, x1, y in raster:
                duplicate = False
                for vx0, vx1, vy in merged:
                    overlap = min(x1, vx1) - max(x0, vx0)
                    if abs(y - vy) <= 2.5 and overlap > 0.45 * max(1.0, min(x1 - x0, vx1 - vx0)):
                        duplicate = True
                        break
                if not duplicate:
                    merged.append((x0, x1, y))
    merged.sort(key=lambda item: (item[2], item[0]))
    initial_lines = [
        AnswerLine(page=page_number, x0=x0, x1=x1, y=y)
        for x0, x1, y in merged
    ]
    blocks = group_answer_blocks(initial_lines)
    populated_lines = [ln for block in blocks for ln in block.lines]
    return populated_lines, blocks


def detect_answer_lines(page: pymupdf.Page, page_number: int = 0) -> list[AnswerLine]:
    """Detect all answer lines on a page, populated with block_id and pitch."""
    populated_lines, _ = detect_answer_blocks(page, page_number=page_number)
    return populated_lines


def nearest_line(
    lines: list[AnswerLine],
    x: float,
    y: float,
    y_tol: float = 14.0,
    x_margin: float = 6.0,
) -> AnswerLine | None:
    """Return the nearest line within y_tol vertically and [x0 - x_margin, x1 + x_margin]."""
    best: AnswerLine | None = None
    best_key: tuple[float, float] | None = None
    for line in lines:
        dy = abs(line.y - y)
        if dy > y_tol:
            continue
        if x < line.x0 - x_margin or x > line.x1 + x_margin:
            continue
        if x < line.x0:
            dx = line.x0 - x
        elif x > line.x1:
            dx = x - line.x1
        else:
            dx = 0.0
        key = (dy, dx)
        if best_key is None or key < best_key:
            best = line
            best_key = key
    return best


def adjacent_line(
    lines: list[AnswerLine],
    line: AnswerLine,
    direction: int,
) -> AnswerLine | None:
    """Return the adjacent line in the same block (direction > 0 for next, < 0 for prev)."""
    if direction == 0 or not lines:
        return None
    step = 1 if direction > 0 else -1

    if line.block_id >= 0:
        candidates = [
            ln for ln in lines
            if ln.page == line.page and ln.block_id == line.block_id
        ]
    else:
        candidates = [ln for ln in lines if ln.page == line.page]

    if not candidates:
        return None

    candidates.sort(key=lambda ln: (ln.y, ln.x0))

    match_idx: int | None = None
    for idx, cand in enumerate(candidates):
        if cand == line or (
            abs(cand.y - line.y) < 0.5
            and abs(cand.x0 - line.x0) < 1.0
            and abs(cand.x1 - line.x1) < 1.0
        ):
            match_idx = idx
            break

    if match_idx is not None:
        target = match_idx + step
        if 0 <= target < len(candidates):
            return candidates[target]
        return None

    if step > 0:
        below = [c for c in candidates if c.y > line.y + 0.5]
        return min(below, key=lambda c: c.y - line.y) if below else None
    above = [c for c in candidates if c.y < line.y - 0.5]
    return min(above, key=lambda c: line.y - c.y) if above else None
