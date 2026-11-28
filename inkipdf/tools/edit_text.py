"""Edit an existing text line in place with font, size and color matching."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QTimer, Qt
from PyQt6.QtGui import QFont, QFontMetricsF, QGuiApplication

from .. import fonts_ui
from ..session.ops import edit_op
from .base import BaseTool


class EditTextTool(BaseTool):
    name = "edit"
    cursor = Qt.CursorShape.IBeamCursor

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.active = False
        self.page: int | None = None
        self.text = ""
        self.caret = 0
        self.sel_anchor: int | None = None
        self.original = ""
        self.original_size = 11.0
        self.style: dict[str, Any] = {}
        self.line: dict[str, Any] = {}
        self.font: dict[str, Any] = {}
        self.background = (255, 255, 255)
        self.family = "Sans Serif"
        self.bold = False
        self.italic = False
        self.bbox = (0.0, 0.0, 0.0, 0.0)
        self.origin = (0.0, 0.0)
        self.size = 11.0
        self.color = (0, 0, 0)
        self.caret_on = True
        self._dragging = False
        self._undo_stack: list[tuple[str, int, int | None]] = []
        self._redo_stack: list[tuple[str, int, int | None]] = []
        self._metrics: QFontMetricsF | None = None
        self._metrics_key: tuple = ()
        self._blink = QTimer()
        self._blink.setInterval(540)
        self._blink.timeout.connect(self._toggle_caret)

    def _record_undo(self) -> None:
        snap = (self.text, self.caret, self.sel_anchor)
        if self._undo_stack and self._undo_stack[-1][0] == self.text:
            return
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 80:
            del self._undo_stack[:20]
        self._redo_stack.clear()

    def undo_text(self) -> bool:
        if not self.active or not self._undo_stack:
            return False
        self._redo_stack.append((self.text, self.caret, self.sel_anchor))
        self.text, self.caret, self.sel_anchor = self._undo_stack.pop()
        self._update_preview()
        return True

    def redo_text(self) -> bool:
        if not self.active or not self._redo_stack:
            return False
        self._undo_stack.append((self.text, self.caret, self.sel_anchor))
        self.text, self.caret, self.sel_anchor = self._redo_stack.pop()
        self._update_preview()
        return True

    def _word_left(self, pos: int) -> int:
        p = max(0, min(len(self.text), pos))
        while p > 0 and self.text[p - 1] in " \t":
            p -= 1
        while p > 0 and self.text[p - 1] not in " \t":
            p -= 1
        return p

    def _word_right(self, pos: int) -> int:
        n = len(self.text)
        p = max(0, min(n, pos))
        while p < n and self.text[p] not in " \t":
            p += 1
        while p < n and self.text[p] in " \t":
            p += 1
        return p

    def _active_hit(self, page: int, x: float, y: float) -> bool:
        if not self.active or page != self.page:
            return False
        text_w = max(24.0, self._measure(self.text))
        x0 = min(self.bbox[0], self.origin[0]) - 8.0
        x1 = max(self.bbox[2], self.origin[0] + text_w) + 12.0
        y0 = min(self.bbox[1], self.origin[1] - self.size * 1.1) - 4.0
        y1 = max(self.bbox[3], self.origin[1] + self.size * 0.4) + 4.0
        return x0 <= x <= x1 and y0 <= y <= y1

    def _index_at(self, x: float) -> int:
        target = x - self.origin[0]
        if target <= 0 or not self.text:
            return 0
        if target >= self._measure(self.text):
            return len(self.text)
        lo, hi = 0, len(self.text)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._measure(self.text[:mid]) < target:
                lo = mid + 1
            else:
                hi = mid
        best = lo
        if lo > 0 and abs(self._measure(self.text[: lo - 1]) - target) < abs(self._measure(self.text[:lo]) - target):
            best = lo - 1
        return max(0, min(len(self.text), best))

    def activate(self) -> None:
        self.tab.message("Edit text: double-click a line. Enter commits, Esc cancels.")

    def deactivate(self) -> None:
        if self.active:
            self._commit(switch=False)

    def _toggle_caret(self) -> None:
        self.caret_on = not self.caret_on
        if self.active and self.page is not None and 0 <= self.page < len(self.view.pages):
            x = self._caret_x()
            caret = (x, self.origin[1] - self.size * 0.9,
                     self.origin[1] + self.size * 0.25) if self.caret_on else None
            self.view.pages[self.page].set_caret(caret)

    def mouse_double_click(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None:
            return False
        if self.active and self._active_hit(page, point.x(), point.y()):
            idx = self._index_at(point.x())
            lo = hi = idx
            while lo > 0 and self.text[lo - 1] not in " \t":
                lo -= 1
            while hi < len(self.text) and self.text[hi] not in " \t":
                hi += 1
            self.sel_anchor = lo
            self.caret = hi
            self._dragging = False
            self._update_preview()
            return True
        if self.active:
            self._commit(switch=False)
        self.view.setFocus()
        self.tab.request_pick_style(page, point.x(), point.y(), lambda data, p=page: self._picked(p, data))
        return True

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.active:
            if page is not None and point is not None and self._active_hit(page, point.x(), point.y()):
                idx = self._index_at(point.x())
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    if self.sel_anchor is None:
                        self.sel_anchor = self.caret
                    self.caret = idx
                else:
                    self.caret = idx
                    self.sel_anchor = idx
                self._dragging = True
                self.caret_on = True
                self._update_preview()
                return True
            # Commit and hand this same press to Select, so a click-away
            # immediately starts the next selection instead of eating it.
            self._commit(switch=False)
            self.tab.set_tool_name("select")
            new_tool = self.tab.tool
            if page is not None and point is not None and new_tool is not self:
                new_tool.mouse_press(page, point, event)
            return True
        return False

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.active and self._dragging and page == self.page and point is not None:
            self.caret = self._index_at(point.x())
            self.caret_on = True
            self._update_preview()
            return True
        return False

    def mouse_release(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self._dragging:
            self._dragging = False
            if self.sel_anchor == self.caret:
                self.sel_anchor = None
            self._update_preview()
            return True
        return False

    def begin_selection(self, selection: Any) -> None:
        box = selection.bbox()
        self.tab.request_pick_style(
            selection.page, box.center().x(), box.center().y(),
            lambda data, p=selection.page: self._picked(p, data),
        )

    def _picked(self, page: int, data: dict[str, Any]) -> None:
        if self.tab.tool is not self:
            return
        if not data.get("found"):
            self.tab.message(
                "No text layer there — this page is scanned. "
                "Use Write (W) to type on its printed lines with your handwriting font, "
                "or Tools → OCR current page."
            )
            return
        style = dict(data.get("style") or {})
        line = dict(data.get("line") or {})
        font = dict(data.get("font") or {})
        if not style:
            return
        self.page = page
        self.style = style
        self.line = line
        self.font = font
        self.background = tuple(data.get("background") or (255, 255, 255))
        self.original = str(line.get("text") or style.get("text") or "")
        self.text = self.original
        self.caret = len(self.text)
        self.sel_anchor = None
        self.size = float(style.get("size", 11.0))
        self.original_size = self.size
        self.color = tuple(style.get("color") or (0, 0, 0))
        self.bold = bool(style.get("bold", False))
        self.italic = bool(style.get("italic", False))
        self.bbox = tuple(line.get("bbox") or style.get("bbox") or (0, 0, 0, 0))
        spans = line.get("spans") or []
        first_origin = spans[0].get("origin") if spans and isinstance(spans[0], dict) else None
        style_origin = style.get("origin")
        if first_origin and len(first_origin) >= 2:
            oy = float(style_origin[1]) if style_origin and len(style_origin) >= 2 else float(first_origin[1])
            self.origin = (float(first_origin[0]), oy)
        elif style_origin and len(style_origin) >= 2:
            self.origin = (float(self.bbox[0]), float(style_origin[1]))
        else:
            self.origin = (float(self.bbox[0]), float(self.bbox[3]))
        fontfile = font.get("fontfile")
        if fontfile:
            self.family = fonts_ui.register_font(str(fontfile))
        else:
            self.family = str(style.get("font") or "Sans Serif")
            for suffix in ("-Bold", "-Italic", "-BoldItalic", "Bold", "Italic"):
                if self.family.endswith(suffix):
                    self.family = self.family[: -len(suffix)]
        self._metrics = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._dragging = False
        self.active = True
        self.caret_on = True
        self._update_preview()
        self._blink.start()
        used = font.get("display_name") or self.family
        self.tab.message(f"Editing with {used} {self.size:.1f} pt")
        self.tab.status_changed.emit()

    def _has_selection(self) -> bool:
        return self.sel_anchor is not None and self.sel_anchor != self.caret

    def _selection_range(self) -> tuple[int, int]:
        if not self._has_selection():
            return (self.caret, self.caret)
        a = max(0, min(len(self.text), int(self.sel_anchor or 0)))
        b = max(0, min(len(self.text), self.caret))
        return (min(a, b), max(a, b))

    def _delete_selection(self) -> bool:
        if not self._has_selection():
            return False
        lo, hi = self._selection_range()
        self.text = self.text[:lo] + self.text[hi:]
        self.caret = lo
        self.sel_anchor = None
        return True

    def _metrics_for(self) -> QFontMetricsF:
        key = (self.family, self.bold, self.italic, self.size)
        if self._metrics is None or self._metrics_key != key:
            font = QFont(self.family)
            font.setPixelSize(100)
            font.setBold(self.bold)
            font.setItalic(self.italic)
            font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            self._metrics = QFontMetricsF(font)
            self._metrics_key = key
        return self._metrics

    def _measure(self, text: str) -> float:
        return fonts_ui.text_width(self.family, text, self.size, bold=self.bold, italic=self.italic)

    def insert_text_at_caret(self, snippet: str) -> None:
        if not self.active or not snippet:
            return
        self._record_undo()
        self._delete_selection()
        clean = snippet.replace("\n", " ")
        self.text = self.text[: self.caret] + clean + self.text[self.caret:]
        self.caret += len(clean)
        self._update_preview()

    def transform_case(self, mode: str) -> None:
        if not self.active:
            return
        from .write import apply_text_case

        self._record_undo()
        if self._has_selection():
            lo, hi = self._selection_range()
            changed = apply_text_case(self.text[lo:hi], mode)
            self.text = self.text[:lo] + changed + self.text[hi:]
            self.sel_anchor = lo
            self.caret = lo + len(changed)
        else:
            self.text = apply_text_case(self.text, mode)
            self.caret = min(self.caret, len(self.text))
        self._update_preview()

    def word_char_counts(self) -> tuple[int, int]:
        return len(self.text.split()), len(self.text)

    def _caret_x(self) -> float:
        return self.origin[0] + self._measure(self.text[: self.caret])

    def _update_preview(self) -> None:
        if not self.active or self.page is None:
            return
        preview_line = {
            "text": self.text,
            "x": self.origin[0],
            "y": self.origin[1],
            "size": self.size,
            "font_family": self.family,
            "color": self.color,
            "opacity": 1.0,
            "bold": self.bold,
            "italic": self.italic,
        }
        mask = {
            "kind": "mask",
            "rect": [self.bbox[0] - 1.5, self.bbox[1] - 1.5,
                     self.bbox[2] + 1.5, self.bbox[3] + 1.5],
            "color": self.background,
            "opacity": 1.0,
        }
        selections: list[tuple[float, float, float, float]] = []
        if self._has_selection():
            lo, hi = self._selection_range()
            x0 = self.origin[0] + self._measure(self.text[:lo])
            x1 = self.origin[0] + self._measure(self.text[:hi])
            selections.append(
                (x0, self.origin[1] - self.size * 0.9, max(3.0, x1 - x0), self.size * 1.15)
            )
        x = self._caret_x()
        caret = (x, self.origin[1] - self.size * 0.9, self.origin[1] + self.size * 0.25) \
            if self.caret_on else None
        if 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(
                lines=[preview_line], caret=caret, shapes=[mask], selections=selections
            )

    def _clear(self) -> None:
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(
                lines=[], caret=None, shapes=[], selections=[]
            )

    def _switch_to_select(self) -> None:
        if self.tab.tool is self:
            self.tab.set_tool_name("select")

    def _commit(self, switch: bool = True) -> None:
        if not self.active:
            return
        new_text = self.text
        self.active = False
        self._blink.stop()
        self._clear()
        if (new_text != self.original or abs(self.size - self.original_size) > 0.05) and self.page is not None:
            rotation = int(self.view.pages[self.page].rotation) if self.view.pages else 0
            op = edit_op(
                self.page,
                self.original,
                new_text,
                self.bbox,
                self.origin,
                self.font.get("fontfile"),
                str(self.font.get("display_name") or self.font.get("fontname") or self.family),
                self.size,
                self.color,
                self.background,
                rotation,
                self.bold,
                self.italic,
                float(self.style.get("char_spacing", 0.0)),
            )
            self.tab.push_op(op)
            self.view.clear_selection()
            self.tab.message("Text line replaced — Select mode restored")
        self.tab.status_changed.emit()
        if switch:
            self._switch_to_select()

    def _cancel(self, switch: bool = True) -> None:
        self.active = False
        self._blink.stop()
        self._clear()
        self.view.clear_selection()
        self.tab.status_changed.emit()
        if switch:
            self._switch_to_select()

    def key_press(self, event: Any) -> bool:
        if not self.active:
            if event.key() == Qt.Key.Key_Escape:
                self.tab.set_tool_name("select")
                return True
            return False
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if ctrl and shift and key == Qt.Key.Key_Z:
            self.redo_text()
            return True
        if ctrl and key == Qt.Key.Key_Z:
            self.undo_text()
            return True
        if ctrl and key == Qt.Key.Key_Y:
            self.redo_text()
            return True
        if ctrl and key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.size = max(5.0, min(72.0, self.size + 1.0))
            self._metrics = None
            self._update_preview()
            return True
        if ctrl and key == Qt.Key.Key_Minus:
            self.size = max(5.0, min(72.0, self.size - 1.0))
            self._metrics = None
            self._update_preview()
            return True
        if ctrl and key == Qt.Key.Key_A:
            self.sel_anchor = 0
            self.caret = len(self.text)
            self._update_preview()
            return True
        if ctrl and key == Qt.Key.Key_C:
            lo, hi = self._selection_range() if self._has_selection() else (0, len(self.text))
            QGuiApplication.clipboard().setText(self.text[lo:hi])
            return True
        if ctrl and key == Qt.Key.Key_X:
            self._record_undo()
            if self._has_selection():
                lo, hi = self._selection_range()
                QGuiApplication.clipboard().setText(self.text[lo:hi])
                self._delete_selection()
            else:
                QGuiApplication.clipboard().setText(self.text)
                self.text = ""
                self.caret = 0
            self._update_preview()
            return True
        if ctrl and key == Qt.Key.Key_V:
            clip = QGuiApplication.clipboard().text().replace("\n", " ")
            if clip:
                self._record_undo()
                self._delete_selection()
                self.text = self.text[: self.caret] + clip + self.text[self.caret:]
                self.caret += len(clip)
                self._update_preview()
            return True
        if key == Qt.Key.Key_Backspace:
            if self._has_selection():
                self._record_undo()
                self._delete_selection()
                self._update_preview()
            elif self.caret > 0:
                self._record_undo()
                start = self._word_left(self.caret) if ctrl else self.caret - 1
                self.text = self.text[:start] + self.text[self.caret:]
                self.caret = start
                self._update_preview()
            return True
        if key == Qt.Key.Key_Delete:
            if self._has_selection():
                self._record_undo()
                self._delete_selection()
                self._update_preview()
            elif self.caret < len(self.text):
                self._record_undo()
                end = self._word_right(self.caret) if ctrl else self.caret + 1
                self.text = self.text[: self.caret] + self.text[end:]
                self._update_preview()
            return True
        if key == Qt.Key.Key_Left:
            if shift:
                if self.sel_anchor is None:
                    self.sel_anchor = self.caret
                self.caret = self._word_left(self.caret) if ctrl else max(0, self.caret - 1)
            elif self._has_selection() and not ctrl:
                self.caret = self._selection_range()[0]
                self.sel_anchor = None
            else:
                self.sel_anchor = None
                self.caret = self._word_left(self.caret) if ctrl else max(0, self.caret - 1)
            self._update_preview()
            return True
        if key == Qt.Key.Key_Right:
            if shift:
                if self.sel_anchor is None:
                    self.sel_anchor = self.caret
                self.caret = self._word_right(self.caret) if ctrl else min(len(self.text), self.caret + 1)
            elif self._has_selection() and not ctrl:
                self.caret = self._selection_range()[1]
                self.sel_anchor = None
            else:
                self.sel_anchor = None
                self.caret = self._word_right(self.caret) if ctrl else min(len(self.text), self.caret + 1)
            self._update_preview()
            return True
        if ctrl or alt:
            return False
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._commit()
            return True
        if key == Qt.Key.Key_Escape:
            self._cancel(switch=True)
            return True
        if key == Qt.Key.Key_Home:
            if shift and self.sel_anchor is None:
                self.sel_anchor = self.caret
            elif not shift:
                self.sel_anchor = None
            self.caret = 0
            self._update_preview()
            return True
        if key == Qt.Key.Key_End:
            if shift and self.sel_anchor is None:
                self.sel_anchor = self.caret
            elif not shift:
                self.sel_anchor = None
            self.caret = len(self.text)
            self._update_preview()
            return True
        text = event.text()
        if text and text.isprintable():
            self._record_undo()
            self._delete_selection()
            self.text = self.text[: self.caret] + text + self.text[self.caret:]
            self.caret += len(text)
            self._update_preview()
            return True
        return False

    def key_release(self, event: Any) -> None:
        pass
