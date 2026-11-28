"""Scroll (hand) tool: drag anywhere to pan the page, like a PDF reader."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPoint, Qt

from .base import BaseTool


class ScrollTool(BaseTool):
    name = "scroll"
    cursor = Qt.CursorShape.OpenHandCursor

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self._panning = False
        self._origin: QPoint | None = None

    def activate(self) -> None:
        self.tab.message("Scroll: drag to pan · two fingers or wheel also scroll")

    def deactivate(self) -> None:
        self._panning = False

    def mouse_press(self, page: int | None, point: Any, event: Any) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        self._panning = True
        self._origin = event.position().toPoint()
        self.view.setCursor(Qt.CursorShape.ClosedHandCursor)
        return True

    def mouse_move(self, page: int | None, point: Any, event: Any) -> bool:
        if not self._panning or self._origin is None:
            return False
        pos = event.position().toPoint()
        delta = pos - self._origin
        self._origin = pos
        self.view.horizontalScrollBar().setValue(
            self.view.horizontalScrollBar().value() - delta.x()
        )
        self.view.verticalScrollBar().setValue(
            self.view.verticalScrollBar().value() - delta.y()
        )
        return True

    def mouse_release(self, page: int | None, point: Any, event: Any) -> bool:
        if not self._panning:
            return False
        self._panning = False
        self.view.setCursor(self.cursor)
        return True

    def key_press(self, event: Any) -> bool:
        return False

    def context_menu(self, page: int | None, point: Any, global_pos: Any) -> bool:
        return False
