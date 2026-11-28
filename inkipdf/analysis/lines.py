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


def _char_runs(chars: list[dict]) -> list[tuple[float, float, float]]:
    """Split a span's characters into runs made of line characters.

    A span such as ``"variable ............"`` yields only the dotted run, so
    typing starts after the printed label instead of on top of it.
    """
    runs: list[tuple[float, float, float]] = []
    start: int | None = None
    count = 0
    last_line_char = -1

    def flush(end: int) -> None:
        if start is None or count < 8:
            return
        first = chars[start]
        last = chars[end]
        x0 = float(min(first["bbox"][0], first["bbox"][2]))
        x1 = float(max(last["bbox"][0], last["bbox"][2]))
        origin = first.get("origin")
        if origin and len(origin) >= 2:
            y = float(origin[1])
        else:
            y = float(max(first["bbox"][1], first["bbox"][3]))
        if x1 - x0 > 0.05:
            runs.append((x0, x1, y))

    for index, char in enumerate(chars):
        ch = str(char.get("c", ""))
        if ch in _LINE_CHARS:
            if start is None:
                start = index
                count = 0
            count += 1
            last_line_char = index
        elif ch.isspace() and start is not None:
            continue
        else:
            if start is not None:
                flush(last_line_char)
            start = None
            count = 0
    if start is not None:
        flush(last_line_char)
    return runs


def _extract_text_segments(page: pymupdf.Page) -> list[tuple[float, float, float]]:
    """Extract horizontal segments from dotted/underscored/dashed text spans."""
    segments: list[tuple[float, float, float]] = []
    try:
        text_dict = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT)
    except Exception:
        return segments

    for block in text_dict.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            direction = line.get("dir") or (1.0, 0.0)
            if abs(float(direction[1])) > 0.1:
                continue
            for span in line.get("spans", []):
                chars = span.get("chars") or []
                text = "".join(str(c.get("c", "")) for c in chars)
                if not chars or sum(1 for ch in text if ch in _LINE_CHARS) < 8:
                    continue
                segments.extend(_char_runs(chars))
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
    r = rgb[:, :, 0]
    g = rgb[:, :, 1]
    b = rgb[:, :, 2]
    gray3 = r.astype(np.int16) + g + b          # 0..765, avoids float work
    sample = gray3[:: max(1, height // 80), :: max(1, width // 80)]
    background = float(np.median(sample)) / 3.0
    # Answer rules are neutral ink.  Coloured pixels (translucent blue/red
    # watermarks crossing the lines, highlighter) must not join the rule.
    chroma = (np.maximum(np.maximum(r, g), b).astype(np.int16)
              - np.minimum(np.minimum(r, g), b))
    if background >= 100.0:
        threshold = min(205.0, background - 42.0)
        dark = (gray3 < int(threshold * 3)) & (chroma < 40)
    else:
        # Light rules on a dark page.
        threshold = min(235.0, background + 55.0)
        dark = (gray3 > int(threshold * 3)) & (chroma < 40)
    scale = 72.0 / dpi
    # Short answer lines ("x = ........ cm") are ~50 pt; anything shorter
    # than that is a dash, a tick or text noise.
    min_span = max(int(round(48.0 * dpi / 72.0)), int(width * 0.07))
    gap_px = max(6, int(round(5.0 * dpi / 72.0)))

    # A rule (solid, dashed or dotted) is a *thin* horizontal structure:
    # paper is clear a few pixels above and below it in the same column.
    # Letters fail this test (their strokes continue above/below), so a
    # label printed on the same baseline - "rate of reaction = ......" -
    # does not hide the dots next to it.
    off0 = max(2, int(round(1.5 * dpi / 72.0)))   # allows rules up to ~1.5 pt thick
    off1 = max(off0 + 2, int(round(4.2 * dpi / 72.0)))
    counts = np.zeros((height + 1, width), dtype=np.int32)
    np.cumsum(dark, axis=0, out=counts[1:])

    def band(lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
        lo = np.clip(lo, 0, height)
        hi = np.clip(hi, 0, height)
        return counts[hi] - counts[lo]

    rows = np.arange(height)
    above = band(rows - off1, rows - off0 + 1)
    below = band(rows + off0, rows + off1 + 1)
    thin = dark & (above == 0) & (below == 0)

    candidates: list[tuple[int, int, int]] = []
    row_counts = thin.sum(axis=1)
    for y in np.flatnonzero(row_counts >= 8):
        xs = np.flatnonzero(thin[y])
        breaks = np.flatnonzero(np.diff(xs) > gap_px)
        starts = np.concatenate(([0], breaks + 1))
        ends = np.concatenate((breaks, [xs.size - 1]))
        for left, right in zip(starts, ends):
            x0 = int(xs[left])
            x1 = int(xs[right])
            length = x1 - x0
            if length < min_span:
                continue
            density = (right - left + 1) / max(1, length + 1)
            if density < 0.18:
                continue
            candidates.append((int(y), x0, x1))
    if not candidates:
        return []
    candidates.sort()
    groups: list[list[tuple[int, int, int]]] = []
    for item in candidates:
        placed = False
        for group in groups[-4:]:
            last = group[-1]
            if item[0] - last[0] <= 3 and min(item[2], last[2]) - max(item[1], last[1]) > 0:
                group.append(item)
                placed = True
                break
        if not placed:
            groups.append([item])
    segments: list[tuple[float, float, float]] = []
    for group in groups:
        best = max(group, key=lambda item: item[2] - item[1])
        x0, x1 = best[1], best[2]
        y_top, y_bottom = group[0][0], group[-1][0]
        trimmed = _clear_stretch(dark, x0, x1, y_top, y_bottom, dpi)
        if trimmed is None:
            continue
        x0, x1 = trimmed
        if x1 - x0 < min_span:
            continue
        y = (y_top + y_bottom) / 2.0
        segments.append((x0 * scale, x1 * scale, y * scale))
    return segments


def _clear_stretch(dark: np.ndarray, x0: int, x1: int, y_top: int, y_bottom: int,
                   dpi: float) -> tuple[int, int] | None:
    """Return the part of a dark run that has clear paper directly above it.

    A printed answer rule has empty paper above it; a row of text (or a
    label such as "variable" printed on the line) does not.  Columns with
    ink in a band just above the run are "blocked"; the longest stretch of
    unblocked columns (tolerating small specks) is the real line.
    """
    px = dpi / 72.0
    band_top = max(0, int(y_top - 7.5 * px))
    band_bottom = max(0, int(y_top - 1.5 * px))
    if band_bottom <= band_top:
        return (x0, x1)
    band = dark[band_top:band_bottom, x0:x1 + 1]
    if band.size == 0:
        return (x0, x1)
    blocked = band.any(axis=0)
    # Tolerate isolated specks (dots of an "i", scan noise) up to ~1.5 pt.
    tolerance = max(2, int(round(1.5 * px)))
    best = (0, -1)
    run_start: int | None = None
    blocked_run = 0
    last_clear = -1
    for idx, value in enumerate(blocked):
        if not value:
            if run_start is None:
                run_start = idx
            last_clear = idx
            blocked_run = 0
            continue
        blocked_run += 1
        if run_start is not None and blocked_run > tolerance:
            if last_clear - run_start > best[1] - best[0]:
                best = (run_start, last_clear)
            run_start = None
    if run_start is not None and last_clear - run_start > best[1] - best[0]:
        best = (run_start, last_clear)
    if best[1] <= best[0]:
        return None
    # The rule itself must also be thin underneath (text has descenders and
    # body below its top rows; a rule is followed by paper).
    below_top = int(y_bottom + 1.5 * px)
    below_bottom = int(y_bottom + 4.0 * px)
    sx0, sx1 = x0 + best[0], x0 + best[1]
    below = dark[below_top:below_bottom, sx0:sx1 + 1]
    if below.size and float(below.mean()) > 0.35:
        return None
    return (sx0, sx1)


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

    # Group by each block's *own* pitch: a graph grid (5 pt) elsewhere on the
    # page must not shrink the allowed gap between real answer lines (25 pt).
    raw_groups: list[list[AnswerLine]] = [[ordered[0]]]
    for curr in ordered[1:]:
        group = raw_groups[-1]
        prev = group[-1]
        dy = curr.y - prev.y
        if len(group) >= 2:
            own = group[-1].y - group[-2].y
            fits = abs(dy - own) <= max(2.0, 0.4 * own)
        else:
            fits = 4.0 <= dy <= max(max_gap, 45.0)
        if curr.page == prev.page and dy >= 4.0 and fits and _similar_x_extent(prev, curr):
            group.append(curr)
        else:
            raw_groups.append([curr])
    # Dense evenly spaced rules (graph paper / plot grids) are not answer lines.
    raw_groups = [
        g for g in raw_groups
        if not (len(g) >= 6 and (g[-1].y - g[0].y) / (len(g) - 1) < 9.0)
    ]
    if not raw_groups:
        return []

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


def _span_is_watermark(span: dict) -> bool:
    """Pale or translucent text (site watermarks) is not printed question text.

    Such stamps often run straight across an answer line; counting them as
    text made the underline filter throw the line away.
    """
    color = int(span.get("color", 0) or 0)
    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
    if 0.299 * r + 0.587 * g + 0.114 * b > 150:
        return True
    return float(span.get("alpha", 255) or 255) < 160


def _extract_non_line_text_boxes(
    page: pymupdf.Page,
) -> tuple[list[tuple[float, float, float, float]], bool]:
    """Return (non-line text span bboxes, has_large_image_block)."""
    boxes: list[tuple[float, float, float, float]] = []
    has_image = False
    try:
        # TEXTFLAGS_TEXT skips decoding image blocks (slow on scanned pages).
        text_dict = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    except Exception:
        return boxes, False
    try:
        for info in page.get_image_info():
            bbox = info.get("bbox")
            if bbox and (bbox[2] - bbox[0]) > 100 and (bbox[3] - bbox[1]) > 20:
                has_image = True
                break
    except Exception:
        pass

    for block in text_dict.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                if _span_is_handwriting(span) or _span_is_watermark(span):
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

def snap_line(
    lines: list[dict],
    x: float,
    y: float,
    x_margin: float = 10.0,
) -> dict | None:
    """Choose the answer line a click in Write mode refers to.

    People click in the writing space *above* a line (where the letters go)
    as often as on the line itself, so a line below the click is accepted up
    to about one line pitch away, while a line above the click only counts
    when the click is just under it.
    """
    best: dict | None = None
    best_cost = float("inf")
    for line in lines:
        x0 = float(line["x0"])
        x1 = float(line["x1"])
        if x < x0 - x_margin or x > x1 + x_margin:
            continue
        line_y = float(line["y"])
        pitch = float(line.get("pitch", 0) or 0) or _DEFAULT_PITCH
        if line_y >= y:
            distance = line_y - y
            if distance > max(18.0, min(40.0, pitch * 1.05)):
                continue
            cost = distance
        else:
            distance = y - line_y
            if distance > 7.0:
                continue
            cost = distance * 2.5
        if cost < best_cost:
            best = line
            best_cost = cost
    return best
