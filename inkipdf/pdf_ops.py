"""Worker-side application of editing operations to a PyMuPDF document."""

from __future__ import annotations

import math
import random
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


def _font_for(fontfile: str | None, fontname: str = "helv") -> pymupdf.Font:
    if fontfile:
        try:
            return pymupdf.Font(fontfile=fontfile)
        except Exception:
            pass
    try:
        return pymupdf.Font(fontname=fontname)
    except Exception:
        return pymupdf.Font(fontname="helv")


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
) -> None:
    """Write one line of real, selectable text with an embedded font."""
    if not text:
        return
    color01 = rgb01(color)
    if rotate or page.rotation:
        # TextWriter cannot rotate glyphs.  insert_text with rotate keeps the
        # line upright as seen on a rotated page and still embeds fontfile.
        angle = (rotate or page.rotation) % 360
        point = _point_unrotated(page, origin)
        page.insert_text(
            point,
            text,
            fontsize=size,
            fontname="InkPDFFont",
            fontfile=fontfile,
            color=color01,
            rotate=angle,
            render_mode=0,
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
    writer.write_text(page, color=color01, opacity=opacity)


def apply_write(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    data = op["data"]
    page = doc[op["page"]]
    fontfile = data.get("fontfile")
    fontname = data.get("fontname", "Caveat")
    color = tuple(data.get("color", (0, 0, 0)))
    opacity = float(data.get("opacity", 1.0))
    realism = bool(data.get("realism", False))
    rng = random.Random(int(data.get("seed", 0)) or None)
    for line in data.get("lines", []):
        text = str(line.get("text", ""))
        if not text:
            continue
        size = float(line.get("size", 12.0))
        x = float(line["x"])
        y = float(line["y"])
        if realism:
            # Deterministic per-glyph placement.  This runs in the worker at
            # commit time, so the same seed always produces the same page.
            jittered_color = tuple(
                max(0, min(255, int(c + rng.uniform(-6, 6)))) for c in color
            )
            for char in text:
                px = x + rng.uniform(-0.25, 0.25)
                py = y + rng.uniform(-0.4, 0.4)
                fs = size * (1.0 + rng.uniform(-0.015, 0.015))
                insert_line_text(
                    page, char, (px, py), fontfile, fontname, fs,
                    jittered_color, opacity, int(data.get("rotation", 0)),
                )
                font = _font_for(fontfile, fontname)
                x += font.text_length(char, fontsize=fs) + rng.uniform(-0.08, 0.08)
        else:
            insert_line_text(
                page, text, (x, y), fontfile, fontname, size,
                color, opacity, int(data.get("rotation", 0)),
            )


def apply_edit(doc: pymupdf.Document, op: dict[str, Any]) -> None:
    data = op["data"]
    page = doc[op["page"]]
    box = _rect_unrotated(page, tuple(data["bbox"]))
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
    available = max(1.0, box.width)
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
    )


def _style_annot(
    annot: pymupdf.Annot,
    data: dict[str, Any],
    default_color: tuple[int, int, int] = (255, 220, 0),
) -> None:
    color = tuple(data.get("color", default_color))
    try:
        annot.set_colors(stroke=rgb01(color), fill=rgb01(color))
    except Exception:
        try:
            annot.set_colors(stroke=rgb01(color))
        except Exception:
            pass
    opacity = float(data.get("opacity", 0.4 if data.get("subtype") == "Highlight" else 1.0))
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


def write_answer_text(
    out: pymupdf.Document,
    write_ops: list[dict[str, Any]],
) -> None:
    """Render only the handwritten answers into a new document."""
    for op in write_ops:
        data = op["data"]
        index = int(op["page"])
        if index >= out.page_count:
            continue
        page = out[index]
        for line in data.get("lines", []):
            text = str(line.get("text", ""))
            if not text:
                continue
            insert_line_text(
                page,
                text,
                (float(line["x"]), float(line["y"])),
                data.get("fontfile"),
                str(data.get("fontname", "helv")),
                float(line.get("size", 12)),
                tuple(data.get("color", (0, 0, 0))),
                float(data.get("opacity", 1.0)),
                0,
            )


def glyph_width(text: str, fontfile: str | None, size: float) -> float:
    font = _font_for(fontfile)
    return math.fsum(font.text_length(ch, fontsize=size) for ch in text)
