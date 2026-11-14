"""Shared tool protocol."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent


class BaseTool:
    name = "base"
    cursor = Qt.CursorShape.ArrowCursor

    def __init__(self, view: Any, tab: Any) -> None:
        self.view = view
        self.tab = tab

    def activate(self) -> None:
        pass

    def deactivate(self) -> None:
        pass

    def mouse_press(self, page: int | None, point: QPointF | None, event: QMouseEvent) -> bool:
        return False

    def mouse_move(self, page: int | None, point: QPointF | None, event: QMouseEvent) -> bool:
        return False

    def mouse_release(self, page: int | None, point: QPointF | None, event: QMouseEvent) -> bool:
        return False

    def mouse_double_click(self, page: int | None, point: QPointF | None, event: QMouseEvent) -> bool:
        return False

    def key_press(self, event: Any) -> bool:
        return False

    def context_menu(self, page: int | None, point: QPointF | None, global_pos: Any) -> bool:
        return False
