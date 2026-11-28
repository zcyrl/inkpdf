"""Drag a page region into the clipboard as an image."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QGuiApplication

from .base import BaseTool


class SnapshotTool(BaseTool):
    name = "snapshot"
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.page: int | None = None
        self.start: QPointF | None = None
        self.end: QPointF | None = None

    def activate(self) -> None:
        self.tab.message("Snapshot: drag a region to copy it as an image")

    def deactivate(self) -> None:
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(shapes=[])
        self.page = None
        self.start = None
        self.end = None

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self.page = page
        self.start = point
        self.end = point
        return True

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.page is None or point is None or self.start is None:
            return False
        self.end = point
        box = QRectF(self.start, self.end).normalized()
        self.view.pages[self.page].set_preview(
            shapes=[{"kind": "snapshot", "rect": [box.x(), box.y(), box.right(), box.bottom()],
                     "color": (70, 150, 255), "opacity": 0.22}]
        )
        return True

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.page is None or self.start is None or self.end is None:
            return False
        page_index = self.page
        box = QRectF(self.start, self.end).normalized()
        self.page = None
        self.start = None
        self.end = None
        self.view.pages[page_index].set_preview(shapes=[])
        if box.width() < 2 or box.height() < 2:
            return True

        def copied(image: Any) -> None:
            QGuiApplication.clipboard().setImage(image)
            self.tab.message("Snapshot copied to clipboard")

        self.tab.request_snapshot(
            page_index,
            (box.x(), box.y(), box.right(), box.bottom()),
            copied,
        )
        self.tab.set_tool_name("select")
        return True

    def key_press(self, event: Any) -> bool:
        if event.key() == Qt.Key.Key_Escape:
            if self.page is not None:
                self.view.pages[self.page].set_preview(shapes=[])
            self.tab.set_tool_name("select")
            return True
        return False
