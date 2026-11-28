"""Sticky note tool."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtWidgets import QInputDialog

from ..session.ops import annot_op
from .base import BaseTool


class NoteTool(BaseTool):
    name = "note"
    cursor = Qt.CursorShape.CrossCursor

    def activate(self) -> None:
        self.tab.message("Click the page to place a sticky note")

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is not None and point is not None and event.button() == Qt.MouseButton.LeftButton:
            self.tab.add_note_at(page, point.x(), point.y())
            return True
        return False


class FreeTextTool(BaseTool):
    name = "freetext"
    cursor = Qt.CursorShape.IBeamCursor

    def activate(self) -> None:
        self.tab.message("Click the page to place a free-text annotation")

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        text, ok = QInputDialog.getMultiLineText(self.tab, "Free text", "Text:")
        if not ok or not text.strip():
            return True
        lines = text.splitlines() or [text]
        width = max(90.0, min(460.0, max(len(line) for line in lines) * 7.2 + 16))
        height = max(26.0, len(lines) * 16.0 + 10)
        self.tab.push_op(
            annot_op(
                page,
                "FreeText",
                rect=[point.x(), point.y(), point.x() + width, point.y() + height],
                content=text,
                fontsize=11,
                color=[20, 20, 20],
                background=[255, 255, 255],
                opacity=1.0,
            )
        )
        return True


STAMP_KINDS = [
    ("Approved", 0, (21, 128, 61)),
    ("Draft", 13, (26, 63, 181)),
    ("Confidential", 2, (200, 30, 30)),
    ("Final", 6, (21, 128, 61)),
    ("For Comment", 7, (180, 100, 15)),
    ("Not Approved", 9, (200, 30, 30)),
]


class StampTool(BaseTool):
    name = "stamp"
    cursor = Qt.CursorShape.CrossCursor

    def _stamp_info(self) -> tuple[str, int, tuple[int, int, int]]:
        kind = int(getattr(self.tab.settings, "stamp_kind", 0) or 0)
        for label, code, color in STAMP_KINDS:
            if code == kind:
                return label, code, color
        return STAMP_KINDS[0]

    def activate(self) -> None:
        label, _code, _color = self._stamp_info()
        self.tab.message(f"Click the page to place a {label} stamp")

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        _label, code, color = self._stamp_info()
        self.tab.push_op(
            annot_op(
                page,
                "Stamp",
                rect=[point.x(), point.y(), point.x() + 130, point.y() + 44],
                stamp=code,
                color=list(color),
                opacity=1.0,
            )
        )
        return True
