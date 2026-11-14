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


class StampTool(BaseTool):
    name = "stamp"
    cursor = Qt.CursorShape.CrossCursor

    def activate(self) -> None:
        self.tab.message("Click the page to place an Approved stamp")

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self.tab.push_op(
            annot_op(
                page,
                "Stamp",
                rect=[point.x(), point.y(), point.x() + 130, point.y() + 44],
                stamp=0,
                color=[200, 30, 30],
                opacity=1.0,
            )
        )
        return True
