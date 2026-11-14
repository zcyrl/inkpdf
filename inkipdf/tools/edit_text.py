"""Edit an existing text line in place with font, size and color matching."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QTimer, Qt
from PyQt6.QtGui import QFont, QFontMetricsF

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
        self.original = ""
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
        self._metrics: QFontMetricsF | None = None
        self._metrics_key: tuple = ()
        self._blink = QTimer()
        self._blink.setInterval(540)
        self._blink.timeout.connect(self._toggle_caret)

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
        if self.active:
            self._commit(switch=False)
        self.view.setFocus()
        self.tab.request_pick_style(page, point.x(), point.y(), lambda data, p=page: self._picked(p, data))
        return True

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.active:
            # Commit and hand this same press to Select, so a click-away
            # immediately starts the next selection instead of eating it.
            self._commit(switch=False)
            self.tab.set_tool_name("select")
            new_tool = self.tab.tool
            if page is not None and point is not None and new_tool is not self:
                new_tool.mouse_press(page, point, event)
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
        self.size = float(style.get("size", 11.0))
        self.color = tuple(style.get("color") or (0, 0, 0))
        self.bold = bool(style.get("bold", False))
        self.italic = bool(style.get("italic", False))
        self.bbox = tuple(line.get("bbox") or style.get("bbox") or (0, 0, 0, 0))
        self.origin = tuple(style.get("origin") or (self.bbox[0], self.bbox[3]))
        fontfile = font.get("fontfile")
        if fontfile:
            self.family = fonts_ui.register_font(str(fontfile))
        else:
            self.family = str(style.get("font") or "Sans Serif")
            for suffix in ("-Bold", "-Italic", "-BoldItalic", "Bold", "Italic"):
                if self.family.endswith(suffix):
                    self.family = self.family[: -len(suffix)]
        self._metrics = None
        self.active = True
        self.caret_on = True
        self._update_preview()
        self._blink.start()
        used = font.get("display_name") or self.family
        self.tab.message(f"Editing with {used} {self.size:.1f} pt")
        self.tab.status_changed.emit()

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
        return self._metrics_for().horizontalAdvance(text) * self.size / 100.0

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
        }
        mask = {
            "kind": "mask",
            "rect": [self.bbox[0] - 1.5, self.bbox[1] - 1.5,
                     self.bbox[2] + 1.5, self.bbox[3] + 1.5],
            "color": self.background,
            "opacity": 1.0,
        }
        x = self._caret_x()
        caret = (x, self.origin[1] - self.size * 0.9, self.origin[1] + self.size * 0.25) \
            if self.caret_on else None
        if 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(
                lines=[preview_line], caret=caret, shapes=[mask]
            )

    def _clear(self) -> None:
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(lines=[], caret=None, shapes=[])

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
        if new_text != self.original and self.page is not None:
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
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._commit()
            return True
        if key == Qt.Key.Key_Escape:
            self._cancel(switch=True)
            return True
        if key == Qt.Key.Key_Backspace:
            if self.caret > 0:
                self.text = self.text[: self.caret - 1] + self.text[self.caret:]
                self.caret -= 1
                self._update_preview()
            return True
        if key == Qt.Key.Key_Delete:
            if self.caret < len(self.text):
                self.text = self.text[: self.caret] + self.text[self.caret + 1:]
                self._update_preview()
            return True
        if key == Qt.Key.Key_Left:
            self.caret = max(0, self.caret - 1)
            self._update_preview()
            return True
        if key == Qt.Key.Key_Right:
            self.caret = min(len(self.text), self.caret + 1)
            self._update_preview()
            return True
        if key == Qt.Key.Key_Home:
            self.caret = 0
            self._update_preview()
            return True
        if key == Qt.Key.Key_End:
            self.caret = len(self.text)
            self._update_preview()
            return True
        text = event.text()
        if text and text.isprintable():
            self.text = self.text[: self.caret] + text + self.text[self.caret:]
            self.caret += len(text)
            self._update_preview()
            return True
        return False

    def key_release(self, event: Any) -> None:
        pass
