"""Direct-Write mode: type straight onto answer lines, no boxes."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QTimer, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication
from PyQt6.QtWidgets import QMenu

from .. import fonts_ui
from ..session.ops import rewrite_op, write_op
from .base import BaseTool

INK_PRESETS = [
    ("Ballpoint blue", "#1a3fb5", 1.0),
    ("Black gel", "#111114", 1.0),
    ("Graphite pencil", "#55565c", 0.82),
    ("Red marking", "#c81e1e", 1.0),
    ("Forest green", "#15803d", 1.0),
]


def apply_text_case(text: str, mode: str) -> str:
    """Transform ``text`` according to a Word-style Change Case mode."""
    if mode == "lower":
        return text.lower()
    if mode == "upper":
        return text.upper()
    if mode == "title":
        return re.sub(r"[A-Za-z0-9]+('[A-Za-z0-9]+)?",
                      lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), text)
    if mode == "toggle":
        return text.swapcase()
    # "sentence": capitalize first letter of string and after sentence-ending punctuation
    chars = list(text.lower())
    cap_next = True
    for i, ch in enumerate(chars):
        if cap_next and ch.isalpha():
            chars[i] = ch.upper()
            cap_next = False
        elif ch in ".!?\n":
            cap_next = True
        elif not ch.isspace() and ch not in "\"'(":
            cap_next = False
    return "".join(chars)


@dataclass
class Row:
    text: str
    x: float
    y: float
    size: float
    start: int
    end: int
    limit: float
    line_index: int
    pitch: float


class WriteTool(BaseTool):
    name = "write"
    cursor = Qt.CursorShape.IBeamCursor
    bold = False
    italic = False
    underline = False
    strikeout = False
    highlight = ""
    align = "left"
    line_spacing = 1.0

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.active = False
        self.page: int | None = None
        self.answer_lines: list[dict[str, Any]] = []
        self.block_lines: list[dict[str, Any]] = []
        self.base_line_index = 0
        self.start_x = 40.0
        self.free_x0 = 24.0
        self.free_x1 = 500.0
        self.base_y = 100.0
        self.pitch = 22.0
        self.size = 14.0
        self.text = ""
        self.caret = 0
        self.rows: list[Row] = []
        self._pending_text = ""
        self.fontfile = ""
        self.family = "Caveat"
        self.color = (26, 63, 181)
        self.opacity = 1.0
        self.bold = False
        self.italic = False
        self.underline = False
        self.strikeout = False
        self.highlight = ""
        self.align = "left"
        self.line_spacing = 1.0
        self.caret_on = True
        self._metrics: QFontMetricsF | None = None
        self._metrics_family = ""
        self._blink = QTimer()
        self._blink.setInterval(540)
        self._blink.timeout.connect(self._toggle_caret)
        self._pending: tuple[int, float, float] | None = None
        self._seed = random.randrange(1, 1_000_000)
        self.rewrite_target: str | None = None
        self.sel_anchor: int | None = None
        self._dragging = False
        self._undo_stack: list[tuple[str, int, int | None]] = []
        self._redo_stack: list[tuple[str, int, int | None]] = []

    def _record_undo(self) -> None:
        snap = (self.text, self.caret, self.sel_anchor)
        if self._undo_stack and self._undo_stack[-1][0] == self.text:
            return
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 120:
            del self._undo_stack[:20]
        self._redo_stack.clear()

    def undo_text(self) -> bool:
        if not self.active or not self._undo_stack:
            return False
        self._redo_stack.append((self.text, self.caret, self.sel_anchor))
        self.text, self.caret, self.sel_anchor = self._undo_stack.pop()
        self._layout()
        self._update_preview()
        return True

    def redo_text(self) -> bool:
        if not self.active or not self._redo_stack:
            return False
        self._undo_stack.append((self.text, self.caret, self.sel_anchor))
        self.text, self.caret, self.sel_anchor = self._redo_stack.pop()
        self._layout()
        self._update_preview()
        return True

    def _word_left(self, pos: int) -> int:
        p = max(0, min(len(self.text), pos))
        while p > 0 and self.text[p - 1] in " \t\n":
            p -= 1
        while p > 0 and self.text[p - 1] not in " \t\n":
            p -= 1
        return p

    def _word_right(self, pos: int) -> int:
        n = len(self.text)
        p = max(0, min(n, pos))
        while p < n and self.text[p] not in " \t\n":
            p += 1
        while p < n and self.text[p] in " \t\n":
            p += 1
        return p

    # -- style -----------------------------------------------------------
    def _pick_font(self) -> str:
        path = self.tab.settings.handwriting_font
        if path and Path(path).exists():
            return path
        fonts = fonts_ui.discover_handwriting_fonts()
        return fonts[0][1] if fonts else ""

    def _refresh_font(self) -> None:
        path = self._pick_font()
        self.fontfile = path
        self.family = fonts_ui.register_font(path) if path else "Caveat"
        self._metrics = None
        self._metrics_family = ""

    def _tool_font(self) -> QFontMetricsF:
        return fonts_ui.metrics_for(self.family)

    def _measure(self, text: str, size: float | None = None) -> float:
        if not text:
            return 0.0
        return fonts_ui.text_width(
            self.family, text, size or self.size, bold=self.bold, italic=self.italic
        )

    def _cum_widths(self, text: str, size: float) -> list[float]:
        """Cumulative advance per character using the shared char cache.

        One pass (O(n)) instead of re-measuring every prefix from scratch
        (O(n²)) on each mouse move / caret move.
        """
        widths: list[float] = [0.0]
        total = 0.0
        char_width = fonts_ui.char_width
        family = self.family
        bold = self.bold
        italic = self.italic
        for char in text:
            total += char_width(family, char, size, bold=bold, italic=italic)
            widths.append(total)
        return widths

    def _prefix_width(self, text: str, col: int, size: float) -> float:
        col = max(0, min(col, len(text)))
        if col == 0:
            return 0.0
        if col == len(text):
            return self._measure(text, size)
        return self._measure(text[:col], size)

    def _read_color(self) -> None:
        color = QColor(self.tab.settings.handwriting_color)
        if not color.isValid():
            color = QColor("#1a3fb5")
        self.color = (color.red(), color.green(), color.blue())
        self.opacity = 0.82 if self.tab.settings.handwriting_color.lower() == "#55565c" else 1.0

    def _read_format(self) -> None:
        settings = self.tab.settings
        self.bold = bool(getattr(settings, "handwriting_bold", False))
        self.italic = bool(getattr(settings, "handwriting_italic", False))
        self.underline = bool(getattr(settings, "handwriting_underline", False))
        self.strikeout = bool(getattr(settings, "handwriting_strikeout", False))
        self.highlight = str(getattr(settings, "handwriting_highlight", "") or "")
        align = str(getattr(settings, "handwriting_align", "left") or "left")
        self.align = align if align in {"left", "center", "right"} else "left"
        self.line_spacing = max(0.8, min(3.0, float(getattr(settings, "handwriting_line_spacing", 1.0) or 1.0)))

    def refresh_style(self) -> None:
        self._refresh_font()
        self._read_color()
        self._read_format()
        if self.tab.settings.handwriting_size > 0:
            self.size = max(6.0, min(72.0, float(self.tab.settings.handwriting_size)))
        if self.active:
            self._layout()
            self._update_preview()
            self.tab.message(f"Writing · {self.family} · {self.size:.1f} pt")

    def _initial_size(self, pitch: float) -> float:
        settings = self.tab.settings
        if settings.handwriting_persist_size and settings.handwriting_size > 0:
            return max(6.0, min(72.0, float(settings.handwriting_size)))
        if pitch > 0:
            return max(6.0, min(42.0, pitch * 0.7))
        if settings.handwriting_size > 0:
            return max(6.0, min(72.0, float(settings.handwriting_size)))
        return 14.0

    # -- lifecycle -------------------------------------------------------
    def activate(self) -> None:
        self._refresh_font()
        self._read_color()
        self._read_format()
        self.tab.message("Write: click a line and type · Esc finishes the block (Esc again to leave Write)")

    def deactivate(self) -> None:
        if self.active:
            self._commit()
        else:
            self._blink.stop()
            self._pending = None
            self._pending_text = ""

    def _toggle_caret(self) -> None:
        self.caret_on = not self.caret_on
        if self.active and self.page is not None and 0 <= self.page < len(self.view.pages):
            x, top, bottom = self._caret_xy()
            self.view.pages[self.page].set_caret(
                (x, top, bottom) if self.caret_on else None
            )

    def _clear_preview(self) -> None:
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(
                lines=[], caret=None, strokes=[], shapes=[], selections=[]
            )

    # -- selection helpers -----------------------------------------------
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

    def _selection_rects(self) -> list[tuple[float, float, float, float]]:
        if not self._has_selection():
            return []
        lo, hi = self._selection_range()
        rects: list[tuple[float, float, float, float]] = []
        for row in self.rows:
            r_lo = max(lo, row.start)
            r_hi = min(hi, row.end)
            if r_hi > r_lo:
                c0 = max(0, min(r_lo - row.start, len(row.text)))
                c1 = max(0, min(r_hi - row.start, len(row.text)))
                x0 = row.x + self._measure(row.text[:c0], row.size)
                x1 = row.x + self._measure(row.text[:c1], row.size)
                if x1 <= x0:
                    x1 = x0 + max(3.0, row.size * 0.3)
                y0 = row.y - row.size * 0.9
                y1 = row.y + row.size * 0.25
                rects.append((x0, y0, x1 - x0, y1 - y0))
        return rects

    def _active_hit(self, page: int, x: float, y: float) -> bool:
        if not self.active or page != self.page or not self.rows:
            return False
        for row in self.rows:
            width = max(24.0, self._measure(row.text, row.size))
            right_edge = max(row.x + width + 24.0, min(row.limit, row.x + width + 60.0))
            if (row.x - 12.0 <= x <= right_edge
                    and row.y - row.size * 1.25 <= y <= row.y + row.size * 0.55):
                return True
        return False

    def _index_at(self, x: float, y: float) -> int:
        if not self.rows:
            return 0
        best_row = min(self.rows, key=lambda r: abs((r.y - r.size * 0.35) - y))
        target = x - best_row.x
        if target <= 0 or not best_row.text:
            return max(0, min(len(self.text), best_row.start))
        full_w = self._measure(best_row.text, best_row.size)
        if target >= full_w:
            return max(0, min(len(self.text), best_row.start + len(best_row.text)))
        # Binary search using kerning-accurate prefix widths.
        lo, hi = 0, len(best_row.text)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._measure(best_row.text[:mid], best_row.size) < target:
                lo = mid + 1
            else:
                hi = mid
        best_col = lo
        if lo > 0:
            w_prev = self._measure(best_row.text[: lo - 1], best_row.size)
            w_cur = self._measure(best_row.text[:lo], best_row.size)
            if abs(w_prev - target) < abs(w_cur - target):
                best_col = lo - 1
        return max(0, min(len(self.text), best_row.start + best_col))

    # -- starting & mouse interaction ------------------------------------
    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self.view.setFocus()
        if self.active and page == self.page and self._active_hit(page, point.x(), point.y()):
            idx = self._index_at(point.x(), point.y())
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
        if self.active:
            self._commit()
        target = self.tab.find_write_target(page, point.x(), point.y())
        self._pending = (page, point.x(), point.y())
        lines = self.tab.lines_cache.get(page)
        if target is not None:
            if lines is None:
                self.tab.message("Re-opening your writing…")
                self.tab.request_lines(
                    page, lambda found, p=page, t=target: self._begin_rewrite(p, found, t)
                )
            else:
                self._begin_rewrite(page, lines, target)
            return True
        if lines is None:
            self.tab.message("Detecting answer lines…")
            self.tab.request_lines(page, lambda found, p=page: self._begin(p, found))
        else:
            self._begin(page, lines)
        return True

    def mouse_move(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.active and self._dragging and page == self.page and point is not None:
            self.caret = self._index_at(point.x(), point.y())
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

    def mouse_double_click(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.active and page == self.page and point is not None:
            idx = self._index_at(point.x(), point.y())
            lo = idx
            hi = idx
            while lo > 0 and self.text[lo - 1] not in " \t\n":
                lo -= 1
            while hi < len(self.text) and self.text[hi] not in " \t\n":
                hi += 1
            self.sel_anchor = lo
            self.caret = hi
            self._dragging = False
            self._update_preview()
            return True
        return False

    def _begin_rewrite(self, page: int, lines: list[dict[str, Any]],
                       target: dict[str, Any]) -> None:
        if self.tab.tool is not self:
            return
        data = target.get("data") or {}
        first = (data.get("lines") or [{}])[0]
        anchor_x = float(data.get("box_x0", first.get("x", 40)))
        anchor_y = float(first.get("y", 100))
        self._pending = (page, anchor_x, anchor_y)
        self._begin(page, lines)
        if "box_x0" in data:
            self.free_x0 = float(data["box_x0"])
            self.start_x = float(first.get("x", self.free_x0)) if data.get("align", "left") == "left" else self.free_x0
        if "box_x1" in data:
            self.free_x1 = float(data["box_x1"])
        raw_source = data.get("source_text")
        if isinstance(raw_source, str) and raw_source:
            self.text = raw_source
        else:
            self.text = "\n".join(str(item.get("text", "")) for item in data.get("lines", []))
        # Keystrokes typed while detection was pending land at the end.
        if self._pending_text:
            self.text += self._pending_text
            self._pending_text = ""
        self.caret = len(self.text)
        self.sel_anchor = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.rewrite_target = str(target.get("id") or "") or None
        if hasattr(self.tab, "set_editing_write_id"):
            self.tab.set_editing_write_id(self.rewrite_target, page=page)
        self.size = float(first.get("size", self.size))
        self.fontfile = str(data.get("fontfile") or self.fontfile)
        self.family = fonts_ui.register_font(self.fontfile) if self.fontfile else str(
            data.get("fontname") or self.family
        )
        self.color = tuple(data.get("color") or self.color)
        self.opacity = float(data.get("opacity", self.opacity))
        self.bold = bool(data.get("bold", False))
        self.italic = bool(data.get("italic", False))
        self.underline = bool(data.get("underline", False))
        self.strikeout = bool(data.get("strikeout", False))
        self.highlight = str(data.get("highlight") or "")
        align = str(data.get("align") or "left")
        self.align = align if align in {"left", "center", "right"} else "left"
        self.line_spacing = max(0.8, min(3.0, float(data.get("line_spacing", 1.0) or 1.0)))
        if hasattr(self.tab.main, "sync_writing_controls"):
            color_hex = "#%02x%02x%02x" % tuple(int(c) for c in self.color[:3])
            self.tab.main.sync_writing_controls(
                fontfile=self.fontfile,
                size=self.size,
                color_hex=color_hex,
                bold=self.bold,
                italic=self.italic,
                underline=self.underline,
                strikeout=self.strikeout,
                highlight=self.highlight,
                align=self.align,
                line_spacing=self.line_spacing,
            )
        self._metrics = None
        self._layout()
        self._update_preview()
        self.tab.message("Re-opened your writing — edit, select, or resize and press Esc to save")

    def _begin(self, page: int, lines: list[dict[str, Any]]) -> None:
        if self.tab.tool is not self or self._pending is None:
            return
        pending_page, x, y = self._pending
        self._pending = None
        if page != pending_page:
            return
        buffered = self._pending_text
        self._pending_text = ""
        self.page = page
        self.answer_lines = sorted(lines, key=lambda item: (float(item["y"]), float(item["x0"])))
        chosen = self._nearest(x, y)
        self.text = ""
        self.caret = 0
        self.sel_anchor = None
        self._dragging = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.rewrite_target = None
        self._refresh_font()
        self._read_color()
        self._read_format()
        if chosen is not None:
            self.base_y = float(chosen["y"]) - 1.5
            self.start_x = max(float(chosen["x0"]), min(x, float(chosen["x1"])))
            self.pitch = float(chosen.get("pitch", 0) or 0) or 22.0
            self.size = self._initial_size(self.pitch)
            self.block_lines = [
                item for item in self.answer_lines
                if item.get("block_id") == chosen.get("block_id")
            ]
            self.block_lines.sort(key=lambda item: float(item["y"]))
            self.base_line_index = max(0, self.block_lines.index(chosen))
            self.free_x0 = float(chosen["x0"])
            self.free_x1 = float(chosen["x1"])
        else:
            self.base_y = y
            self.start_x = max(24.0, min(x, self._page_width(page) - 24.0))
            self.pitch = 22.0
            self.size = self._initial_size(0.0)
            self.block_lines = []
            self.base_line_index = 0
            self.free_x0 = 24.0
            self.free_x1 = self._page_width(page) - 24.0
        self.active = True
        self.caret_on = True
        if buffered:
            # Flush what the user typed while the answer lines were detected.
            self.text = buffered
            self.caret = len(buffered)
        self._layout()
        self._update_preview()
        self._blink.start()
        self.tab.status_changed.emit()
        self.tab.message(f"Writing · {self.family} · {self.size:.1f} pt")

    def _page_width(self, page: int) -> float:
        try:
            return float(self.view.pages[page].page_width)
        except IndexError:
            return 595.0

    def _nearest(self, x: float, y: float) -> dict[str, Any] | None:
        from ..analysis.lines import snap_line

        # People click in the writing space *above* a rule as often as on it:
        # prefer the rule just below the click, up to about one pitch away.
        best = snap_line(self.answer_lines, x, y)
        if best is not None:
            return best
        # Second pass: a slightly sloppy click near a ruled line should still
        # follow the lines (wrap onto the next rule) instead of falling back
        # to free-form mode with a page-width wrap.
        best_distance = 26.0
        for line in self.answer_lines:
            if not (float(line["x0"]) - 40.0 <= x <= float(line["x1"]) + 40.0):
                continue
            distance = abs(float(line["y"]) - y)
            if distance < best_distance:
                best = line
                best_distance = distance
        return best

    # -- layout ----------------------------------------------------------
    def _line_geom(self, line_no: int) -> tuple[float, float, float, int, float]:
        if self.block_lines:
            # Start from the rule the user actually clicked, not the first
            # rule of the block; wrapping continues down the detected rules
            # and extrapolates by pitch once they run out.
            index = self.base_line_index + line_no
            if 0 <= index < len(self.block_lines):
                line = self.block_lines[index]
                return (float(line["y"]) - 1.5, float(line["x0"]), float(line["x1"]),
                        self.answer_lines.index(line), float(line.get("pitch", 0) or self.pitch))
            last = self.block_lines[-1]
            extra = index - len(self.block_lines) + 1
            return (float(last["y"]) - 1.5 + self.pitch * self.line_spacing * extra,
                    float(last["x0"]), float(last["x1"]), -1, self.pitch)
        free_pitch = max(self.pitch, self.size * 1.35) * self.line_spacing
        return (self.base_y + free_pitch * line_no,
                self.free_x0 if line_no else self.start_x, self.free_x1, -1, free_pitch)

    def _aligned_x(self, default_x: float, box_x0: float, box_x1: float, text_width: float) -> float:
        if self.align == "center":
            return box_x0 + max(0.0, (box_x1 - box_x0 - text_width) / 2.0)
        if self.align == "right":
            return max(box_x0, box_x1 - text_width)
        return default_x

    def _layout(self) -> None:
        text = self.text
        rows: list[Row] = []
        line_no = 0
        pos = 0
        first = True
        size = self.size
        family = self.family
        bold = self.bold
        italic = self.italic
        if not text:
            y, x0, x1, index, pitch = self._line_geom(0)
            box_x0 = float(self.block_lines[self.base_line_index]["x0"]) if self.block_lines and 0 <= self.base_line_index < len(self.block_lines) else self.free_x0
            x = self._aligned_x(self.start_x, box_x0, x1, 0.0)
            rows.append(Row("", x, y, size, 0, 0, x1, index, pitch))
            self.rows = rows
            return
        char_width = fonts_ui.char_width
        while True:
            eol = text.find("\n", pos)
            para_end = len(text) if eol < 0 else eol
            seg_start = pos
            if seg_start == para_end:
                y, x0, x1, index, pitch = self._line_geom(line_no)
                default_x = self.start_x if first else x0
                box_x0 = x0 if self.block_lines else self.free_x0
                x = self._aligned_x(default_x, box_x0, x1, 0.0)
                rows.append(Row("", x, y, size, pos, pos, x1, index, pitch))
                line_no += 1
                first = False
            while seg_start < para_end:
                y, x0, x1, index, pitch = self._line_geom(line_no)
                default_x = self.start_x if first else x0
                box_x0 = x0 if self.block_lines else self.free_x0
                measure_x = box_x0 if self.align != "left" else default_x
                available = max(8.0, x1 - measure_x)
                end = seg_start
                width = 0.0
                last_space = -1
                while end < para_end:
                    char = text[end]
                    cw = char_width(family, char, size, bold=bold, italic=italic)
                    if width + cw > available and end > seg_start:
                        break
                    width += cw
                    if char == " " or char == "\t":
                        last_space = end + 1
                    end += 1
                if end >= para_end:
                    split = para_end
                elif last_space > seg_start:
                    split = last_space
                else:
                    split = end
                if split <= seg_start:
                    split = min(para_end, seg_start + 1)
                segment = text[seg_start:split]
                leading = len(segment) - len(segment.lstrip(" "))
                visible = segment[leading:]
                vis_width = self._measure(visible, size) if self.align != "left" else 0.0
                x = self._aligned_x(default_x, box_x0, x1, vis_width)
                rows.append(
                    Row(visible, x, y, size, seg_start + leading, split, x1, index, pitch)
                )
                seg_start = split
                line_no += 1
                first = False
            if eol < 0:
                break
            pos = eol + 1
        self.rows = rows

    # -- caret and preview ----------------------------------------------
    def _caret_row(self) -> Row | None:
        if not self.rows:
            return None
        pos = max(0, min(self.caret, len(self.text)))
        chosen = self.rows[0]
        for row in self.rows:
            if row.start <= pos <= row.end:
                chosen = row
                if pos < row.end:
                    break
        return chosen

    def _caret_xy(self) -> tuple[float, float, float]:
        row = self._caret_row()
        if row is None:
            return (self.start_x, self.base_y - self.size, self.base_y)
        col = max(0, min(self.caret - row.start, len(row.text)))
        x = row.x + self._measure(row.text[:col], row.size)
        return (x, row.y - row.size * 0.9, row.y + row.size * 0.25)

    def _update_preview(self) -> None:
        if not self.active or self.page is None:
            return
        preview = []
        for row in self.rows:
            if not row.text:
                continue
            preview.append(
                {
                    "text": row.text,
                    "x": row.x,
                    "y": row.y,
                    "size": row.size,
                    "font_family": self.family,
                    "color": self.color,
                    "opacity": self.opacity,
                    "bold": self.bold,
                    "italic": self.italic,
                    "underline": self.underline,
                    "strikeout": self.strikeout,
                    "highlight": self.highlight,
                }
            )
        x, top, bottom = self._caret_xy()
        caret = (x, top, bottom) if self.caret_on else None
        if 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(
                lines=preview, caret=caret, selections=self._selection_rects()
            )
        self.tab.status_changed.emit()

    def _row_for_caret(self) -> int:
        row = self._caret_row()
        return self.rows.index(row) if row in self.rows else 0

    # -- editing ---------------------------------------------------------
    def _insert(self, text: str) -> None:
        self._record_undo()
        self._delete_selection()
        self.text = self.text[: self.caret] + text + self.text[self.caret:]
        self.caret += len(text)
        self.sel_anchor = None
        self._layout()
        self._update_preview()

    def _delete_before(self, word: bool = False) -> None:
        if self._has_selection():
            self._record_undo()
            self._delete_selection()
            self._layout()
            self._update_preview()
            return
        if self.caret <= 0:
            return
        self._record_undo()
        start = self._word_left(self.caret) if word else self.caret - 1
        self.text = self.text[:start] + self.text[self.caret:]
        self.caret = start
        self._layout()
        self._update_preview()

    def _delete_after(self, word: bool = False) -> None:
        if self._has_selection():
            self._record_undo()
            self._delete_selection()
            self._layout()
            self._update_preview()
            return
        if self.caret >= len(self.text):
            return
        self._record_undo()
        end = self._word_right(self.caret) if word else self.caret + 1
        self.text = self.text[: self.caret] + self.text[end:]
        self._layout()
        self._update_preview()

    def _move_vertical(self, direction: int, extend: bool = False) -> None:
        if extend:
            if self.sel_anchor is None:
                self.sel_anchor = self.caret
        else:
            self.sel_anchor = None
        row_index = self._row_for_caret()
        target_index = row_index + direction
        if target_index < 0 or target_index >= len(self.rows):
            self._update_preview()
            return
        current = self.rows[row_index]
        target = self.rows[target_index]
        cur_col = max(0, min(self.caret - current.start, len(current.text)))
        current_x = current.x + self._measure(current.text[:cur_col], current.size)
        target_x = max(0.0, current_x - target.x)
        if not target.text or target_x <= 0.0:
            pos = 0
        elif target_x >= self._measure(target.text, target.size):
            pos = len(target.text)
        else:
            lo, hi = 0, len(target.text)
            while lo < hi:
                mid = (lo + hi) // 2
                if self._measure(target.text[:mid], target.size) < target_x:
                    lo = mid + 1
                else:
                    hi = mid
            pos = lo
            if lo > 0:
                w_prev = self._measure(target.text[: lo - 1], target.size)
                w_cur = self._measure(target.text[:lo], target.size)
                if abs(w_prev - target_x) < abs(w_cur - target_x):
                    pos = lo - 1
        self.caret = target.start + pos
        self._update_preview()

    def _jump_block(self, direction: int) -> bool:
        if not self.answer_lines:
            return False
        blocks: dict[int, list[dict[str, Any]]] = {}
        for line in self.answer_lines:
            blocks.setdefault(int(line.get("block_id", -1)), []).append(line)
        ordered = sorted(blocks.values(), key=lambda items: float(items[0]["y"]))
        current = None
        if self.block_lines:
            current = next((i for i, items in enumerate(ordered)
                            if float(items[0]["y"]) == float(self.block_lines[0]["y"])), None)
        if current is None:
            return False
        target = current + direction
        if not (0 <= target < len(ordered)):
            return False
        target_line = ordered[target][0]
        self._commit()
        self._pending = (self.page or 0, float(target_line["x0"]) + 2, float(target_line["y"]))
        self._begin(self.page or 0, self.answer_lines)
        return True

    def _change_size(self, delta: float) -> None:
        self.set_size(self.size + delta)

    def set_size(self, new_size: float) -> None:
        self.size = max(6.0, min(72.0, float(new_size)))
        self.tab.settings.handwriting_size = self.size
        if hasattr(self.tab.main, "sync_writing_controls"):
            self.tab.main.sync_writing_controls()
        self._layout()
        self._update_preview()
        self.tab.message(f"Handwriting size {self.size:.1f} pt")

    def _apply_preset(self, index: int) -> None:
        if not (0 <= index < len(INK_PRESETS)):
            return
        _, color, opacity = INK_PRESETS[index]
        self.tab.settings.handwriting_color = color
        self._read_color()
        self.opacity = opacity
        if hasattr(self.tab.main, "sync_writing_controls"):
            self.tab.main.sync_writing_controls()
        self._update_preview()
        self.tab.message(f"Ink: {INK_PRESETS[index][0]}")

    def _copy_active(self) -> None:
        if self._has_selection():
            lo, hi = self._selection_range()
            text = self.text[lo:hi]
        else:
            text = self.text
        if text:
            QGuiApplication.clipboard().setText(text)
            self.tab.message("Copied writing text")

    def _cut_active(self) -> None:
        self._record_undo()
        if self._has_selection():
            lo, hi = self._selection_range()
            text = self.text[lo:hi]
            self._delete_selection()
        else:
            text = self.text
            self.text = ""
            self.caret = 0
            self.sel_anchor = None
        if text:
            QGuiApplication.clipboard().setText(text)
            self._layout()
            self._update_preview()
            self.tab.message("Cut writing text")

    def _paste_active(self) -> None:
        clip = QGuiApplication.clipboard().text()
        if clip:
            self._insert(clip.replace("\r\n", "\n").replace("\r", "\n"))

    def _select_all_active(self) -> None:
        self.sel_anchor = 0
        self.caret = len(self.text)
        self._update_preview()

    def word_char_counts(self) -> tuple[int, int]:
        words = len(self.text.split())
        chars = len(self.text)
        return words, chars

    def insert_text_at_caret(self, snippet: str) -> None:
        if not self.active or not snippet:
            return
        self._insert(snippet)

    def _selected_or_all_lines_span(self) -> tuple[int, int]:
        if self._has_selection():
            lo, hi = self._selection_range()
        else:
            lo = self.text.rfind("\n", 0, self.caret) + 1
            hi_nl = self.text.find("\n", self.caret)
            hi = len(self.text) if hi_nl < 0 else hi_nl
        line_start = self.text.rfind("\n", 0, lo) + 1
        line_end = self.text.find("\n", hi)
        if line_end < 0:
            line_end = len(self.text)
        return line_start, line_end

    def toggle_bullet_list(self) -> None:
        if not self.active:
            return
        self._record_undo()
        lo, hi = self._selected_or_all_lines_span()
        lines = self.text[lo:hi].split("\n")
        all_bullet = all(ln.startswith("• ") for ln in lines)
        new_lines = []
        for ln in lines:
            stripped = re.sub(r"^(• |- |\d+\. )", "", ln)
            new_lines.append(stripped if all_bullet else f"• {stripped}")
        replacement = "\n".join(new_lines)
        self.text = self.text[:lo] + replacement + self.text[hi:]
        self.caret = lo + len(replacement)
        self.sel_anchor = None
        self._layout()
        self._update_preview()

    def toggle_numbered_list(self) -> None:
        if not self.active:
            return
        self._record_undo()
        lo, hi = self._selected_or_all_lines_span()
        lines = self.text[lo:hi].split("\n")
        all_num = all(bool(re.match(r"^\d+\. ", ln)) for ln in lines)
        new_lines = []
        for idx, ln in enumerate(lines, start=1):
            stripped = re.sub(r"^(• |- |\d+\. )", "", ln)
            new_lines.append(stripped if all_num else f"{idx}. {stripped}")
        replacement = "\n".join(new_lines)
        self.text = self.text[:lo] + replacement + self.text[hi:]
        self.caret = lo + len(replacement)
        self.sel_anchor = None
        self._layout()
        self._update_preview()

    def transform_case(self, mode: str) -> None:
        if not self.active:
            return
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
        self._layout()
        self._update_preview()

    def _insert_newline(self) -> None:
        if self._has_selection():
            self._insert("\n")
            return
        line_start = self.text.rfind("\n", 0, self.caret) + 1
        current_line = self.text[line_start:self.caret]
        bullet_match = re.match(r"^(• |- )(.*)$", current_line)
        if bullet_match:
            prefix, rest = bullet_match.groups()
            if not rest.strip():
                self.text = self.text[:line_start] + self.text[self.caret:]
                self.caret = line_start
                self._layout()
                self._update_preview()
                return
            self._insert(f"\n{prefix}")
            return
        num_match = re.match(r"^(\d+)\. (.*)$", current_line)
        if num_match:
            num, rest = num_match.groups()
            if not rest.strip():
                self.text = self.text[:line_start] + self.text[self.caret:]
                self.caret = line_start
                self._layout()
                self._update_preview()
                return
            self._insert(f"\n{int(num) + 1}. ")
            return
        self._insert("\n")

    def _toggle_format_flag(self, attr: str, settings_attr: str, label: str) -> None:
        val = not bool(getattr(self, attr))
        setattr(self, attr, val)
        setattr(self.tab.settings, settings_attr, val)
        if hasattr(self.tab.main, "sync_writing_controls"):
            self.tab.main.sync_writing_controls(**{attr: val})
        self._layout()
        self._update_preview()
        self.tab.message(f"{label} {'on' if val else 'off'}")

    def key_press(self, event: Any) -> bool:
        if not self.active:
            if self._pending is not None:
                # Lines are still being detected (async); buffer printable
                # keys so fast typing never loses its first characters.
                if event.key() == Qt.Key.Key_Escape:
                    self._pending = None
                    self.tab.set_tool_name("select")
                    return True
                mods = event.modifiers()
                chord = bool(mods & (Qt.KeyboardModifier.ControlModifier
                                     | Qt.KeyboardModifier.AltModifier))
                if event.key() == Qt.Key.Key_Backspace:
                    if mods & Qt.KeyboardModifier.ControlModifier:
                        trimmed = self._pending_text.rstrip()
                        cut = max(trimmed.rfind(" "), trimmed.rfind("\n")) + 1
                        self._pending_text = trimmed[:cut]
                    else:
                        self._pending_text = self._pending_text[:-1]
                    return True
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not chord:
                    self._pending_text += "\n"
                    return True
                text = event.text()
                if text and text.isprintable() and not chord:
                    self._pending_text += text
                    return True
                return True  # swallow everything else while starting up
            if event.key() == Qt.Key.Key_Escape:
                self.tab.set_tool_name("select")
                return True
            return False
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if alt and Qt.Key.Key_1 <= key <= Qt.Key.Key_5:
            self._apply_preset(key - Qt.Key.Key_1)
            return True
        if ctrl and shift and key == Qt.Key.Key_Z:
            self.redo_text()
            return True
        if ctrl and key == Qt.Key.Key_Z:
            self.undo_text()
            return True
        if ctrl and key == Qt.Key.Key_Y:
            self.redo_text()
            return True
        if ctrl and key == Qt.Key.Key_BracketRight:  # Ctrl+= stays zoom
            self._change_size(1.0)
            return True
        if ctrl and key == Qt.Key.Key_BracketLeft:
            self._change_size(-1.0)
            return True
        if ctrl and key == Qt.Key.Key_A:
            self._select_all_active()
            return True
        if ctrl and key == Qt.Key.Key_C:
            self._copy_active()
            return True
        if ctrl and key == Qt.Key.Key_X:
            self._cut_active()
            return True
        if ctrl and key == Qt.Key.Key_V:
            self._paste_active()
            return True
        if ctrl and key == Qt.Key.Key_B:
            self._toggle_format_flag("bold", "handwriting_bold", "Bold")
            return True
        if ctrl and key == Qt.Key.Key_I:
            self._toggle_format_flag("italic", "handwriting_italic", "Italic")
            return True
        if ctrl and key == Qt.Key.Key_U:
            self._toggle_format_flag("underline", "handwriting_underline", "Underline")
            return True
        if ctrl and shift and key == Qt.Key.Key_L:
            self.toggle_bullet_list()
            return True
        if key == Qt.Key.Key_Escape:
            if self._has_selection():
                self.sel_anchor = None
                self._update_preview()
                return True
            # First Esc finishes this block but keeps Write mode ready for
            # the next line; a second Esc leaves Write mode.
            self._commit()
            return True
        if key == Qt.Key.Key_Return or key == Qt.Key.Key_Enter:
            self._insert_newline()
            return True
        if key == Qt.Key.Key_Backspace:
            self._delete_before(word=ctrl)
            return True
        if key == Qt.Key.Key_Delete:
            self._delete_after(word=ctrl)
            return True
        if key == Qt.Key.Key_Left:
            if shift:
                if self.sel_anchor is None:
                    self.sel_anchor = self.caret
                self.caret = self._word_left(self.caret) if ctrl else max(0, self.caret - 1)
            elif self._has_selection() and not ctrl:
                lo, _ = self._selection_range()
                self.caret = lo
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
                _, hi = self._selection_range()
                self.caret = hi
                self.sel_anchor = None
            else:
                self.sel_anchor = None
                self.caret = self._word_right(self.caret) if ctrl else min(len(self.text), self.caret + 1)
            self._update_preview()
            return True
        if key == Qt.Key.Key_Home:
            if shift and self.sel_anchor is None:
                self.sel_anchor = self.caret
            elif not shift:
                self.sel_anchor = None
            if ctrl:
                self.caret = 0
            else:
                row = self._caret_row()
                self.caret = row.start if row else 0
            self._update_preview()
            return True
        if key == Qt.Key.Key_End:
            if shift and self.sel_anchor is None:
                self.sel_anchor = self.caret
            elif not shift:
                self.sel_anchor = None
            if ctrl:
                self.caret = len(self.text)
            else:
                row = self._caret_row()
                self.caret = row.end if row else len(self.text)
            self._update_preview()
            return True
        if key == Qt.Key.Key_Up:
            self._move_vertical(-1, extend=shift)
            return True
        if key == Qt.Key.Key_Down:
            self._move_vertical(1, extend=shift)
            return True
        if key == Qt.Key.Key_Tab:
            if not self._jump_block(-1 if shift else 1) and not shift:
                self._insert("    ")
            return True
        if ctrl or alt:
            return False
        text = event.text()
        if text and text.isprintable():
            self._insert(text)
            return True
        return False

    def context_menu(self, page: int | None, point: QPointF | None, global_pos: Any) -> bool:
        if not self.active:
            return False
        menu = QMenu(self.view)
        menu.addAction("Cut", self._cut_active)
        menu.addAction("Copy", self._copy_active)
        menu.addAction("Paste", self._paste_active)
        menu.addAction("Select All", self._select_all_active)
        menu.addSeparator()
        style_menu = menu.addMenu("Style")
        for attr, settings_attr, label in (
            ("bold", "handwriting_bold", "Bold (Ctrl+B)"),
            ("italic", "handwriting_italic", "Italic (Ctrl+I)"),
            ("underline", "handwriting_underline", "Underline (Ctrl+U)"),
            ("strikeout", "handwriting_strikeout", "Strikethrough"),
        ):
            act = style_menu.addAction(
                label,
                lambda checked=False, a=attr, sa=settings_attr, lb=label.split(" ")[0]: self._toggle_format_flag(a, sa, lb),
            )
            act.setCheckable(True)
            act.setChecked(bool(getattr(self, attr)))
        list_menu = menu.addMenu("Lists")
        list_menu.addAction("Bulleted list (Ctrl+Shift+L)", self.toggle_bullet_list)
        list_menu.addAction("Numbered list", self.toggle_numbered_list)
        case_menu = menu.addMenu("Change Case")
        for label, mode in (
            ("Sentence case", "sentence"),
            ("lowercase", "lower"),
            ("UPPERCASE", "upper"),
            ("Capitalize Each Word", "title"),
            ("tOGGLE cASE", "toggle"),
        ):
            case_menu.addAction(label, lambda checked=False, m=mode: self.transform_case(m))
        menu.addSeparator()
        menu.addAction("Increase Font Size (+2 pt)", lambda: self._change_size(2.0))
        menu.addAction("Decrease Font Size (-2 pt)", lambda: self._change_size(-2.0))
        menu.addSeparator()
        menu.addAction("Finish Writing (Esc)", self._commit)
        menu.addAction("Discard Changes", self._cancel)
        menu.exec(global_pos)
        return True

    # -- commit & cancel -------------------------------------------------
    def _cancel(self) -> None:
        if not self.active:
            return
        page = self.page
        self.active = False
        self._blink.stop()
        self._clear_preview()
        self.text = ""
        self.caret = 0
        self.sel_anchor = None
        self._dragging = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.rows = []
        self._pending_text = ""
        self.caret_on = True
        had_rewrite = self.rewrite_target is not None
        self.rewrite_target = None
        if had_rewrite and hasattr(self.tab, "set_editing_write_id"):
            self.tab.set_editing_write_id(None, page=page)
        self.tab.status_changed.emit()

    def _commit(self) -> None:
        if not self.active:
            return
        self.active = False
        self._blink.stop()
        rows = [row for row in self.rows if row.text.strip()]
        raw_source = self.text
        commit_overlay = [
            {
                "text": row.text,
                "x": row.x,
                "y": row.y,
                "size": row.size,
                "font_family": self.family,
                "color": self.color,
                "opacity": self.opacity,
                "bold": self.bold,
                "italic": self.italic,
                "underline": self.underline,
                "strikeout": self.strikeout,
                "highlight": self.highlight,
            }
            for row in rows
        ]
        self._clear_preview()
        target_id = self.rewrite_target
        self.rewrite_target = None
        if hasattr(self.tab, "set_editing_write_id"):
            self.tab.set_editing_write_id(None, rebuild=False)
        if self.page is not None and (rows or target_id):
            if rows and 0 <= self.page < len(self.view.pages):
                # Keep the freshly committed text painted until the worker's
                # updated page image arrives so there is zero vanish/flicker.
                self.view.pages[self.page].set_commit_overlay(commit_overlay)
            lines = [
                {"text": row.text, "x": row.x, "y": row.y, "size": row.size}
                for row in rows
            ]
            rotation = int(self.view.pages[self.page].rotation) if self.view.pages else 0
            if target_id:
                op = rewrite_op(
                    target_id,
                    self.page,
                    lines,
                    self.fontfile,
                    self.family,
                    self.color,
                    self.opacity,
                    rotation,
                    bool(self.tab.settings.handwriting_realism),
                    self._seed,
                    bold=self.bold,
                    italic=self.italic,
                    underline=self.underline,
                    strikeout=self.strikeout,
                    highlight=self.highlight,
                    align=self.align,
                    line_spacing=self.line_spacing,
                    source_text=raw_source if rows else None,
                    box_x0=self.free_x0,
                    box_x1=self.free_x1,
                )
            else:
                op = write_op(
                    self.page,
                    lines,
                    self.fontfile,
                    self.family,
                    self.color,
                    self.opacity,
                    rotation,
                    bool(self.tab.settings.handwriting_realism),
                    self._seed,
                    bold=self.bold,
                    italic=self.italic,
                    underline=self.underline,
                    strikeout=self.strikeout,
                    highlight=self.highlight,
                    align=self.align,
                    line_spacing=self.line_spacing,
                    source_text=raw_source,
                    box_x0=self.free_x0,
                    box_x1=self.free_x1,
                )
            self.tab.push_op(op)
            if self.tab.settings.handwriting_persist_size:
                self.tab.settings.handwriting_size = self.size
        self.text = ""
        self.caret = 0
        self.sel_anchor = None
        self._dragging = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.rows = []
        self._pending_text = ""
        self.caret_on = True
        self.tab.status_changed.emit()
