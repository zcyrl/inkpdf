"""Text markup tools (highlight, underline, strikeout, squiggly)."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor

from ..viewer.selection import nearest_word_index, range_indices
from .base import BaseTool

MARK_COLORS = {
    "Highlight": (255, 224, 40),
    "Underline": (35, 90, 220),
    "StrikeOut": (220, 40, 40),
    "Squiggly": (220, 40, 40),
}


class TextMarkTool(BaseTool):
    cursor = Qt.CursorShape.IBeamCursor

    def __init__(self, view: Any, tab: Any, subtype: str) -> None:
        super().__init__(view, tab)
        self.subtype = subtype
        self.name = subtype.lower()
        self.page: int | None = None
        self.anchor: int | None = None

    def activate(self) -> None:
        self.tab.message(f"{self.subtype}: drag across text")

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        words = self.view.words.get(page, [])
        if not words and hasattr(self.tab, "ensure_page_data"):
            self.tab.ensure_page_data(page)
        index = nearest_word_index(words, point.x(), point.y(), max_dist=18.0)
        self.page = page
        self.anchor = index
        if index is not None:
            self.view.apply_selection(page, [index])
        return True

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.page is None or page != self.page or point is None:
            return False
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return False
        words = self.view.words.get(self.page, [])
        index = nearest_word_index(words, point.x(), point.y())
        if index is not None:
            if self.anchor is None:
                self.anchor = index
            self.view.apply_selection(self.page, range_indices(words, self.anchor, index))
        return True

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.page is None:
            return False
        selection = self.view.selection
        self.page = None
        self.anchor = None
        if selection is not None and not selection.empty:
            color = MARK_COLORS[self.subtype]
            if self.subtype == "Highlight":
                qc = QColor(getattr(self.tab.settings, "highlight_color", "#ffe028"))
                if qc.isValid():
                    color = (qc.red(), qc.green(), qc.blue())
            self.tab.add_text_mark(self.subtype, color)
            self.view.clear_selection()
        return True

    def context_menu(self, page: int | None, point: QPointF | None, global_pos: Any) -> bool:
        if self.view.selection is not None and not self.view.selection.empty:
            self.tab.show_selection_menu(global_pos)
            return True
        return False
