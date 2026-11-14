"""Text selection and browsing tool."""

from __future__ import annotations

import time
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt

from ..viewer.selection import paragraph_indices, range_indices, word_index_at, word_indices
from .base import BaseTool


class SelectTool(BaseTool):
    name = "select"
    cursor = Qt.CursorShape.IBeamCursor

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.page: int | None = None
        self.anchor_index: int | None = None
        self.drag_start: QPointF | None = None
        self.rect_select = False
        self._last_click_time = 0.0
        self._last_click_pos: QPointF | None = None
        self._last_double_time = 0.0
        self._last_double_pos: QPointF | None = None
        self._double_streak = 0
        self._streak = 0
        self._moving: dict | None = None
        self._move_last: QPointF | None = None
        self._move_start: QPointF | None = None

    def activate(self) -> None:
        self.tab.message("Select: drag text · Shift+click extends · Alt+drag moves an annotation")

    def _click_streak(self, point: QPointF | None) -> int:
        now = time.monotonic()
        close = (
            self._last_click_pos is not None
            and point is not None
            and (point - self._last_click_pos).manhattanLength() < 4
        )
        if close and now - self._last_click_time < 0.5:
            self._streak += 1
        else:
            self._streak = 1
        self._last_click_time = now
        self._last_click_pos = point
        return self._streak

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            entry = self.tab.annotation_at(page, point.x(), point.y())
            if entry is not None:
                self._moving = entry
                self._move_start = point
                self._move_last = point
                self.view.setCursor(Qt.CursorShape.SizeAllCursor)
                return True
        streak = self._click_streak(point)
        words = self.view.words.get(page, [])
        index = word_index_at(words, point.x(), point.y())
        existing = self.view.selection
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and existing is not None \
                and existing.page == page and existing.indices:
            if index is not None:
                anchor = existing.indices[0]
                self.view.apply_selection(page, range_indices(words, anchor, index))
            return True
        if index is None:
            self.page = page
            self.drag_start = point
            self.rect_select = True
            self.anchor_index = None
            self.view.clear_selection()
            return True
        self.page = page
        self.drag_start = point
        self.rect_select = False
        self.anchor_index = index
        if streak >= 4:
            self.view.apply_selection(page, paragraph_indices(words, index))
        elif streak == 3:
            self.view.apply_selection(page, word_indices(words, index))
        elif streak == 2:
            self.view.apply_selection(page, [index])
        else:
            self.view.apply_selection(page, [index])
        return True

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self._moving is not None and point is not None:
            self._move_last = point
            return True
        if self.page is None or point is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return False
        if page != self.page:
            return False
        words = self.view.words.get(self.page, [])
        if self.rect_select and self.drag_start is not None:
            rect = QRectF(self.drag_start, point).normalized()
            self.view.select_words_in_rect(self.page, rect)
        elif self.anchor_index is not None:
            index = word_index_at(words, point.x(), point.y())
            if index is not None:
                self.view.apply_selection(
                    self.page, range_indices(words, self.anchor_index, index)
                )
        return True

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self._moving is not None and self._move_start is not None and self._move_last is not None:
            dx = self._move_last.x() - self._move_start.x()
            dy = self._move_last.y() - self._move_start.y()
            entry = self._moving
            self._moving = None
            self._move_start = None
            self._move_last = None
            self.view.setCursor(Qt.CursorShape.IBeamCursor)
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                self.tab.move_annotation(entry, dx, dy)
            return True
        if self.page is not None and page == self.page:
            self.page = None
            self.drag_start = None
            return True
        return False

    def mouse_double_click(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None:
            return False
        now = time.monotonic()
        close = (
            self._last_double_pos is not None
            and (point - self._last_double_pos).manhattanLength() < 5
            and now - self._last_double_time < 0.65
        )
        self._double_streak = self._double_streak + 1 if close else 2
        self._last_double_time = now
        self._last_double_pos = point
        words = self.view.words.get(page, [])
        index = word_index_at(words, point.x(), point.y())
        if index is None:
            return False
        if self._double_streak >= 4:
            self.view.apply_selection(page, paragraph_indices(words, index))
        elif self._double_streak == 3:
            self.view.apply_selection(page, word_indices(words, index))
        else:
            self.view.apply_selection(page, [index])
        return True

    def key_press(self, event: Any) -> bool:
        if event.key() == Qt.Key.Key_A and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            page = self.view.current_page
            words = self.view.words.get(page, [])
            if words:
                self.view.apply_selection(page, list(range(len(words))))
            return True
        if event.key() == Qt.Key.Key_Escape:
            self.view.clear_selection()
            return True
        return False

    def context_menu(self, page: int | None, point: QPointF | None, global_pos: Any) -> bool:
        if self.view.selection is not None and not self.view.selection.empty:
            self.tab.show_selection_menu(global_pos)
            return True
        if page is not None:
            self.tab.show_page_menu(page, point, global_pos)
            return True
        return False
