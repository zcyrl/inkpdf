"""Eraser: remove your own writing, ink strokes and annotations.

Click or drag across anything added during the session — typed answers,
freehand ink, shapes, highlights, notes — and it is deleted as an operation,
so the original PDF is never touched and Ctrl+Z brings it back.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent

from .base import BaseTool


class EraserTool(BaseTool):
    name = "eraser"
    cursor = Qt.CursorShape.CrossCursor

    RADIUS = 8.0  # extra hit margin around typed-text boxes, in pt

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self._dragging = False
        self._last: QPointF | None = None
        self._erased: set[str] = set()
        self._count = 0

    def activate(self) -> None:
        self.tab.message("Eraser: click or drag over your writing, ink or annotations")

    def mouse_press(self, page: int | None, point: QPointF | None,
                    event: QMouseEvent) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self._dragging = True
        self._last = QPointF(point)
        self._erase_at(page, point)
        return True

    def mouse_move(self, page: int | None, point: QPointF | None,
                   event: QMouseEvent) -> bool:
        if not self._dragging or page is None or point is None:
            return False
        # Sample along the path so fast drags cannot skip over thin strokes.
        start = self._last if self._last is not None else point
        distance = ((point.x() - start.x()) ** 2 + (point.y() - start.y()) ** 2) ** 0.5
        steps = max(1, int(distance / 6.0))
        for step in range(1, steps + 1):
            ratio = step / steps
            self._erase_at(page, QPointF(
                start.x() + (point.x() - start.x()) * ratio,
                start.y() + (point.y() - start.y()) * ratio,
            ))
        self._last = QPointF(point)
        return True

    def mouse_release(self, page: int | None, point: QPointF | None,
                      event: QMouseEvent) -> bool:
        if not self._dragging:
            return False
        self._dragging = False
        self._last = None
        self._erased.clear()
        if self._count:
            self.tab.message(
                f"Erased {self._count} item{'' if self._count == 1 else 's'} — Ctrl+Z undoes"
            )
        else:
            self.tab.message("Nothing of yours under the eraser")
        self._count = 0
        return True

    def deactivate(self) -> None:
        self._dragging = False
        self._last = None
        self._erased.clear()
        self._count = 0

    # -- hit testing -----------------------------------------------------
    def _erase_at(self, page: int, point: QPointF) -> None:
        self._erase_annotation_at(page, point)
        self._erase_write_at(page, point)

    def _erase_annotation_at(self, page: int, point: QPointF) -> None:
        entry = self.tab.annotation_at(page, point.x(), point.y())
        if entry is None:
            return
        op_id = str(entry.get("id", ""))
        if not op_id or op_id in self._erased:
            return
        from ..session.ops import annot_delete_op

        self._erased.add(op_id)
        self._count += 1
        self.tab.push_op(annot_delete_op(page, op_id))

    def _erase_write_at(self, page: int, point: QPointF) -> None:
        for op in self.tab.active_write_ops():
            page_of_op = self.tab.op_page(op)
            if page_of_op != page or op.id in self._erased:
                continue
            bbox = self.tab.write_op_bbox(op)
            if bbox is None:
                continue
            x0, y0, x1, y1 = bbox
            if (x0 - self.RADIUS <= point.x() <= x1 + self.RADIUS
                    and y0 - self.RADIUS <= point.y() <= y1 + self.RADIUS):
                self._erased.add(op.id)
                self._count += 1
                self.tab.delete_write_op(op.id)

    def key_press(self, event: Any) -> bool:
        return False
