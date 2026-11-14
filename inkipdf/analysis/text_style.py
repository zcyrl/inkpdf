"""Text line and span style extraction and hit-testing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

import pymupdf

FLAG_SUPERSCRIPT = 1 << 0
FLAG_ITALIC = 1 << 1
FLAG_SERIF = 1 << 2
FLAG_MONO = 1 << 3
FLAG_BOLD = 1 << 4


@dataclass
class TextStyle:
    """Style and geometry metadata for a single text span."""

    text: str
    font: str
    size: float
    color: tuple[int, int, int]      # 0..255
    flags: int
    origin: tuple[float, float]
    bbox: tuple[float, float, float, float]
    ascender: float
    descender: float
    char_spacing: float
    block_no: int
    line_no: int
    span_no: int
    italic: bool
    bold: bool
    mono: bool
    serif: bool


@dataclass
class TextLineInfo:
    """A single line of text with all its styled spans and bounding box."""

    text: str
    bbox: tuple[float, float, float, float]
    spans: list[TextStyle]
    block_no: int
    line_no: int
    direction: tuple[float, float]


def srgb_to_rgb(color: int | Iterable[float] | None) -> tuple[int, int, int]:
    """Convert a PyMuPDF sRGB 24-bit integer (or float tuple) into 0..255 RGB."""
    if color is None:
        return (0, 0, 0)
    if isinstance(color, int):
        val = color & 0xFFFFFF
        return ((val >> 16) & 0xFF, (val >> 8) & 0xFF, val & 0xFF)
    vals = list(color)[:3]
    if len(vals) < 3:
        return (0, 0, 0)
    if all(isinstance(v, float) and 0.0 <= v <= 1.0 for v in vals):
        return (
            max(0, min(255, int(round(vals[0] * 255.0)))),
            max(0, min(255, int(round(vals[1] * 255.0)))),
            max(0, min(255, int(round(vals[2] * 255.0)))),
        )
    return (
        max(0, min(255, int(round(vals[0])))),
        max(0, min(255, int(round(vals[1])))),
        max(0, min(255, int(round(vals[2])))),
    )


def decode_flags(flags: int, font_name: str = "") -> tuple[bool, bool, bool, bool]:
    """Decode PyMuPDF span flags into (italic, bold, mono, serif)."""
    low = font_name.lower()
    italic = bool(flags & FLAG_ITALIC) or any(
        token in low for token in ("italic", "oblique", "slanted")
    )
    bold = bool(flags & FLAG_BOLD) or any(
        token in low for token in ("bold", "black", "heavy", "semibold", "demibold")
    )
    mono = bool(flags & FLAG_MONO) or any(
        token in low for token in ("mono", "courier", "consol", "fixed", "typewriter")
    )
    serif = bool(flags & FLAG_SERIF) or (
        not mono and any(token in low for token in ("serif", "times", "georgia", "garamond", "cambria"))
    )
    return italic, bold, mono, serif


def _display_rect(
    page: pymupdf.Page,
    raw_bbox: Any,
) -> tuple[float, float, float, float]:
    """Convert a span/line bbox into page display space (honoring page.rotation)."""
    rect = pymupdf.Rect(raw_bbox).normalize()
    if page.rotation:
        rect = (rect * page.rotation_matrix).normalize()
    return (float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1))


def _display_point(
    page: pymupdf.Page,
    raw_pt: Any,
) -> tuple[float, float]:
    """Convert a baseline origin point into page display space."""
    pt = pymupdf.Point(raw_pt)
    if page.rotation:
        pt = pt * page.rotation_matrix
    return (float(pt.x), float(pt.y))


def _display_direction(
    page: pymupdf.Page,
    raw_dir: Any,
) -> tuple[float, float]:
    """Convert a line direction cosine tuple into page display space."""
    if not raw_dir or len(raw_dir) < 2:
        return (1.0, 0.0)
    dx, dy = float(raw_dir[0]), float(raw_dir[1])
    if page.rotation:
        p0 = pymupdf.Point(0.0, 0.0) * page.rotation_matrix
        p1 = pymupdf.Point(dx, dy) * page.rotation_matrix
        dx, dy = float(p1.x - p0.x), float(p1.y - p0.y)
    return (dx, dy)


def extract_text_lines(page: pymupdf.Page) -> list[TextLineInfo]:
    """Extract all text lines and their styled spans from page.get_text('dict')."""
    try:
        data = page.get_text("dict")
    except Exception:
        return []

    lines_out: list[TextLineInfo] = []
    for block_idx, block in enumerate(data.get("blocks", [])):
        if block.get("type", 0) != 0:
            continue
        block_no = int(block.get("number", block_idx))
        for line_no, line in enumerate(block.get("lines", [])):
            spans_out: list[TextStyle] = []
            for span_no, span in enumerate(line.get("spans", [])):
                text = str(span.get("text", ""))
                if not text:
                    continue
                font_name = str(span.get("font", "Helvetica"))
                size = float(span.get("size", 11.0))
                color = srgb_to_rgb(span.get("color", 0))
                flags = int(span.get("flags", 0))
                italic, bold, mono, serif = decode_flags(flags, font_name)

                raw_bbox = span.get("bbox", (0.0, 0.0, 0.0, 0.0))
                bbox = _display_rect(page, raw_bbox)
                raw_origin = span.get("origin")
                if raw_origin is not None and len(raw_origin) >= 2:
                    origin = _display_point(page, raw_origin)
                else:
                    origin = (bbox[0], bbox[3])

                ascender = float(span.get("ascender", 0.8))
                descender = float(span.get("descender", -0.2))
                char_spacing = float(span.get("char_spacing", 0.0))

                spans_out.append(
                    TextStyle(
                        text=text,
                        font=font_name,
                        size=size,
                        color=color,
                        flags=flags,
                        origin=origin,
                        bbox=bbox,
                        ascender=ascender,
                        descender=descender,
                        char_spacing=char_spacing,
                        block_no=block_no,
                        line_no=line_no,
                        span_no=span_no,
                        italic=italic,
                        bold=bold,
                        mono=mono,
                        serif=serif,
                    )
                )

            if not spans_out:
                continue

            raw_line_bbox = line.get("bbox")
            if raw_line_bbox is not None and len(raw_line_bbox) >= 4:
                line_bbox = _display_rect(page, raw_line_bbox)
            else:
                line_bbox = (
                    min(s.bbox[0] for s in spans_out),
                    min(s.bbox[1] for s in spans_out),
                    max(s.bbox[2] for s in spans_out),
                    max(s.bbox[3] for s in spans_out),
                )

            direction = _display_direction(page, line.get("dir", (1.0, 0.0)))
            full_text = "".join(s.text for s in spans_out)
            lines_out.append(
                TextLineInfo(
                    text=full_text,
                    bbox=line_bbox,
                    spans=spans_out,
                    block_no=block_no,
                    line_no=line_no,
                    direction=direction,
                )
            )

    return lines_out


def _rect_distance(
    bbox: tuple[float, float, float, float],
    x: float,
    y: float,
) -> tuple[float, float]:
    """Return (outside_distance_sq, center_distance_sq) from (x, y) to bbox."""
    x0, y0, x1, y1 = bbox
    dx = 0.0 if x0 <= x <= x1 else min(abs(x - x0), abs(x - x1))
    dy = 0.0 if y0 <= y <= y1 else min(abs(y - y0), abs(y - y1))
    cx = 0.5 * (x0 + x1)
    cy = 0.5 * (y0 + y1)
    return (dx * dx + dy * dy, (x - cx) ** 2 + (y - cy) ** 2)


def line_at(
    lines: list[TextLineInfo],
    x: float,
    y: float,
    tol: float = 4.0,
) -> TextLineInfo | None:
    """Find the text line containing or nearest to (x, y) within tol points."""
    best: TextLineInfo | None = None
    best_score: tuple[float, float] | None = None
    for line in lines:
        x0, y0, x1, y1 = line.bbox
        if (x0 - tol) <= x <= (x1 + tol) and (y0 - tol) <= y <= (y1 + tol):
            score = _rect_distance(line.bbox, x, y)
            if best_score is None or score < best_score:
                best = line
                best_score = score
    return best


def style_at(
    lines: list[TextLineInfo],
    x: float,
    y: float,
    tol: float = 4.0,
) -> TextStyle | None:
    """Find the text span style containing or nearest to (x, y) within tol points."""
    best: TextStyle | None = None
    best_score: tuple[float, float] | None = None
    for line in lines:
        for span in line.spans:
            x0, y0, x1, y1 = span.bbox
            if (x0 - tol) <= x <= (x1 + tol) and (y0 - tol) <= y <= (y1 + tol):
                score = _rect_distance(span.bbox, x, y)
                if best_score is None or score < best_score:
                    best = span
                    best_score = score
    if best is not None:
        return best

    hit_line = line_at(lines, x, y, tol=tol)
    if hit_line is not None and hit_line.spans:
        return min(
            hit_line.spans,
            key=lambda s: _rect_distance(s.bbox, x, y),
        )
    return None
