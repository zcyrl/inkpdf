"""Freehand ink tool with light smoothing and live preview."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor

from ..session.ops import annot_op
from .base import BaseTool


def _smooth_stroke(points: list[list[float]]) -> list[list[float]]:
    """One lightweight Chaikin corner-cutting pass for natural-looking ink strokes."""
    if len(points) < 3:
        return points
    out: list[list[float]] = [points[0]]
    for i in range(len(points) - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        if i > 0:
            out.append([0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1])
        if i < len(points) - 2:
            out.append([0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1])
    out.append(points[-1])
    return out


class InkTool(BaseTool):
    name = "draw"
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.page: int | None = None
        self.points: list[list[float]] = []
        self.active = False

    def activate(self) -> None:
        self.tab.message("Draw: drag with the mouse, Esc to stop")

    def _color(self) -> tuple[int, int, int]:
        qc = QColor(getattr(self.tab.settings, "pen_color", "#141418"))
        if not qc.isValid():
            return (20, 20, 24)
        return (qc.red(), qc.green(), qc.blue())

    def _width(self) -> float:
        return max(0.5, min(16.0, float(getattr(self.tab.settings, "pen_width", 2.0) or 2.0)))

    def deactivate(self) -> None:
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(strokes=[])
        self.active = False
        self.points = []

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self.page = page
        self.points = [[point.x(), point.y()]]
        self.active = True
        item = self.view.pages[page]
        item.set_preview(strokes=[{"points": self.points, "color": self._color(), "width": self._width()}])
        self.view.setFocus()
        return True

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if not self.active or self.page is None or point is None or page != self.page:
            return False
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return False
        last_x, last_y = self.points[-1]
        if abs(point.x() - last_x) + abs(point.y() - last_y) < 1.2:
            return True
        self.points.append([point.x(), point.y()])
        self.view.pages[self.page].set_preview(
            strokes=[{"points": self.points, "color": self._color(), "width": self._width()}]
        )
        return True

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if not self.active or self.page is None:
            return False
        self.active = False
        points = list(self.points)
        self.points = []
        page_index = self.page
        self.page = None
        self.view.pages[page_index].set_preview(strokes=[])
        if len(points) >= 2:
            smoothed = _smooth_stroke(points)
            self.tab.push_op(
                annot_op(
                    page_index,
                    "Ink",
                    strokes=[smoothed],
                    color=list(self._color()),
                    width=self._width(),
                    opacity=1.0,
                )
            )
        return True

    def key_press(self, event: Any) -> bool:
        if event.key() == Qt.Key.Key_Escape:
            if self.active and self.page is not None:
                self.view.pages[self.page].set_preview(strokes=[])
            self.active = False
            self.points = []
            self.tab.set_tool_name("select")
            return True
        return False
