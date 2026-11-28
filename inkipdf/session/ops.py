"""Serializable editing operations.

The PDF itself is never the source of truth for editing.  Every write run,
text replacement and annotation is an :class:`Operation`; the worker applies
the operations to a private copy of the original PDF.  Undo simply removes the
last operation and asks the worker to rebuild.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable


@dataclass
class Operation:
    kind: str
    page: int
    data: dict[str, Any]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "page": self.page,
            "created": self.created,
            "data": self.data,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Operation":
        return cls(
            kind=str(raw["kind"]),
            page=int(raw["page"]),
            data=dict(raw.get("data", {})),
            id=str(raw.get("id") or uuid.uuid4().hex),
            created=float(raw.get("created", time.time())),
        )


def write_op(
    page: int,
    lines: list[dict[str, Any]],
    fontfile: str,
    fontname: str,
    color: tuple[int, int, int],
    opacity: float,
    rotation: int,
    realism: bool = False,
    seed: int = 0,
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    strikeout: bool = False,
    highlight: str = "",
    align: str = "left",
    line_spacing: float = 1.0,
    source_text: str | None = None,
    box_x0: float | None = None,
    box_x1: float | None = None,
) -> Operation:
    data: dict[str, Any] = {
        "lines": lines,
        "fontfile": fontfile,
        "fontname": fontname,
        "color": list(color),
        "opacity": opacity,
        "rotation": rotation,
        "realism": realism,
        "seed": seed,
    }
    if bold:
        data["bold"] = True
    if italic:
        data["italic"] = True
    if underline:
        data["underline"] = True
    if strikeout:
        data["strikeout"] = True
    if highlight:
        data["highlight"] = highlight
    if align and align != "left":
        data["align"] = align
    if abs(float(line_spacing) - 1.0) > 1e-3:
        data["line_spacing"] = float(line_spacing)
    if source_text is not None:
        data["source_text"] = source_text
    if box_x0 is not None:
        data["box_x0"] = float(box_x0)
    if box_x1 is not None:
        data["box_x1"] = float(box_x1)
    return Operation("write", page, data)


def rewrite_op(
    target_id: str,
    page: int,
    lines: list[dict[str, Any]],
    fontfile: str,
    fontname: str,
    color: tuple[int, int, int],
    opacity: float,
    rotation: int,
    realism: bool = False,
    seed: int = 0,
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    strikeout: bool = False,
    highlight: str = "",
    align: str = "left",
    line_spacing: float = 1.0,
    source_text: str | None = None,
    box_x0: float | None = None,
    box_x1: float | None = None,
) -> Operation:
    op = write_op(
        page, lines, fontfile, fontname, color, opacity, rotation, realism, seed,
        bold=bold, italic=italic, underline=underline, strikeout=strikeout,
        highlight=highlight, align=align, line_spacing=line_spacing,
        source_text=source_text, box_x0=box_x0, box_x1=box_x1,
    )
    op.kind = "rewrite"
    op.data["target"] = target_id
    return op


def edit_op(
    page: int,
    old_text: str,
    new_text: str,
    bbox: tuple[float, float, float, float],
    origin: tuple[float, float],
    fontfile: str | None,
    fontname: str,
    size: float,
    color: tuple[int, int, int],
    background: tuple[int, int, int],
    rotation: int,
    bold: bool = False,
    italic: bool = False,
    char_spacing: float = 0.0,
) -> Operation:
    return Operation(
        "edit_text",
        page,
        {
            "old_text": old_text,
            "new_text": new_text,
            "bbox": list(bbox),
            "origin": list(origin),
            "fontfile": fontfile,
            "fontname": fontname,
            "size": size,
            "color": list(color),
            "background": list(background),
            "rotation": rotation,
            "bold": bold,
            "italic": italic,
            "char_spacing": char_spacing,
        },
    )


def form_op(page: int, values: dict[str, Any]) -> Operation:
    return Operation("form", page, {"values": values})


def annot_op(page: int, subtype: str, **data: Any) -> Operation:
    data["subtype"] = subtype
    return Operation("annot", page, data)


def annot_modify_op(page: int, target_id: str, **changes: Any) -> Operation:
    return Operation("modify_annot", page, {"target": target_id, **changes})


def annot_delete_op(page: int, target_id: str) -> Operation:
    return Operation("delete_annot", page, {"target": target_id})


def page_insert_op(
    index: int,
    count: int,
    width: float,
    height: float,
    grid: dict[str, Any],
) -> Operation:
    return Operation(
        "page_insert",
        index,
        {
            "count": count,
            "width": width,
            "height": height,
            "grid": dict(grid),
        },
    )


def page_delete_op(pages: list[int]) -> Operation:
    pages = sorted({int(page) for page in pages})
    return Operation("page_delete", pages[0] if pages else 0, {"pages": pages})


def current_page_map(ops: Iterable["Operation | dict[str, Any]"]) -> dict[str, int | None]:
    """Map every content op id to its page in the *current* page structure.

    Ops store creation-time page numbers so replay stays correct.  Page inserts
    and deletes later in the stack shift or remove those pages; the GUI needs the
    current numbers for display, hit-testing and new follow-up ops.
    """
    result: dict[str, int | None] = {}

    def value(op: "Operation | dict[str, Any]", key: str, default: Any = None) -> Any:
        if isinstance(op, Operation):
            return getattr(op, key, default) if key != "data" else op.data
        return op.get(key, default)

    for op in ops:
        kind = str(value(op, "kind", ""))
        data = value(op, "data", {}) or {}
        if kind == "page_insert":
            index = max(0, int(value(op, "page", 0)))
            count = max(0, int(data.get("count", 1)))
            for op_id, page in result.items():
                if page is not None and page >= index:
                    result[op_id] = page + count
        elif kind == "page_delete":
            deleted = {int(page) for page in data.get("pages", [])}
            for op_id, page in result.items():
                if page is None:
                    continue
                if page in deleted:
                    result[op_id] = None
                else:
                    result[op_id] = page - sum(1 for gone in deleted if gone < page)
        elif kind == "page_rotate":
            continue
        else:
            result[str(value(op, "id", ""))] = int(value(op, "page", 0))
    return result
