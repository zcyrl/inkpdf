"""Sticky note tool."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt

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
