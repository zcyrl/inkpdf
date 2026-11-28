"""Text selection and browsing tool."""

from __future__ import annotations

import time
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt

from ..viewer.selection import (line_indices, nearest_word_index,
                                paragraph_indices, range_indices,
                                word_index_at)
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
        self._moving_write_id: str | None = None
        self._moving_write_page: int | None = None
        self._moving_write_bbox: tuple[float, float, float, float] | None = None
        self._move_last: QPointF | None = None
        self._move_start: QPointF | None = None
        self._hover_last: QPointF | None = None
        self._hover_cursor: str = ""

    def activate(self) -> None:
        self.tab.message(
            "Select: click typed text to select/move/resize · Double-click typed text to edit · Drag PDF text to select"
        )

    def deactivate(self) -> None:
        if hasattr(self.tab, "select_write_op"):
            self.tab.select_write_op(None)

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
        write_target = self.tab.find_write_target(page, point.x(), point.y())
        if write_target is not None:
            op_id = str(write_target["id"])
            self.view.clear_selection()
            self.tab.select_write_op(op_id)
            op = self.tab.get_write_op(op_id)
            self._moving_write_id = op_id
            self._moving_write_page = page
            self._moving_write_bbox = self.tab.write_op_bbox(op) if op is not None else None
            self._move_start = point
            self._move_last = point
            self.tab.message(
                "Selected typed text — drag to move, double-click to edit, Del to delete, or use toolbar to change font/size/color"
            )
            return True
        if getattr(self.tab, "selected_write_id", None):
            self.tab.select_write_op(None)
        # Click on a sticky note (session or native PDF) shows its content cleanly.
        note_hit = self.tab.annotation_at(page, point.x(), point.y()) if hasattr(self.tab, "annotation_at") else None
        if note_hit is not None and note_hit.get("subtype") == "Text":
            content = str(note_hit.get("data", {}).get("content", "")).strip()
            if content:
                self.tab.message(f"Note: {content}")
                return True
        elif hasattr(self.tab, "native_annotation_at"):
            native_hit = self.tab.native_annotation_at(page, point.x(), point.y())
            if native_hit is not None:
                content = str(native_hit.get("content") or "").strip()
                author = str(native_hit.get("title") or "").strip()
                if content:
                    prefix = f"{author}: " if author else "PDF note: "
                    self.tab.message(f"{prefix}{content}")
                    if native_hit.get("type") == "Text":
                        return True
        streak = self._click_streak(point)
        words = self.view.words.get(page, [])
        if not words and hasattr(self.tab, "ensure_page_data"):
            self.tab.ensure_page_data(page)
        index = word_index_at(words, point.x(), point.y())
        existing = self.view.selection
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and existing is not None \
                and existing.page == page and existing.indices:
            target_idx = index if index is not None else nearest_word_index(words, point.x(), point.y())
            if target_idx is not None:
                anchor = existing.indices[0]
                self.view.apply_selection(page, range_indices(words, anchor, target_idx))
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
            self.view.apply_selection(page, line_indices(words, index))
        elif streak == 2:
            self.view.apply_selection(page, [index])
        else:
            self.view.apply_selection(page, [index])
        return True

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self._moving_write_id is not None and point is not None and self._move_start is not None:
            self._move_last = point
            dx = point.x() - self._move_start.x()
            dy = point.y() - self._move_start.y()
            if abs(dx) > 1.5 or abs(dy) > 1.5:
                self.view.setCursor(Qt.CursorShape.SizeAllCursor)
                if (self._moving_write_bbox is not None
                        and self._moving_write_page is not None
                        and 0 <= self._moving_write_page < len(self.view.pages)):
                    b = self._moving_write_bbox
                    self.view.pages[self._moving_write_page].set_selected_write_rect(
                        (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
                    )
            return True
        if self._moving is not None and point is not None:
            self._move_last = point
            return True
        if self.page is None or point is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            if page is not None and point is not None:
                # Hover hit-testing shapes text; skip tiny moves and only
                # touch the cursor when the hover state actually changes.
                if self._hover_last is not None and (
                    point - self._hover_last
                ).manhattanLength() < 3:
                    return False
                self._hover_last = QPointF(point)
                target = self.tab.find_write_target(page, point.x(), point.y())
                link = self.view.link_at(page, point.x(), point.y()) if target is None else None
                cursor = "pointing" if (target is not None or link is not None) else "ibeam"
                if cursor != self._hover_cursor:
                    self._hover_cursor = cursor
                    self.view.setCursor(
                        Qt.CursorShape.PointingHandCursor
                        if cursor == "pointing"
                        else Qt.CursorShape.IBeamCursor
                    )
                    if link is not None:
                        if link.get("uri"):
                            self.tab.message(f"Link → {link['uri']}")
                        elif link.get("page") is not None:
                            self.tab.message(f"Link → page {int(link['page']) + 1}")
            return False
        if page != self.page:
            return False
        words = self.view.words.get(self.page, [])
        if self.rect_select and self.drag_start is not None:
            rect = QRectF(self.drag_start, point).normalized()
            self.view.select_words_in_rect(self.page, rect)
        elif self.anchor_index is not None:
            index = nearest_word_index(words, point.x(), point.y())
            if index is not None:
                self.view.apply_selection(
                    self.page, range_indices(words, self.anchor_index, index)
                )
        return True

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self._moving_write_id is not None and self._move_start is not None and self._move_last is not None:
            dx = self._move_last.x() - self._move_start.x()
            dy = self._move_last.y() - self._move_start.y()
            op_id = self._moving_write_id
            self._moving_write_id = None
            self._moving_write_page = None
            self._moving_write_bbox = None
            self._move_start = None
            self._move_last = None
            self._hover_cursor = ""
            self.view.setCursor(Qt.CursorShape.IBeamCursor)
            if abs(dx) > 1.5 or abs(dy) > 1.5:
                self.tab.move_write_op(op_id, dx, dy)
            return True
        if self._moving is not None and self._move_start is not None and self._move_last is not None:
            dx = self._move_last.x() - self._move_start.x()
            dy = self._move_last.y() - self._move_start.y()
            entry = self._moving
            self._moving = None
            self._move_start = None
            self._move_last = None
            self._hover_cursor = ""
            self.view.setCursor(Qt.CursorShape.IBeamCursor)
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                self.tab.move_annotation(entry, dx, dy)
            return True
        if self.page is not None:
            self.page = None
            self.drag_start = None
            self.anchor_index = None
            self.rect_select = False
            return True
        return False

    def mouse_double_click(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None:
            return False
        write_target = self.tab.find_write_target(page, point.x(), point.y())
        if write_target is not None:
            self.tab.edit_write_op(str(write_target["id"]))
            return True
        # Qt fires mousePress -> mouseDoubleClick -> mousePress (3rd) -> mouseDoubleClick (4th).
        # Keeping _streak synchronized across both events makes 2=word, 3=line, 4=paragraph work.
        streak = self._click_streak(point)
        if streak < 2:
            streak = 2
            self._streak = 2
        words = self.view.words.get(page, [])
        index = word_index_at(words, point.x(), point.y())
        if index is None:
            return False
        if streak >= 4:
            self.view.apply_selection(page, paragraph_indices(words, index))
        elif streak == 3:
            self.view.apply_selection(page, line_indices(words, index))
        else:
            self.view.apply_selection(page, [index])
        return True

    def key_press(self, event: Any) -> bool:
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        selected_id = getattr(self.tab, "selected_write_id", None)
        if selected_id:
            if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.tab.delete_write_op(selected_id)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.tab.edit_write_op(selected_id)
                return True
            if ctrl and key == Qt.Key.Key_D:
                self.tab.duplicate_write_op(selected_id)
                return True
            if ctrl and key in (Qt.Key.Key_B, Qt.Key.Key_I, Qt.Key.Key_U):
                op = self.tab.get_write_op(selected_id)
                if op is not None:
                    field = {Qt.Key.Key_B: "bold", Qt.Key.Key_I: "italic", Qt.Key.Key_U: "underline"}[key]
                    self.tab.restyle_write_op(selected_id, **{field: not bool(op.data.get(field, False))})
                return True
            if key == Qt.Key.Key_BracketRight:
                self.tab.resize_write_op(selected_id, delta=1.5)
                return True
            if key == Qt.Key.Key_BracketLeft:
                self.tab.resize_write_op(selected_id, delta=-1.5)
                return True
            step = 8.0 if shift else 2.0
            if key == Qt.Key.Key_Left and not ctrl:
                self.tab.move_write_op(selected_id, -step, 0.0)
                return True
            if key == Qt.Key.Key_Right and not ctrl:
                self.tab.move_write_op(selected_id, step, 0.0)
                return True
            if key == Qt.Key.Key_Up and not ctrl:
                self.tab.move_write_op(selected_id, 0.0, -step)
                return True
            if key == Qt.Key.Key_Down and not ctrl:
                self.tab.move_write_op(selected_id, 0.0, step)
                return True
        if key == Qt.Key.Key_A and ctrl:
            page = self.view.current_page
            words = self.view.words.get(page, [])
            if words:
                self.view.apply_selection(page, list(range(len(words))))
            return True
        if key == Qt.Key.Key_Escape:
            if selected_id:
                self.tab.select_write_op(None)
                return True
            self.view.clear_selection()
            return True
        return False

    def context_menu(self, page: int | None, point: QPointF | None, global_pos: Any) -> bool:
        if page is not None and point is not None:
            write_target = self.tab.find_write_target(page, point.x(), point.y())
            if write_target is not None:
                self.tab.show_write_menu(str(write_target["id"]), global_pos)
                return True
        if self.view.selection is not None and not self.view.selection.empty:
            self.tab.show_selection_menu(global_pos)
            return True
        if page is not None:
            self.tab.show_page_menu(page, point, global_pos)
            return True
        return False
