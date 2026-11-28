"""Line, arrow, rectangle and ellipse annotation tools."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor

from ..session.ops import annot_op
from .base import BaseTool


class ShapeTool(BaseTool):
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, view: Any, tab: Any, subtype: str, arrow: bool = False) -> None:
        super().__init__(view, tab)
        self.subtype = subtype
        self.arrow = arrow
        self.name = "arrow" if arrow else subtype.lower()
        self.page: int | None = None
        self.start: QPointF | None = None
        self.end: QPointF | None = None

    def activate(self) -> None:
        self.tab.message(f"{self.subtype}: drag to draw; Esc to stop")

    def _color(self) -> tuple[int, int, int]:
        qc = QColor(getattr(self.tab.settings, "pen_color", "#dc3232"))
        if not qc.isValid():
            return (220, 50, 50)
        return (qc.red(), qc.green(), qc.blue())

    def _width(self) -> float:
        return max(0.5, min(16.0, float(getattr(self.tab.settings, "pen_width", 2.0) or 2.0)))

    def deactivate(self) -> None:
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(shapes=[])
        self.page = None
        self.start = None
        self.end = None

    def _preview(self) -> None:
        if self.page is None or self.start is None or self.end is None:
            return
        if self.subtype == "Line":
            rect = [self.start.x(), self.start.y(), self.end.x(), self.end.y()]
            kind = "arrow" if self.arrow else "line"
        else:
            box = QRectF(self.start, self.end).normalized()
            rect = [box.x(), box.y(), box.right(), box.bottom()]
            kind = "ellipse" if self.subtype == "Ellipse" else "rect"
        self.view.pages[self.page].set_preview(
            shapes=[{
                "kind": kind,
                "rect": rect,
                "color": self._color(),
                "width": self._width(),
                "opacity": 0.22,
            }]
        )

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self.page = page
        self.start = point
        self.end = point
        self.view.setFocus()
        return True

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or self.page != page or self.start is None:
            return False
        self.end = point
        self._preview()
        return True

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.page is None or self.start is None or self.end is None:
            return False
        page_index = self.page
        start, end = self.start, self.end
        self.page = None
        self.start = None
        self.end = None
        self.view.pages[page_index].set_preview(shapes=[])
        if abs(start.x() - end.x()) < 2 and abs(start.y() - end.y()) < 2:
            return True
        if self.subtype == "Line":
            data = {
                "p1": [start.x(), start.y()],
                "p2": [end.x(), end.y()],
                "arrow": self.arrow,
            }
            self.tab.push_op(annot_op(page_index, "Line", color=list(self._color()), width=self._width(), **data))
        else:
            box = QRectF(start, end).normalized()
            self.tab.push_op(
                annot_op(
                    page_index,
                    self.subtype,
                    rect=[box.x(), box.y(), box.right(), box.bottom()],
                    color=list(self._color()),
                    width=self._width(),
                    opacity=1.0,
                )
            )
        return True

    def key_press(self, event: Any) -> bool:
        if event.key() == Qt.Key.Key_Escape:
            if self.page is not None:
                self.view.pages[self.page].set_preview(shapes=[])
            self.tab.set_tool_name("select")
            return True
        return False
