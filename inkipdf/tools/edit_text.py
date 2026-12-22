"""Edit an existing text line in place with font, size and color matching."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt

from .. import fonts_ui
from ..session.ops import edit_op
from .typing_base import TypingTool
from .typing_engine import Row


class EditTextTool(TypingTool):
    name = "edit"
    multiline = False

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.original = ""
        self.original_size = 11.0
        self.style: dict[str, Any] = {}
        self.font: dict[str, Any] = {}
        self.background = (255, 255, 255)
        self.family = "Sans Serif"
        self.bold = False
        self.italic = False
        self.bbox = (0.0, 0.0, 0.0, 0.0)
        self.origin = (0.0, 0.0)
        self.size = 11.0
        self.color = (0, 0, 0)

    def activate(self) -> None:
        self.tab.message("Edit text: double-click a line. Enter commits, Esc cancels.")

    def deactivate(self) -> None:
        self._commit(switch=False)

    # -- geometry --------------------------------------------------------
    def _measure(self, text: str) -> float:
        return fonts_ui.text_width(self.family, text, self.size, bold=self.bold, italic=self.italic)

    def _row(self) -> Row:
        text = self.text[:self.caret] + self.preedit + self.text[self.caret:]
        edges = [0.0]
        for char in text:
            edges.append(edges[-1] + fonts_ui.char_width(
                self.family, char, self.size, bold=self.bold, italic=self.italic))
        return Row(text, self.origin[0], self.origin[1], self.size, 0, float("inf"), edges)

    def _caret_xy(self) -> tuple[float, float, float]:
        x = self._row().x_at(self.caret + len(self.preedit))
        return x, self.origin[1] - self.size * 0.9, self.origin[1] + self.size * 0.25

    def _hit(self, x: float, y: float) -> tuple[int, bool]:
        return self._row().position_at(x), False

    def _active_hit(self, page: int, x: float, y: float) -> bool:
        if not self.active or page != self.page:
            return False
        width = max(24.0, self._measure(self.text))
        return (min(self.bbox[0], self.origin[0]) - 8.0 <= x
                <= max(self.bbox[2], self.origin[0] + width) + 12.0
                and min(self.bbox[1], self.origin[1] - self.size * 1.1) - 4.0 <= y
                <= max(self.bbox[3], self.origin[1] + self.size * 0.4) + 4.0)

    def _refresh(self) -> None:
        if not self.active or self.page is None or not 0 <= self.page < len(self.view.pages):
            return
        row = self._row()
        lo, hi = self.buffer.selection()
        if self.preedit:
            lo, hi = self.caret, self.caret + len(self.preedit)
        selections = []
        if lo != hi:
            x0 = row.x_at(lo)
            selections.append((x0, row.y - self.size * 0.9,
                               max(3.0, row.x_at(hi) - x0), self.size * 1.15))
        self.view.pages[self.page].set_preview(
            lines=[{
                "text": row.text, "x": row.x, "y": row.y, "size": self.size,
                "font_family": self.family, "color": self.color, "opacity": 1.0,
                "bold": self.bold, "italic": self.italic,
            }],
            caret=self._caret_xy() if self.caret_on else None,
            shapes=[{
                "kind": "mask", "color": self.background, "opacity": 1.0,
                "rect": [self.bbox[0] - 1.5, self.bbox[1] - 1.5,
                         self.bbox[2] + 1.5, self.bbox[3] + 1.5],
            }],
            selections=selections,
        )
        self.tab.typing_changed()

    # -- mouse -----------------------------------------------------------
    def mouse_double_click(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None:
            return False
        if self._active_hit(page, point.x(), point.y()):
            self._select_word_at(point)
            return True
        self._commit(switch=False)
        self.view.setFocus()
        self.tab.request_pick_style(page, point.x(), point.y(),
                                    lambda data, p=page: self._picked(p, data))
        return True

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if not self.active:
            return False
        if page is not None and point is not None and self._active_hit(page, point.x(), point.y()):
            self._press_in_text(point, event)
            return True
        # Commit and hand this same press to Select, so a click-away
        # immediately starts the next selection instead of eating it.
        self._commit(switch=False)
        self.tab.set_tool_name("select")
        new_tool = self.tab.tool
        if page is not None and point is not None and new_tool is not self:
            new_tool.mouse_press(page, point, event)
        return True

    def begin_selection(self, selection: Any) -> None:
        box = selection.bbox()
        self.tab.request_pick_style(
            selection.page, box.center().x(), box.center().y(),
            lambda data, p=selection.page: self._picked(p, data),
        )

    # -- opening a line --------------------------------------------------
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
        # A slow answer for an earlier double-click must not replace a line
        # that is already being edited.
        self._commit(switch=False)
        self.page = page
        self.style = style
        self.font = font
        self.background = tuple(data.get("background") or (255, 255, 255))
        self.original = str(line.get("text") or style.get("text") or "")
        self.buffer.reset(self.original)
        self.size = self.original_size = float(style.get("size", 11.0))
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
            for suffix in ("-BoldItalic", "-Bold", "-Italic", "BoldItalic", "Bold", "Italic"):
                self.family = self.family.removesuffix(suffix)
        self.active = True
        self._start_caret()
        self._changed()
        used = font.get("display_name") or self.family
        self.tab.message(f"Editing with {used} {self.size:.1f} pt")
        self.tab.status_changed.emit()

    # -- keys ------------------------------------------------------------
    def _enter(self) -> None:
        self._commit()

    def _escape(self) -> None:
        self._cancel()

    def _extra_key(self, key: int, ctrl: bool, alt: bool, shift: bool) -> bool:
        if ctrl and not alt and key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
            step = 1.0 if key == Qt.Key.Key_BracketRight else -1.0
            self.size = max(5.0, min(72.0, self.size + step))
            self._changed()
            return True
        return False

    def key_press(self, event: Any) -> bool:
        if not self.active and event.key() == Qt.Key.Key_Escape:
            self.tab.set_tool_name("select")
            return True
        return super().key_press(event)

    # -- finishing -------------------------------------------------------
    def _close(self) -> None:
        self.active = False
        self._stop_caret()
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(lines=[], caret=None, shapes=[], selections=[])
        self.tab.status_changed.emit()

    def _switch_to_select(self) -> None:
        if self.tab.tool is self:
            self.tab.set_tool_name("select")

    def _commit(self, switch: bool = True) -> None:
        if not self.active:
            return
        self._close()
        changed = self.text != self.original or abs(self.size - self.original_size) > 0.05
        if changed and self.page is not None:
            self.tab.push_op(edit_op(
                self.page,
                self.original,
                self.text,
                self.bbox,
                self.origin,
                self.font.get("fontfile"),
                str(self.font.get("display_name") or self.font.get("fontname") or self.family),
                self.size,
                self.color,
                self.background,
                int(self.view.pages[self.page].rotation),
                self.bold,
                self.italic,
                float(self.style.get("char_spacing", 0.0)),
            ))
            self.view.clear_selection()
            self.tab.message("Text line replaced")
        if switch:
            self._switch_to_select()

    def _cancel(self, switch: bool = True) -> None:
        if self.active:
            self._close()
            self.view.clear_selection()
        if switch:
            self._switch_to_select()
