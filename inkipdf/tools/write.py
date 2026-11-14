"""Direct-Write mode: type straight onto answer lines, no boxes."""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QTimer, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF

from .. import fonts_ui
from ..session.ops import rewrite_op, write_op
from .base import BaseTool

INK_PRESETS = [
    ("Ballpoint blue", "#1a3fb5", 1.0),
    ("Black gel", "#111114", 1.0),
    ("Graphite pencil", "#55565c", 0.82),
    ("Red marking", "#c81e1e", 1.0),
]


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
        self.fontfile = ""
        self.family = "Caveat"
        self.color = (26, 63, 181)
        self.opacity = 1.0
        self.caret_on = True
        self._metrics: QFontMetricsF | None = None
        self._metrics_family = ""
        self._blink = QTimer()
        self._blink.setInterval(540)
        self._blink.timeout.connect(self._toggle_caret)
        self._pending: tuple[int, float, float] | None = None
        self._seed = random.randrange(1, 1_000_000)
        self.rewrite_target: str | None = None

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
        path = self._pick_font()
        if path != self.fontfile:
            self._refresh_font()
        if self._metrics is None or self._metrics_family != self.family:
            font = QFont(self.family)
            font.setPixelSize(100)
            font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            self._metrics = QFontMetricsF(font)
            self._metrics_family = self.family
        return self._metrics

    def _measure(self, text: str, size: float | None = None) -> float:
        if not text:
            return 0.0
        return self._tool_font().horizontalAdvance(text) * (size or self.size) / 100.0

    def _read_color(self) -> None:
        color = QColor(self.tab.settings.handwriting_color)
        if not color.isValid():
            color = QColor("#1a3fb5")
        self.color = (color.red(), color.green(), color.blue())
        self.opacity = 0.82 if self.tab.settings.handwriting_color.lower() == "#55565c" else 1.0

    def refresh_style(self) -> None:
        self._refresh_font()
        self._read_color()
        if self.active:
            self._layout()
            self._update_preview()

    def _initial_size(self, pitch: float) -> float:
        settings = self.tab.settings
        if settings.handwriting_persist_size and settings.handwriting_size > 0:
            return max(5.0, min(72.0, settings.handwriting_size))
        if pitch > 0:
            return max(6.0, min(42.0, pitch * 0.7))
        return 14.0

    # -- lifecycle -------------------------------------------------------
    def activate(self) -> None:
        self._refresh_font()
        self._read_color()
        self.tab.message("Write: click an answer line and type. Esc finishes.")

    def deactivate(self) -> None:
        if self.active:
            self._commit()

    def _toggle_caret(self) -> None:
        self.caret_on = not self.caret_on
        if self.active and self.page is not None and 0 <= self.page < len(self.view.pages):
            x, top, bottom = self._caret_xy()
            self.view.pages[self.page].set_caret(
                (x, top, bottom) if self.caret_on else None
            )

    def _clear_preview(self) -> None:
        if self.page is not None and 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(lines=[], caret=None, strokes=[], shapes=[])

    # -- starting --------------------------------------------------------
    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        if self.active:
            self._commit()
        self.view.setFocus()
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

    def _begin_rewrite(self, page: int, lines: list[dict[str, Any]],
                       target: dict[str, Any]) -> None:
        if self.tab.tool is not self:
            return
        data = target.get("data") or {}
        first = (data.get("lines") or [{}])[0]
        self._pending = (page, float(first.get("x", 40)), float(first.get("y", 100)))
        self._begin(page, lines)
        self.text = "\n".join(str(item.get("text", "")) for item in data.get("lines", []))
        self.caret = len(self.text)
        self.rewrite_target = str(target.get("id") or "") or None
        self.size = float(first.get("size", self.size))
        self.fontfile = str(data.get("fontfile") or self.fontfile)
        self.family = fonts_ui.register_font(self.fontfile) if self.fontfile else str(
            data.get("fontname") or self.family
        )
        self.color = tuple(data.get("color") or self.color)
        self.opacity = float(data.get("opacity", self.opacity))
        self._metrics = None
        self._layout()
        self._update_preview()
        self.tab.message("Re-opened your writing — edit and press Esc to save")

    def _begin(self, page: int, lines: list[dict[str, Any]]) -> None:
        if self.tab.tool is not self or self._pending is None:
            return
        pending_page, x, y = self._pending
        self._pending = None
        if page != pending_page:
            return
        self.page = page
        self.answer_lines = sorted(lines, key=lambda item: (float(item["y"]), float(item["x0"])))
        chosen = self._nearest(x, y)
        self.text = ""
        self.caret = 0
        self.rewrite_target = None
        self._refresh_font()
        self._read_color()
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
        self._layout()
        self._update_preview()
        self._blink.start()
        self.tab.status_changed.emit()
        self.tab.message(f"Writing · {self.family} · {self.size:.0f} pt")

    def _page_width(self, page: int) -> float:
        try:
            return float(self.view.pages[page].page_width)
        except IndexError:
            return 595.0

    def _nearest(self, x: float, y: float) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        best_distance = 15.0
        for line in self.answer_lines:
            if not (float(line["x0"]) - 8 <= x <= float(line["x1"]) + 8):
                continue
            distance = abs(float(line["y"]) - y)
            if distance < best_distance:
                best = line
                best_distance = distance
        return best

    # -- layout ----------------------------------------------------------
    def _line_geom(self, line_no: int) -> tuple[float, float, float, int, float]:
        if self.block_lines and 0 <= line_no < len(self.block_lines):
            line = self.block_lines[line_no]
            return (float(line["y"]) - 1.5, float(line["x0"]), float(line["x1"]),
                    self.answer_lines.index(line), float(line.get("pitch", 0) or self.pitch))
        if self.block_lines:
            last = self.block_lines[-1]
            extra = line_no - len(self.block_lines) + 1
            return (float(last["y"]) - 1.5 + self.pitch * extra,
                    float(last["x0"]), float(last["x1"]), -1, self.pitch)
        return (self.base_y + self.pitch * line_no,
                self.free_x0 if line_no else self.start_x, self.free_x1, -1, self.pitch)

    def _layout(self) -> None:
        text = self.text
        rows: list[Row] = []
        line_no = 0
        pos = 0
        first = True
        if not text:
            y, x0, x1, index, pitch = self._line_geom(0)
            rows.append(Row("", self.start_x, y, self.size, 0, 0, x1, index, pitch))
            self.rows = rows
            return
        while True:
            eol = text.find("\n", pos)
            para_end = len(text) if eol < 0 else eol
            seg_start = pos
            if seg_start == para_end:
                y, x0, x1, index, pitch = self._line_geom(line_no)
                x = self.start_x if first else x0
                rows.append(Row("", x, y, self.size, pos, pos, x1, index, pitch))
                line_no += 1
                first = False
            while seg_start < para_end:
                y, x0, x1, index, pitch = self._line_geom(line_no)
                x = self.start_x if first else x0
                available = max(8.0, x1 - x)
                end = seg_start
                width = 0.0
                last_space = -1
                while end < para_end:
                    char = text[end]
                    char_width = self._measure(char)
                    if width + char_width > available and end > seg_start:
                        break
                    width += char_width
                    if char in " \t":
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
                rows.append(
                    Row(visible, x, y, self.size, seg_start + leading, split, x1, index, pitch)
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
        x = row.x + self._measure(row.text[:col])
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
                }
            )
        x, top, bottom = self._caret_xy()
        caret = (x, top, bottom) if self.caret_on else None
        if 0 <= self.page < len(self.view.pages):
            self.view.pages[self.page].set_preview(lines=preview, caret=caret)

    def _row_for_caret(self) -> int:
        row = self._caret_row()
        return self.rows.index(row) if row in self.rows else 0

    # -- editing ---------------------------------------------------------
    def _insert(self, text: str) -> None:
        self.text = self.text[: self.caret] + text + self.text[self.caret:]
        self.caret += len(text)
        self._layout()
        self._update_preview()

    def _delete_before(self, word: bool = False) -> None:
        if self.caret <= 0:
            return
        if word:
            start = self.caret
            while start > 0 and self.text[start - 1] in " \t\n":
                start -= 1
            while start > 0 and self.text[start - 1] not in " \t\n":
                start -= 1
        else:
            start = self.caret - 1
        self.text = self.text[:start] + self.text[self.caret:]
        self.caret = start
        self._layout()
        self._update_preview()

    def _delete_after(self) -> None:
        if self.caret >= len(self.text):
            return
        self.text = self.text[: self.caret] + self.text[self.caret + 1:]
        self._layout()
        self._update_preview()

    def _move_vertical(self, direction: int) -> None:
        row_index = self._row_for_caret()
        target_index = row_index + direction
        if target_index < 0 or target_index >= len(self.rows):
            return
        current = self.rows[row_index]
        target = self.rows[target_index]
        current_x = current.x + self._measure(current.text[: max(0, self.caret - current.start)])
        best = 0
        best_distance = 1e9
        for index in range(len(target.text) + 1):
            x = target.x + self._measure(target.text[:index])
            distance = abs(x - current_x)
            if distance < best_distance:
                best = index
                best_distance = distance
        self.caret = target.start + best
        self._update_preview()

    def _jump_block(self, direction: int) -> None:
        if not self.answer_lines:
            return
        blocks: dict[int, list[dict[str, Any]]] = {}
        for line in self.answer_lines:
            blocks.setdefault(int(line.get("block_id", -1)), []).append(line)
        ordered = sorted(blocks.values(), key=lambda items: float(items[0]["y"]))
        current = None
        if self.block_lines:
            current = next((i for i, items in enumerate(ordered)
                            if float(items[0]["y"]) == float(self.block_lines[0]["y"])), None)
        if current is None:
            return
        target = current + direction
        if not (0 <= target < len(ordered)):
            return
        target_line = ordered[target][0]
        self._commit()
        self._pending = (self.page or 0, float(target_line["x0"]) + 2, float(target_line["y"]))
        self._begin(self.page or 0, self.answer_lines)

    def _change_size(self, delta: float) -> None:
        self.size = max(6.0, min(72.0, self.size + delta))
        if self.tab.settings.handwriting_persist_size:
            self.tab.settings.handwriting_size = self.size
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
        self._update_preview()
        self.tab.message(f"Ink: {INK_PRESETS[index][0]}")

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
        if alt and Qt.Key.Key_1 <= key <= Qt.Key.Key_4:
            self._apply_preset(key - Qt.Key.Key_1)
            return True
        if ctrl and key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self._change_size(1.0)
            return True
        if ctrl and key == Qt.Key.Key_Minus:
            self._change_size(-1.0)
            return True
        if key == Qt.Key.Key_Escape:
            self._commit()
            self.tab.set_tool_name("select")
            return True
        if key == Qt.Key.Key_Return or key == Qt.Key.Key_Enter:
            self._insert("\n")
            return True
        if key == Qt.Key.Key_Backspace:
            self._delete_before(word=ctrl)
            return True
        if key == Qt.Key.Key_Delete:
            self._delete_after()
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
            row = self._caret_row()
            self.caret = row.start if row else 0
            self._update_preview()
            return True
        if key == Qt.Key.Key_End:
            row = self._caret_row()
            self.caret = row.end if row else len(self.text)
            self._update_preview()
            return True
        if key == Qt.Key.Key_Up:
            self._move_vertical(-1)
            return True
        if key == Qt.Key.Key_Down:
            self._move_vertical(1)
            return True
        if key == Qt.Key.Key_Tab:
            self._jump_block(-1 if shift else 1)
            return True
        if ctrl or alt:
            return False
        text = event.text()
        if text and text.isprintable():
            self._insert(text)
            return True
        return False

    # -- commit ----------------------------------------------------------
    def _commit(self) -> None:
        if not self.active:
            return
        self.active = False
        self._blink.stop()
        self._clear_preview()
        rows = [row for row in self.rows if row.text.strip()]
        if rows and self.page is not None:
            lines = [
                {"text": row.text, "x": row.x, "y": row.y, "size": row.size}
                for row in rows
            ]
            rotation = int(self.view.pages[self.page].rotation) if self.view.pages else 0
            if self.rewrite_target:
                op = rewrite_op(
                    self.rewrite_target,
                    self.page,
                    lines,
                    self.fontfile,
                    self.family,
                    self.color,
                    self.opacity,
                    rotation,
                    bool(self.tab.settings.handwriting_realism),
                    self._seed,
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
                )
            self.tab.push_op(op)
            if self.tab.settings.handwriting_persist_size:
                self.tab.settings.handwriting_size = self.size
        self.text = ""
        self.caret = 0
        self.rows = []
        self.caret_on = True
        self.rewrite_target = None
        self.tab.status_changed.emit()
