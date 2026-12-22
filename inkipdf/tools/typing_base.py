"""Keyboard, clipboard, mouse-selection and input-method handling shared by
the Write and Edit-text tools.

Subclasses own the geometry: they turn ``self.buffer`` into something visible
in ``_refresh`` and map points and caret movement in the small hooks below.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QRectF, QTimer, Qt
from PyQt6.QtGui import QGuiApplication

from .base import BaseTool
from .typing_engine import TextBuffer

_CTRL = Qt.KeyboardModifier.ControlModifier
_ALT = Qt.KeyboardModifier.AltModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier


def typed_text(event: Any) -> str:
    """Printable text produced by a key event, or "" for commands."""
    ctrl = bool(event.modifiers() & _CTRL)
    alt = bool(event.modifiers() & _ALT)
    text = event.text()
    # Ctrl+Alt together is AltGr on some systems and produces real characters.
    if not text or not text.isprintable() or ctrl != alt:
        return ""
    return text


class TypingTool(BaseTool):
    cursor = Qt.CursorShape.IBeamCursor
    multiline = True

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.active = False
        self.page: int | None = None
        self.buffer = TextBuffer(multiline=self.multiline)
        self.preedit = ""
        self.caret_on = True
        self._dragging = False
        self._blink = QTimer()
        self._blink.setInterval(540)
        self._blink.timeout.connect(self._toggle_caret)

    # -- what the rest of the app reads ----------------------------------
    @property
    def text(self) -> str:
        return self.buffer.text

    @property
    def caret(self) -> int:
        return self.buffer.caret

    def _has_selection(self) -> bool:
        return self.buffer.has_selection

    def _selection_range(self) -> tuple[int, int]:
        return self.buffer.selection()

    def word_char_counts(self) -> tuple[int, int]:
        return len(self.text.split()), len(self.text)

    def _page_item(self) -> Any:
        """The page being written on, or None while it is not loaded."""
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            return self.view.pages[self.page]
        return None

    # -- hooks -----------------------------------------------------------
    def _refresh(self) -> None:
        """Lay out and repaint after the text, caret or style changed."""
        raise NotImplementedError

    def _caret_xy(self) -> tuple[float, float, float]:
        raise NotImplementedError

    def _hit(self, x: float, y: float) -> tuple[int, bool]:
        raise NotImplementedError

    def _active_hit(self, page: int, x: float, y: float) -> bool:
        raise NotImplementedError

    def _row_edge(self, end: bool) -> tuple[int, bool]:
        return (len(self.text) if end else 0), False

    def _move_vertical(self, direction: int, extend: bool) -> None:
        self._move(len(self.text) if direction > 0 else 0, extend)

    def _enter(self) -> None:
        raise NotImplementedError

    def _escape(self) -> None:
        raise NotImplementedError

    def _tab_key(self, backwards: bool) -> None:
        pass

    def _extra_key(self, key: int, ctrl: bool, alt: bool, shift: bool) -> bool:
        return False

    def _accepts(self, text: str) -> bool:
        return True

    # -- caret -----------------------------------------------------------
    def _start_caret(self) -> None:
        self.caret_on = True
        self._blink.start()
        self.view.set_text_input(True)

    def _stop_caret(self) -> None:
        self._blink.stop()
        self.caret_on = True
        self.preedit = ""
        self._dragging = False
        self.view.set_text_input(False)

    def _toggle_caret(self) -> None:
        self.caret_on = not self.caret_on
        item = self._page_item()
        if self.active and item is not None:
            item.set_caret(self._caret_xy() if self.caret_on else None)

    def _changed(self, follow: bool = True) -> None:
        """After any edit or caret move: solid caret, repaint, keep it in view."""
        self.caret_on = True
        if self._blink.isActive():
            self._blink.start()
        self._refresh()
        if follow and self.active and self.page is not None:
            x, top, bottom = self._caret_xy()
            self.view.ensure_visible(self.page, QRectF(x, top, 1.0, bottom - top))
            self.view.text_input_moved()

    def caret_rect(self) -> tuple[int, QRectF] | None:
        if not self.active or self.page is None:
            return None
        x, top, bottom = self._caret_xy()
        return self.page, QRectF(x, top, 1.0, bottom - top)

    # -- editing ---------------------------------------------------------
    def _insert(self, text: str) -> None:
        """Insert as a single undo step."""
        if self._accepts(text):
            self.buffer.insert(text)
            self._changed()

    def _type(self, text: str) -> None:
        if self._accepts(text):
            self.buffer.type(text)
            self._changed()

    def insert_text_at_caret(self, snippet: str) -> None:
        if self.active and snippet:
            self._insert(snippet)

    def _delete_before(self, word: bool = False) -> None:
        if self.buffer.delete(word=word):
            self._changed()

    def _delete_after(self, word: bool = False) -> None:
        if self.buffer.delete(forward=True, word=word):
            self._changed()

    def undo_text(self) -> bool:
        """Undo inside the open text; False when there is nothing left."""
        if not self.active or not self.buffer.undo():
            return False
        self._changed()
        return True

    def redo_text(self) -> bool:
        if not self.active or not self.buffer.redo():
            return False
        self._changed()
        return True

    def transform_case(self, mode: str) -> None:
        if self.active:
            self.buffer.change_case(mode)
            self._changed()

    def _move(self, position: int, extend: bool = False, upstream: bool = False) -> None:
        self.buffer.move_to(position, extend, upstream)
        self._changed()

    def _select_all_active(self) -> None:
        self.buffer.select(0, len(self.text))
        self._changed(follow=False)

    def _copy_active(self) -> None:
        text = self.buffer.selected_text() or self.text
        if text:
            QGuiApplication.clipboard().setText(text)
            self.tab.message("Copied")

    def _cut_active(self) -> None:
        text = self.buffer.selected_text()
        if not text:
            # Cutting the whole answer because nothing was selected is a trap.
            self.tab.message("Select some text to cut it")
            return
        QGuiApplication.clipboard().setText(text)
        self._delete_before()

    def _paste_active(self) -> None:
        text = QGuiApplication.clipboard().text()
        if text:
            self._insert(text)

    # -- keys ------------------------------------------------------------
    def key_press(self, event: Any) -> bool:
        if not self.active:
            return False
        key = event.key()
        ctrl = bool(event.modifiers() & _CTRL)
        alt = bool(event.modifiers() & _ALT)
        shift = bool(event.modifiers() & _SHIFT)
        text = typed_text(event)
        Key = Qt.Key
        if self._extra_key(key, ctrl, alt, shift):
            return True
        if ctrl and not alt:
            if key == Key.Key_Z:
                self.tab.redo_action() if shift else self.tab.undo_action()
            elif key == Key.Key_Y:
                self.tab.redo_action()
            elif key == Key.Key_A:
                self._select_all_active()
            elif key in (Key.Key_C, Key.Key_Insert):
                self._copy_active()
            elif key == Key.Key_X:
                self._cut_active()
            elif key == Key.Key_V:
                self._paste_active()
            elif key == Key.Key_Backspace:
                self._delete_before(word=True)
            elif key == Key.Key_Delete:
                self._delete_after(word=True)
            elif key == Key.Key_Left:
                self._move(self.buffer.word_left(self.caret), shift)
            elif key == Key.Key_Right:
                self._move(self.buffer.word_right(self.caret), shift)
            elif key == Key.Key_Home:
                self._move(0, shift)
            elif key == Key.Key_End:
                self._move(len(self.text), shift)
            else:
                return False
            return True
        if key == Key.Key_Escape:
            if self.buffer.has_selection:
                self._move(self.caret)
            else:
                self._escape()
        elif key in (Key.Key_Return, Key.Key_Enter):
            self._enter()
        elif key in (Key.Key_Tab, Key.Key_Backtab):
            self._tab_key(shift or key == Key.Key_Backtab)
        elif key == Key.Key_Backspace:
            self._delete_before()
        elif key == Key.Key_Delete:
            if shift:
                self._cut_active()
            else:
                self._delete_after()
        elif key == Key.Key_Insert and shift:
            self._paste_active()
        elif key == Key.Key_Left and not alt:
            if self.buffer.has_selection and not shift:
                self._move(self.buffer.selection()[0])
            else:
                self._move(self.buffer.left_of(self.caret), shift)
        elif key == Key.Key_Right and not alt:
            if self.buffer.has_selection and not shift:
                self._move(self.buffer.selection()[1])
            else:
                self._move(self.buffer.right_of(self.caret), shift)
        elif key in (Key.Key_Home, Key.Key_End):
            position, upstream = self._row_edge(key == Key.Key_End)
            self._move(position, shift, upstream)
        elif key in (Key.Key_Up, Key.Key_Down) and not alt:
            self._move_vertical(-1 if key == Key.Key_Up else 1, shift)
        elif text:
            self._type(text)
        else:
            return False
        return True

    # -- input methods (dead keys, Compose, accents, emoji pickers, CJK) ---
    def input_method(self, preedit: str, commit: str, replace_from: int, replace_length: int) -> None:
        if not self.active:
            return
        self.preedit = ""
        if replace_length > 0:
            lo = max(0, self.caret + replace_from)
            self.buffer.select(lo, lo + replace_length)
            if not commit:
                self.buffer.delete()
        if commit:
            self._type(commit)
        elif preedit and self.buffer.has_selection:
            self.buffer.delete()
        self.preedit = preedit
        self._changed()

    # -- mouse selection -------------------------------------------------
    def _press_in_text(self, point: QPointF, event: Any) -> None:
        extend = bool(event is not None and event.modifiers() & _SHIFT)
        position, upstream = self._hit(point.x(), point.y())
        self.buffer.move_to(position, extend, upstream)
        if not extend:
            self.buffer.anchor = position
        self._dragging = True
        self._changed(follow=False)

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.active and self._dragging and page == self.page and point is not None:
            position, upstream = self._hit(point.x(), point.y())
            self.buffer.move_to(position, True, upstream)
            self._changed()
            return True
        return False

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if not self._dragging:
            return False
        self._dragging = False
        if not self.buffer.has_selection:
            self.buffer.anchor = None
        self._changed(follow=False)
        return True

    def _select_word_at(self, point: QPointF) -> None:
        self.buffer.select(*self.buffer.word_at(self._hit(point.x(), point.y())[0]))
        self._dragging = False
        self._changed(follow=False)
