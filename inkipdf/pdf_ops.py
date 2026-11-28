"""Worker-side application of editing operations to a PyMuPDF document."""

from __future__ import annotations

import hashlib
import math
import random
import re
from pathlib import Path
from typing import Any, Iterable

import pymupdf


def rgb01(color: Iterable[int]) -> tuple[float, float, float]:
    values = list(color)[:3]
    return tuple(max(0.0, min(1.0, value / 255.0)) for value in values)  # type: ignore[return-value]


def _rect_unrotated(page: pymupdf.Page, box: tuple[float, float, float, float]) -> pymupdf.Rect:
    rect = pymupdf.Rect(box)
    if page.rotation:
        rect = (rect * page.derotation_matrix).normalize()
    return rect


def _point_unrotated(page: pymupdf.Page, point: tuple[float, float]) -> pymupdf.Point:
    pt = pymupdf.Point(point)
    if page.rotation:
        pt = pt * page.derotation_matrix
    return pt


def _quad_unrotated(page: pymupdf.Page, box: tuple[float, float, float, float]) -> pymupdf.Quad:
    x0, y0, x1, y1 = box
    points = [
        pymupdf.Point(x0, y0),
        pymupdf.Point(x1, y0),
        pymupdf.Point(x0, y1),
        pymupdf.Point(x1, y1),
    ]
    if page.rotation:
        points = [pt * page.derotation_matrix for pt in points]
    return pymupdf.Quad(points[0], points[1], points[2], points[3])


_FONT_CACHE: dict[tuple[str | None, str], "pymupdf.Font"] = {}


def _font_for(fontfile: str | None, fontname: str = "helv") -> "pymupdf.Font":
    """Load a font once and reuse it.

    ``pymupdf.Font(fontfile=...)`` parses the TTF every call; the old per-char
    realism path did that hundreds of times per written line, which made every
    commit, rebuild and page render slower the more text a document had.
    """
    key = (fontfile, fontname)
    font = _FONT_CACHE.get(key)
    if font is not None:
        return font
    font = None
    if fontfile:
        try:
            font = pymupdf.Font(fontfile=fontfile)
        except Exception:
            font = None
    if font is None:
        try:
            font = pymupdf.Font(fontname=fontname)
        except Exception:
            font = pymupdf.Font(fontname="helv")
    _FONT_CACHE[key] = font
    return font


_WRAPPED_PAGES: dict[int, tuple[Any, set[int]]] = {}


def _ensure_wrapped(page: pymupdf.Page) -> None:
    """Wrap existing page content stream in q/Q so dangling CTM transforms do not shrink/flip new text.

    ``wrap_contents``/``is_wrapped`` re-parse the whole page content stream on
    every call (~24 ms and growing with the page).  Wrap once per page per
    document (keyed by page xref so inserts/deletes never shift indices) and
    remember it; replaying a long session must not pay that again.
    """
    try:
        doc = page.parent
        key = id(doc)
        entry = _WRAPPED_PAGES.get(key)
        if entry is None or entry[0] is not doc:
            if len(_WRAPPED_PAGES) > 8:
                for stale in list(_WRAPPED_PAGES):
                    try:
                        if _WRAPPED_PAGES[stale][0].is_closed:
                            del _WRAPPED_PAGES[stale]
                    except Exception:
                        del _WRAPPED_PAGES[stale]
            entry = (doc, set())
            _WRAPPED_PAGES[key] = entry
        page_key = page.xref if getattr(page, "xref", 0) > 0 else page.number
        if page_key in entry[1]:
            return
        page.wrap_contents()
        entry[1].add(page_key)
    except Exception:
        try:
            if not page.is_wrapped:
                page.wrap_contents()
        except Exception:
            pass


def _rotated_font_args(
    fontfile: str | None,
    fontname: str,
    bold: bool = False,
    italic: bool = False,
) -> tuple[str, str | None]:
    """Return ``(fontname, fontfile)`` safe for ``page.insert_text``."""
    if fontfile and Path(fontfile).is_file():
        tag = hashlib.sha1(fontfile.encode("utf-8", errors="ignore")).hexdigest()[:8]
        return f"InkF_{tag}", fontfile
    low = (fontname or "").lower()
    if any(k in low for k in ("courier", "mono", "consol")):
        base = "cobi" if (bold and italic) else ("cobo" if bold else ("coit" if italic else "cour"))
    elif any(k in low for k in ("times", "serif", "georgia", "garamond")):
        base = "tibi" if (bold and italic) else ("tibo" if bold else ("tiit" if italic else "tiro"))
    else:
        base = "hebi" if (bold and italic) else ("hebo" if bold else ("heit" if italic else "helv"))
    return base, None


def insert_line_text(
    page: pymupdf.Page,
    text: str,
    origin: tuple[float, float],
    fontfile: str | None,
    fontname: str,
    size: float,
    color: tuple[int, int, int],
    opacity: float = 1.0,
    rotate: int = 0,
    char_spacing: float = 0.0,
    hscale: float = 1.0,
    bold: bool = False,
    italic: bool = False,
) -> None:
    """Write one line of real, selectable text with an embedded font."""
    if not text:
        return
    _ensure_wrapped(page)
    color01 = rgb01(color)
    render_mode = 2 if bold else 0
    if rotate or page.rotation:
        # TextWriter cannot rotate glyphs.  insert_text with rotate keeps the
        # line upright as seen on a rotated page and still embeds fontfile.
        angle = (rotate or page.rotation) % 360
        fname, ffile = _rotated_font_args(fontfile, fontname, bold=bold, italic=italic)
        if char_spacing or hscale != 1.0:
            font = _font_for(ffile, fname)
            cx, cy = float(origin[0]), float(origin[1])
            for char in text:
                point = _point_unrotated(page, (cx, cy))
                page.insert_text(
                    point,
                    char,
                    fontsize=size,
                    fontname=fname,
                    fontfile=ffile,
                    color=color01,
                    rotate=angle,
                    render_mode=render_mode,
                )
                cx += font.text_length(char, fontsize=size) * hscale + char_spacing
        else:
            point = _point_unrotated(page, origin)
            page.insert_text(
                point,
                text,
                fontsize=size,
                fontname=fname,
                fontfile=ffile,
                color=color01,
                rotate=angle,
                render_mode=render_mode,
            )
        return
    font = _font_for(fontfile, fontname)
    writer = pymupdf.TextWriter(page.rect)
    if char_spacing or hscale != 1.0:
        x, y = origin
        for char in text:
            writer.append((x, y), char, font=font, fontsize=size)
            width = font.text_length(char, fontsize=size)
            x += width * hscale + char_spacing
    else:
        writer.append(origin, text, font=font, fontsize=size)
    morph = None
    if italic and fontfile:
        slant = 0.22
        morph = (pymupdf.Point(float(origin[0]), float(origin[1])), pymupdf.Matrix(1, 0, slant, 1, 0, 0))
    writer.write_text(page, color=color01, opacity=opacity, morph=morph, render_mode=render_mode)


def _hex_rgb01(hex_color: str) -> tuple[float, float, float] | None:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return None
    try:
        return (
            int(cleaned[0:2], 16) / 255.0,
            int(cleaned[2:4], 16) / 255.0,
            int(cleaned[4:6], 16) / 255.0,
        )
    except ValueError:
        return None


def _draw_write_decorations(
    page: pymupdf.Page,
    font: pymupdf.Font,
    lines: list[dict[str, Any]],
    color01: tuple[float, float, float],
    opacity: float,
    *,
    underline: bool = False,
    strikeout: bool = False,
    highlight_rgb: tuple[float, float, float] | None = None,
    highlight_alpha: float = 0.55,
    before_text: bool = True,
) -> None:
    for line in lines:
        text = str(line.get("text", ""))
        if not text:
            continue
        size = float(line.get("size", 12.0))
        x = float(line["x"])
        y = float(line["y"])
        width = font.text_length(text, fontsize=size)
        if before_text and highlight_rgb is not None:
            rect = _rect_unrotated(
                page,
                (x - 2.0, y - size * 0.88, x + width + 2.0, y + size * 0.27),
            )
            page.draw_rect(
                rect,
                color=None,
                fill=highlight_rgb,
                fill_opacity=highlight_alpha,
            )
        if not before_text:
            stroke_w = max(0.75, size * 0.065)
            if underline:
                uy = y + size * 0.14
                p1 = _point_unrotated(page, (x, uy))
                p2 = _point_unrotated(page, (x + width, uy))
                page.draw_line(p1, p2, color=color01, width=stroke_w, stroke_opacity=opacity)
            if strikeout:
                sy = y - size * 0.30
                p1 = _point_unrotated(page, (x, sy))
                p2 = _point_unrotated(page, (x + width, sy))
                page.draw_line(p1, p2, color=color01, width=stroke_w, stroke_opacity=opacity)


def _write_lines(
    page: pymupdf.Page,
    lines: list[dict[str, Any]],
    data: dict[str, Any],
    *,
    rotate_override: int | None = None,
) -> None:
    if not lines:
        return
    _ensure_wrapped(page)
    fontfile = data.get("fontfile")
    fontname = str(data.get("fontname", "Caveat"))
    color = tuple(data.get("color", (0, 0, 0)))
    color01 = rgb01(color)
    opacity = float(data.get("opacity", 1.0))
    realism = bool(data.get("realism", False))
    bold = bool(data.get("bold", False))
    italic = bool(data.get("italic", False))
    underline = bool(data.get("underline", False))
    strikeout = bool(data.get("strikeout", False))
    hl_hex = str(data.get("highlight") or "")
    hl_rgb = _hex_rgb01(hl_hex) if hl_hex else None
    hl_alpha = 1.0 if hl_hex.lower() == "#ffffff" else 0.55
    rotate = int(data.get("rotation", 0)) if rotate_override is None else rotate_override
    rng = random.Random(int(data.get("seed", 0)) or None)
    font = _font_for(fontfile, fontname)
    render_mode = 2 if bold else 0

    if hl_rgb is not None:
        _draw_write_decorations(
            page, font, lines, color01, opacity,
            highlight_rgb=hl_rgb, highlight_alpha=hl_alpha, before_text=True,
        )

    if rotate or page.rotation:
        # TextWriter cannot rotate glyphs.  Advance x explicitly per word/chunk
        # so realism jitter never stacks characters on top of each other.
        for line in lines:
            text = str(line.get("text", ""))
            if not text:
                continue
            size = float(line.get("size", 12.0))
            cx = float(line["x"])
            cy = float(line["y"])
            jittered_color = tuple(
                max(0, min(255, int(c + rng.uniform(-6, 6)))) for c in color
            ) if realism else color
            if not realism:
                insert_line_text(
                    page, text, (cx, cy), fontfile, fontname, size,
                    jittered_color, opacity, rotate, bold=bold, italic=italic,
                )
                continue
            for token in re.split(r"(\s+)", text):
                if not token:
                    continue
                if token.isspace():
                    cx += font.text_length(token, fontsize=size)
                    continue
                fs = size * (1.0 + rng.uniform(-0.02, 0.02))
                px = cx + rng.uniform(-0.35, 0.35)
                py = cy + rng.uniform(-0.55, 0.55)
                insert_line_text(
                    page, token, (px, py), fontfile, fontname, fs,
                    jittered_color, opacity, rotate, bold=bold, italic=italic,
                )
                cx += font.text_length(token, fontsize=fs) + rng.uniform(-0.25, 0.25)
    else:
        # One TextWriter for the whole operation: a single embedded font and a
        # single text object instead of one per character.
        slant = 0.22 if italic else 0.0
        non_empty = [line for line in lines if str(line.get("text", ""))]
        if non_empty:
            y0 = float(non_empty[0]["y"])
            writer = pymupdf.TextWriter(page.rect)
            for line in non_empty:
                text = str(line.get("text", ""))
                size = float(line.get("size", 12.0))
                x = float(line["x"])
                y = float(line["y"])
                x_shift = -slant * (y0 - y) if slant else 0.0
                if not realism:
                    writer.append((x + x_shift, y), text, font=font, fontsize=size)
                    continue
                for token in re.split(r"(\s+)", text):
                    if not token:
                        continue
                    if token.isspace():
                        x += font.text_length(token, fontsize=size)
                        continue
                    fs = size * (1.0 + rng.uniform(-0.02, 0.02))
                    px = x + rng.uniform(-0.35, 0.35) + x_shift
                    py = y + rng.uniform(-0.55, 0.55)
                    writer.append((px, py), token, font=font, fontsize=fs)
                    x += font.text_length(token, fontsize=fs) + rng.uniform(-0.25, 0.25)
            morph = (pymupdf.Point(0.0, y0), pymupdf.Matrix(1, 0, slant, 1, 0, 0)) if slant else None
            writer.write_text(
                page,
                color=color01,
                opacity=opacity,
                morph=morph,
                render_mode=render_mode,
            )

    if underline or strikeout:
        _draw_write_decorations(
            page, font, lines, color01, opacity,
            underline=underline, strikeout=strikeout, before_text=False,
        )


def apply_write(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    data = op["data"]
    page = doc[op["page"]]
    lines = data.get("lines", [])
    _write_lines(page, lines, data)


def apply_edit(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    data = op["data"]
    page = doc[op["page"]]
    _ensure_wrapped(page)
    raw_bbox = tuple(float(v) for v in data["bbox"])
    box = _rect_unrotated(page, raw_bbox)
    background = tuple(data.get("background", (255, 255, 255)))
    page.add_redact_annot(box, fill=rgb01(background))
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )
    new_text = str(data.get("new_text", ""))
    if not new_text:
        return
    size = float(data.get("size", 11))
    fontfile = data.get("fontfile")
    # Measure available horizontal width in display coordinates so 90/270-deg
    # rotated pages use line length rather than line height.
    available = max(1.0, abs(raw_bbox[2] - raw_bbox[0]))
    base_width = glyph_width(new_text, fontfile, size)
    spacing = float(data.get("char_spacing", 0.0))
    if base_width > available:
        # Compress spacing first (up to -6% of the font size), then squeeze
        # horizontally (up to -8%), and only then accept slight overflow.
        spacing = max(-0.06 * size, (available - base_width) / max(1, len(new_text)))
    width_after = base_width + spacing * max(0, len(new_text) - 1)
    hscale = 1.0
    if width_after > available:
        hscale = max(0.92, available / max(1.0, width_after))
    insert_line_text(
        page,
        new_text,
        tuple(data["origin"]),
        fontfile,
        str(data.get("fontname", "helv")),
        size,
        tuple(data.get("color", (0, 0, 0))),
        1.0,
        int(data.get("rotation", 0)),
        spacing,
        hscale,
        bold=bool(data.get("bold", False)),
        italic=bool(data.get("italic", False)),
    )


def _style_annot(
    annot: pymupdf.Annot,
    data: dict[str, Any],
    default_color: tuple[int, int, int] = (255, 220, 0),
) -> None:
    subtype = str(data.get("subtype", ""))
    color = tuple(data.get("color", default_color))
    if subtype == "FreeText":
        # add_freetext_annot already applied text_color and fill_color;
        # calling set_colors here would clobber the background fill!
        pass
    elif subtype in {"Rect", "Ellipse"}:
        # Outlined shapes should stay hollow unless an explicit fill color is requested.
        fill_raw = data.get("fill")
        try:
            if fill_raw is not None:
                annot.set_colors(stroke=rgb01(color), fill=rgb01(fill_raw))
            else:
                annot.set_colors(stroke=rgb01(color))
        except Exception:
            pass
    elif subtype in {"Line", "Ink"}:
        try:
            annot.set_colors(stroke=rgb01(color))
        except Exception:
            pass
    elif subtype != "Stamp":
        try:
            annot.set_colors(stroke=rgb01(color), fill=rgb01(color))
        except Exception:
            try:
                annot.set_colors(stroke=rgb01(color))
            except Exception:
                pass
    opacity = float(data.get("opacity", 0.4 if subtype == "Highlight" else 1.0))
    try:
        annot.set_opacity(max(0.05, min(1.0, opacity)))
    except Exception:
        pass
    content = str(data.get("content", "") or "")
    title = str(data.get("title", "InkPDF") or "InkPDF")
    try:
        annot.set_info(content=content, title=title)
    except Exception:
        pass
    if "width" in data and subtype not in {"FreeText", "Stamp", "Text"}:
        try:
            annot.set_border(width=float(data["width"]))
        except Exception:
            pass
    try:
        annot.update()
    except Exception:
        pass


def apply_annot(
    doc: pymupdf.Document,
    op: dict[str, Any],
    annot_map: dict[str, list[int]],
) -> None:
    data = op["data"]
    page = doc[op["page"]]
    subtype = str(data.get("subtype", "Highlight"))
    annots: list[pymupdf.Annot] = []
    if subtype in {"Highlight", "Underline", "StrikeOut", "Squiggly"}:
        quads = [_quad_unrotated(page, tuple(q)) for q in data.get("quads", [])]
        if not quads:
            rect = _rect_unrotated(page, tuple(data.get("rect", (0, 0, 0, 0))))
            quads = [pymupdf.Quad(rect)]
        if subtype == "Highlight":
            annot = page.add_highlight_annot(quads=quads)
        elif subtype == "Underline":
            annot = page.add_underline_annot(quads=quads)
        elif subtype == "StrikeOut":
            annot = page.add_strikeout_annot(quads=quads)
        else:
            annot = page.add_squiggly_annot(quads=quads)
        annots.append(annot)
    elif subtype == "Text":
        point = _point_unrotated(page, tuple(data.get("point", (0, 0))))
        annots.append(page.add_text_annot(point, str(data.get("content", ""))))
    elif subtype == "FreeText":
        rect = _rect_unrotated(page, tuple(data["rect"]))
        annot = page.add_freetext_annot(
            rect,
            str(data.get("content", "")),
            fontsize=float(data.get("fontsize", 11)),
            text_color=rgb01(tuple(data.get("color", (0, 0, 0)))),
            fill_color=rgb01(tuple(data.get("background", (255, 255, 255)))),
        )
        annots.append(annot)
    elif subtype == "Ink":
        strokes = []
        for stroke in data.get("strokes", []):
            points = []
            for pt in stroke:
                point = _point_unrotated(page, tuple(pt))
                points.append((point.x, point.y))
            if points:
                strokes.append(points)
        if strokes:
            annot = page.add_ink_annot(strokes)
            annot.set_border(width=float(data.get("width", 1.5)))
            annots.append(annot)
    elif subtype == "Line":
        p1 = _point_unrotated(page, tuple(data["p1"]))
        p2 = _point_unrotated(page, tuple(data["p2"]))
        annot = page.add_line_annot(p1, p2)
        try:
            if data.get("arrow"):
                annot.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE,
                                    pymupdf.PDF_ANNOT_LE_OPEN_ARROW)
            else:
                annot.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE,
                                    pymupdf.PDF_ANNOT_LE_NONE)
        except Exception:
            pass
        annots.append(annot)
    elif subtype == "Rect":
        annots.append(page.add_rect_annot(_rect_unrotated(page, tuple(data["rect"]))))
    elif subtype == "Ellipse":
        annots.append(page.add_circle_annot(_rect_unrotated(page, tuple(data["rect"]))))
    elif subtype == "Stamp":
        annots.append(
            page.add_stamp_annot(
                _rect_unrotated(page, tuple(data["rect"])),
                stamp=int(data.get("stamp", 0)),
            )
        )
    if not annots:
        return
    for annot in annots:
        _style_annot(annot, data)
    annot_map[op["id"]] = [annot.xref for annot in annots if annot and annot.xref]


def apply_modify(
    doc: pymupdf.Document,
    op: dict[str, Any],
    annot_map: dict[str, list[int]],
) -> None:
    target = str(op["data"].get("target", ""))
    page = doc[op["page"]]
    for xref in annot_map.get(target, []):
        try:
            page.delete_annot(page.load_annot(xref))
        except Exception:
            pass
    annot_map.pop(target, None)
    apply_annot(doc, op, annot_map)
    annots = annot_map.pop(op["id"], [])
    if annots:
        annot_map[target] = annots


def apply_delete(
    doc: pymupdf.Document,
    op: dict[str, Any],
    annot_map: dict[str, list[int]],
) -> None:
    target = str(op["data"].get("target", ""))
    page = doc[op["page"]]
    for xref in annot_map.get(target, []):
        try:
            page.delete_annot(page.load_annot(xref))
        except Exception:
            pass
    annot_map.pop(target, None)


def apply_ocr(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    page = doc[op["page"]]
    _ensure_wrapped(page)
    for item in op["data"].get("items", []):
        try:
            page.insert_text(
                (float(item["x"]), float(item["y"])),
                str(item["text"]),
                fontsize=float(item.get("size", 8)),
                fontname="helv",
                render_mode=3,
            )
        except Exception:
            pass


def apply_form(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    page = doc[op["page"]]
    values = op["data"].get("values", {})
    for widget in page.widgets() or []:
        if widget.field_name in values:
            try:
                widget.field_value = values[widget.field_name]
                widget.update()
            except Exception:
                pass


def apply_operation(
    doc: pymupdf.Document,
    op: dict[str, Any],
    annot_map: dict[str, list[int]],
) -> None:
    kind = op.get("kind")
    if kind in {"write", "rewrite"}:
        apply_write(doc, op)
    elif kind == "edit_text":
        apply_edit(doc, op)
    elif kind == "form":
        apply_form(doc, op)
    elif kind == "ocr":
        apply_ocr(doc, op)
    elif kind == "annot":
        apply_annot(doc, op, annot_map)
    elif kind == "modify_annot":
        apply_modify(doc, op, annot_map)
    elif kind == "delete_annot":
        apply_delete(doc, op, annot_map)
    elif kind == "page_insert":
        insert_pages(doc, op)
    elif kind == "page_delete":
        delete_pages(doc, op)
    elif kind == "page_rotate":
        rotate_pages(doc, op)


# -- page structure ------------------------------------------------------

_MM = 72.0 / 25.4


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _grid_color(grid: dict[str, Any]) -> tuple[float, float, float]:
    raw = grid.get("color") or (138, 143, 152)
    return rgb01(tuple(int(value) for value in list(raw)[:3]))


def _draw_grid(page: pymupdf.Page, grid: dict[str, Any]) -> None:
    """Paint notebook rules/patterns onto a freshly inserted page."""
    if not grid:
        return
    pattern = str(grid.get("pattern", "blank"))
    width = float(page.rect.width)
    height = float(page.rect.height)
    spacing = _clamp(float(grid.get("spacing_mm", 5.0)), 1.5, 50.0) * _MM
    margin = _clamp(float(grid.get("margin_mm", 10.0)), 0.0, min(width, height) / 3.0) * _MM
    color = _grid_color(grid)
    line_width = _clamp(float(grid.get("line_width", 0.5)), 0.1, 3.0)
    left, right = margin, width - margin
    top, bottom = margin, height - margin

    if bool(grid.get("header")):
        title = str(grid.get("title") or "").strip()
        row = margin
        if title:
            try:
                page.insert_textbox(
                    pymupdf.Rect(left, row, right, row + 26.0),
                    title,
                    fontsize=12.0,
                    fontname="hebo",
                    color=(0.18, 0.18, 0.2),
                    align=1,
                )
            except Exception:
                pass
            row += 24.0
        if bool(grid.get("name_date")):
            try:
                page.insert_text(
                    (left, row + 10.0),
                    "Name: ______________________    Date: ______________",
                    fontsize=9.0,
                    fontname="helv",
                    color=(0.42, 0.42, 0.45),
                )
            except Exception:
                pass
            row += 20.0
        top = row + 4.0

    minor_color = tuple(channel + (1.0 - channel) * 0.55 for channel in color)
    shape = page.new_shape()

    def hline(y: float) -> None:
        shape.draw_line((left, y), (right, y))

    def vline(x: float) -> None:
        shape.draw_line((x, top), (x, bottom))

    if pattern == "lined":
        y = top + spacing
        while y <= bottom + 0.1:
            hline(y)
            y += spacing
        shape.finish(color=color, width=line_width)
    elif pattern == "squared":
        y = top
        while y <= bottom + 0.1:
            hline(y)
            y += spacing
        x = left
        while x <= right + 0.1:
            vline(x)
            x += spacing
        shape.finish(color=color, width=line_width)
    elif pattern == "dotted":
        # Batched dashed rules draw thousands of tiny dots in milliseconds;
        # one draw_circle per dot took ~40 seconds on an A4 page.
        y = top
        while y <= bottom + 0.1:
            hline(y)
            y += spacing
        x = left
        while x <= right + 0.1:
            vline(x)
            x += spacing
        shape.finish(
            color=color,
            width=max(0.7, line_width),
            dashes="[0.35 2.4] 0",
            lineCap=1,
        )
    elif pattern == "graph":
        minor = spacing / 5.0
        y = top
        while y <= bottom + 0.1:
            hline(y)
            y += minor
        x = left
        while x <= right + 0.1:
            vline(x)
            x += minor
        shape.finish(color=minor_color, width=line_width * 0.45)
        y = top
        while y <= bottom + 0.1:
            hline(y)
            y += spacing
        x = left
        while x <= right + 0.1:
            vline(x)
            x += spacing
        shape.finish(color=color, width=line_width)
    elif pattern == "staff":
        stave_gap = _clamp(spacing, 2.0 * _MM, 40.0 * _MM)
        y = top
        while y + 4.0 * 2.0 * _MM <= bottom + 0.1:
            for staff_line in range(5):
                hline(y + staff_line * 2.0 * _MM)
            y += stave_gap
        shape.finish(color=color, width=line_width)
    else:
        shape = None
    if shape is not None:
        shape.commit()



def insert_pages(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    data = op.get("data") or {}
    count = int(_clamp(int(data.get("count", 1)), 1, 20))
    width = _clamp(float(data.get("width", 595.0)), 36.0, 14400.0)
    height = _clamp(float(data.get("height", 842.0)), 36.0, 14400.0)
    index = max(0, min(int(op.get("page", doc.page_count)), doc.page_count))
    grid = dict(data.get("grid") or {})
    for offset in range(count):
        page = doc.new_page(pno=index + offset, width=width, height=height)
        _draw_grid(page, grid)


def delete_pages(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    data = op.get("data") or {}
    indices = sorted(
        {
            int(page)
            for page in data.get("pages", [])
            if 0 <= int(page) < doc.page_count
        },
        reverse=True,
    )
    if not indices or len(indices) >= doc.page_count:
        return
    for index in indices:
        doc.delete_page(index)


def rotate_pages(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    data = op.get("data") or {}
    angle = int(data.get("angle", 90))
    for raw in data.get("pages", []):
        index = int(raw)
        if 0 <= index < doc.page_count:
            page = doc[index]
            page.set_rotation((page.rotation + angle) % 360)


def grid_page_map(ops: list[dict[str, Any]], base_page_count: int) -> dict[int, str]:
    """Final page index -> grid pattern for pages created by page_insert ops."""
    pages: list[str | None] = [None] * max(0, base_page_count)
    for op in ops:
        kind = op.get("kind")
        data = op.get("data") or {}
        if kind == "page_insert":
            index = max(0, min(int(op.get("page", len(pages))), len(pages)))
            count = max(1, min(20, int(data.get("count", 1))))
            pattern = str((data.get("grid") or {}).get("pattern", "blank"))
            pages[index:index] = [pattern] * count
        elif kind == "page_delete":
            deleted = sorted(
                {
                    int(page)
                    for page in data.get("pages", [])
                    if 0 <= int(page) < len(pages)
                },
                reverse=True,
            )
            if len(deleted) >= len(pages):
                continue
            for index in deleted:
                del pages[index]
    return {index: pattern for index, pattern in enumerate(pages) if pattern}


def write_page_map(ops: list[dict[str, Any]]) -> dict[str, int | None]:
    """Effective write/rewrite op id -> final page index."""
    from .session.ops import current_page_map

    mapping = current_page_map(ops)
    return {
        str(op.get("id", "")): mapping.get(str(op.get("id", "")))
        for op in ops
        if op.get("kind") in {"write", "rewrite"}
    }


def sanitize_toc(doc: pymupdf.Document) -> None:
    """Drop outline entries whose target page was deleted, and normalize levels."""
    try:
        toc = doc.get_toc(simple=True) or []
    except Exception:
        return
    clean: list[list[Any]] = []
    changed = False
    last_level = 0
    for entry in toc:
        if len(entry) < 3:
            changed = True
            continue
        level, title, page = int(entry[0]), str(entry[1]), int(entry[2])
        if page < 1 or page > doc.page_count:
            changed = True
            continue
        level = max(1, min(level, last_level + 1))
        if level != int(entry[0]):
            changed = True
        clean.append([level, title, page])
        last_level = level
    if not changed and len(clean) == len(toc):
        return
    try:
        doc.set_toc(clean)
    except Exception:
        pass



_ANSWER_ANNOT_SUBTYPES = {
    "Ink",
    "FreeText",
    "Text",
    "Line",
    "Rect",
    "Ellipse",
    "Stamp",
}
_ANSWER_KINDS = {
    "write",
    "rewrite",
    "annot",
    "modify_annot",
    "delete_annot",
}


def export_answers_to(
    out: pymupdf.Document,
    ops: list[dict[str, Any]],
) -> int:
    """Render typed answers and ink/notes/shapes into a blank answer copy.

    Only user-created content is exported.  Page edits are already reflected in
    the blank page structure, so each op's creation-time page is translated to
    its final page before it is applied.  Text-markup annotations (highlights,
    underlines, ...) are skipped: on a blank page they would appear as floating
    colour blocks with no text underneath.  Returns the number of exported
    items so the caller can tell the user when there was nothing to export.
    """
    from .session.ops import current_page_map

    page_map = current_page_map(ops)
    annot_map: dict[str, list[int]] = {}
    exported = 0
    for op in ops:
        kind = str(op.get("kind", ""))
        if kind not in _ANSWER_KINDS:
            continue
        raw_page = page_map.get(str(op.get("id", "")))
        if raw_page is None or not (0 <= int(raw_page) < out.page_count):
            continue
        index = int(raw_page)
        data = op.get("data") or {}
        targeted = {**op, "page": index}
        if kind in {"write", "rewrite"}:
            lines = [line for line in data.get("lines", []) if str(line.get("text", ""))]
            if lines:
                _write_lines(out[index], lines, data, rotate_override=0)
                exported += len(lines)
        elif kind == "annot":
            if str(data.get("subtype", "Highlight")) in _ANSWER_ANNOT_SUBTYPES:
                apply_annot(out, targeted, annot_map)
                exported += 1
        elif kind == "modify_annot":
            if str(data.get("subtype", "")) in _ANSWER_ANNOT_SUBTYPES:
                apply_modify(out, targeted, annot_map)
                exported += 1
        elif kind == "delete_annot":
            target = str(data.get("target", ""))
            if target in annot_map:
                exported = max(0, exported - 1)
            apply_delete(out, targeted, annot_map)
    return exported


def glyph_width(text: str, fontfile: str | None, size: float) -> float:
    font = _font_for(fontfile)
    return math.fsum(font.text_length(ch, fontsize=size) for ch in text)
