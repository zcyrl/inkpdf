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
from typing import Any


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
) -> Operation:
    return Operation(
        "write",
        page,
        {
            "lines": lines,
            "fontfile": fontfile,
            "fontname": fontname,
            "color": list(color),
            "opacity": opacity,
            "rotation": rotation,
            "realism": realism,
            "seed": seed,
        },
    )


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
) -> Operation:
    op = write_op(page, lines, fontfile, fontname, color, opacity, rotation, realism, seed)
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
