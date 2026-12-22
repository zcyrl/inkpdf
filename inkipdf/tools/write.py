"""Direct-Write mode: type straight onto answer lines, no boxes.

The text and layout rules live in ``typing_engine`` and the keyboard handling
in ``typing_base``; this file connects them to the page: where a click starts,
how the text looks, and what is saved when an answer is finished.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QMenu

from .. import fonts_ui
from ..session.ops import Operation, rewrite_op, write_op
from .typing_base import TypingTool, typed_text
from .typing_engine import (Frame, Row, Slot, apply_text_case, caret_row, clean_text,
                            hit, layout, printed_rows)

__all__ = ["INK_PRESETS", "Style", "WriteTool", "apply_text_case"]

INK_PRESETS = [
    ("Ballpoint blue", "#1a3fb5", 1.0),
    ("Black gel", "#111114", 1.0),
    ("Graphite pencil", "#55565c", 0.82),
    ("Red marking", "#c81e1e", 1.0),
    ("Forest green", "#15803d", 1.0),
]

MIN_SIZE, MAX_SIZE = 6.0, 72.0
_FLAGS = ("bold", "italic", "underline", "strikeout")
CASE_MENU = (
    ("Sentence case", "sentence"),
    ("lowercase", "lower"),
    ("UPPERCASE", "upper"),
    ("Capitalize Each Word", "title"),
    ("tOGGLE cASE", "toggle"),
)


def clamp_size(size: float) -> float:
    return max(MIN_SIZE, min(MAX_SIZE, float(size)))


@dataclass(frozen=True)
class Style:
    """How one answer looks.  Read from the settings or from a saved answer."""

    fontfile: str = ""
    family: str = "Caveat"
    size: float = 14.0
    color: tuple[int, int, int] = (26, 63, 181)
    opacity: float = 1.0
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikeout: bool = False
    highlight: str = ""
    align: str = "left"
    line_spacing: float = 1.0

    @classmethod
    def from_settings(cls, settings: Any) -> "Style":
        path = settings.handwriting_font
        if not path or not Path(path).exists():
            fonts = fonts_ui.discover_handwriting_fonts()
            path = fonts[0][1] if fonts else ""
        color = QColor(settings.handwriting_color)
        if not color.isValid():
            color = QColor(INK_PRESETS[0][1])
        opacity = next((alpha for _name, value, alpha in INK_PRESETS
                        if QColor(value) == color), 1.0)
        return cls(
            fontfile=path,
            family=fonts_ui.register_font(path) if path else "Caveat",
            size=clamp_size(settings.handwriting_size or 14.0),
            color=(color.red(), color.green(), color.blue()),
            opacity=opacity,
            highlight=settings.handwriting_highlight or "",
            align=_align(settings.handwriting_align),
            line_spacing=_spacing(settings.handwriting_line_spacing),
            **{flag: bool(getattr(settings, f"handwriting_{flag}")) for flag in _FLAGS},
        )

    @classmethod
    def from_data(cls, data: dict[str, Any]) -> "Style":
        path = str(data.get("fontfile") or "")
        first = (data.get("lines") or [{}])[0]
        color = tuple(int(c) for c in (data.get("color") or (26, 63, 181))[:3])
        return cls(
            fontfile=path,
            family=fonts_ui.register_font(path) if path else str(data.get("fontname") or "Caveat"),
            size=float(first.get("size", 14.0)),
            color=color,  # type: ignore[arg-type]
            opacity=float(data.get("opacity", 1.0)),
            highlight=str(data.get("highlight") or ""),
            align=_align(data.get("align")),
            line_spacing=_spacing(data.get("line_spacing")),
            **{flag: bool(data.get(flag, False)) for flag in _FLAGS},
        )

    @property
    def color_hex(self) -> str:
        return "#%02x%02x%02x" % self.color

    def format_kwargs(self) -> dict[str, Any]:
        return {
            "bold": self.bold, "italic": self.italic, "underline": self.underline,
            "strikeout": self.strikeout, "highlight": self.highlight,
            "align": self.align, "line_spacing": self.line_spacing,
        }

    def layout(self, text: str, frame: Frame) -> list[Row]:
        def advance(char: str) -> float:
            return fonts_ui.char_width(self.family, char, self.size, self.bold, self.italic)

        return layout(text, frame, self.size, advance, self.align, self.line_spacing)

    def painted(self, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Rows with everything PageItem needs to draw them."""
        look = {
            "font_family": self.family, "color": self.color, "opacity": self.opacity,
            "bold": self.bold, "italic": self.italic, "underline": self.underline,
            "strikeout": self.strikeout, "highlight": self.highlight,
        }
        return [{**line, **look} for line in lines]


def _align(value: Any) -> str:
    return str(value) if value in {"left", "center", "right"} else "left"


def _spacing(value: Any) -> float:
    return max(0.8, min(3.0, float(value or 1.0)))


def source_of(data: dict[str, Any]) -> str:
    """The text as typed, with soft wraps undone when they were recorded."""
    source = data.get("source_text")
    if isinstance(source, str) and source:
        return source
    return "\n".join(str(line.get("text", "")) for line in data.get("lines", []))


def open_answer(data: dict[str, Any]) -> tuple[str, Frame, Style]:
    """Text, frame and look of a saved answer, reproducing its rows exactly.

    Answers from before frames were saved also used slightly different letter
    widths, so a row that just fitted then could wrap now.
    """
    text, frame, style = source_of(data), Frame.of(data), Style.from_data(data)
    if isinstance(data.get("frame"), dict):
        return text, frame, style
    saved = [line for line in data.get("lines", []) if str(line.get("text", "")).strip()]
    edge = max((float(line["x"]) + fonts_ui.text_width(
        style.family, str(line["text"]).rstrip(), style.size, style.bold, style.italic) + 0.5
        for line in saved), default=frame.x1)
    if edge > frame.x1:
        frame = replace(frame, x1=edge, slots=[replace(slot, x1=edge) for slot in frame.slots])
    rows = printed_rows(style.layout(text, frame))
    same = len(rows) == len(saved) and all(
        row["text"] == str(line["text"]).strip(" ")
        and abs(row["x"] - float(line["x"])) < 0.6 and abs(row["y"] - float(line["y"])) < 0.6
        for row, line in zip(rows, saved))
    if saved and not same:
        # Better to lose the soft wraps than to move finished writing: pin
        # every row where it was saved.
        text = "\n".join(str(line["text"]).strip(" ") for line in saved)
        slots = [Slot(float(line["y"]), float(line["x"]), max(edge, frame.x1)) for line in saved]
        frame = Frame(min(slot.x0 for slot in slots), slots[0].x1, slots[0].x0, slots[0].y,
                      max(frame.pitch, style.size), slots)
        style = replace(style, align="left", line_spacing=1.0)
    return text, frame, style


def answer_op(page: int, text: str, frame: Frame, style: Style, rotation: int,
              realism: bool, seed: int, target: str | None = None) -> Operation:
    """The operation that stores ``text``; replaces ``target`` when given."""
    lines = printed_rows(style.layout(text, frame))
    args = (page, lines, style.fontfile, style.family, style.color, style.opacity,
            rotation, realism, seed)
    kwargs = dict(style.format_kwargs(), source_text=text if lines else None,
                  box_x0=frame.x0, box_x1=frame.x1)
    op = rewrite_op(target, *args, **kwargs) if target else write_op(*args, **kwargs)
    op.data["frame"] = frame.to_dict()
    return op


class WriteTool(TypingTool):
    name = "write"

    def __init__(self, view: Any, tab: Any) -> None:
        super().__init__(view, tab)
        self.style = Style()
        self.frame = Frame(24.0, 500.0, 40.0, 100.0)
        self.rows: list[Row] = []
        self.rewrite_target: str | None = None
        self._saved: tuple[str, Style] | None = None   # answer as it was opened
        self._goal_x: float | None = None              # column kept by Up/Down
        self._seed = 0
        self._warned = False
        # A click whose answer lines are still being detected, and the keys
        # typed meanwhile.
        self._pending: tuple[int, float, float] | None = None
        self._pending_text = ""

    # -- style -----------------------------------------------------------
    @property
    def size(self) -> float:
        return self.style.size

    @property
    def bold(self) -> bool:
        return self.style.bold

    @property
    def italic(self) -> bool:
        return self.style.italic

    @property
    def underline(self) -> bool:
        return self.style.underline

    @property
    def highlight(self) -> str:
        return self.style.highlight

    @property
    def align(self) -> str:
        return self.style.align

    @property
    def line_spacing(self) -> float:
        return self.style.line_spacing

    @property
    def color(self) -> tuple[int, int, int]:
        return self.style.color

    def _measure(self, text: str) -> float:
        return fonts_ui.text_width(self.style.family, text, self.size, self.bold, self.italic)

    def refresh_style(self, *names: str) -> None:
        """Take the named properties from the settings (all when none given).

        Only what the user just changed may move over: making a reopened
        green answer bold must not also repaint it in today's ink colour.
        """
        new = Style.from_settings(self.tab.settings)
        if names and self.active:
            wanted = set(names)
            if "fontfile" in wanted:
                wanted.add("family")
            if "color" in wanted:
                wanted.add("opacity")
            new = replace(self.style, **{name: getattr(new, name) for name in wanted})
        self.style = new
        if self.active:
            self._changed()
            self.tab.message(f"Writing · {self.style.family} · {self.size:g} pt")

    def _sync_toolbar(self, style: Style) -> None:
        self.tab.main.sync_writing_controls(
            fontfile=style.fontfile, size=style.size, color_hex=style.color_hex,
            **style.format_kwargs(),
        )

    def set_size(self, size: float) -> None:
        self.tab.settings.handwriting_size = clamp_size(size)
        self.refresh_style("size")
        self._sync_toolbar(self.style)

    def _toggle_flag(self, flag: str) -> None:
        value = not getattr(self.style, flag)
        setattr(self.tab.settings, f"handwriting_{flag}", value)
        self.refresh_style(flag)
        self._sync_toolbar(self.style)
        self.tab.message(f"{flag.capitalize()} {'on' if value else 'off'}")

    def _apply_preset(self, index: int) -> None:
        label, color, _opacity = INK_PRESETS[index]
        self.tab.settings.handwriting_color = color
        self.refresh_style("color")
        self._sync_toolbar(self.style)
        self.tab.message(f"Ink: {label}")

    def toggle_bullet_list(self) -> None:
        self._set_list("bullet")

    def toggle_numbered_list(self) -> None:
        self._set_list("number")

    def _set_list(self, mode: str) -> None:
        if self.active:
            self.buffer.set_list(mode)
            self._changed()

    # -- lifecycle -------------------------------------------------------
    def activate(self) -> None:
        self.style = Style.from_settings(self.tab.settings)
        self.tab.message("Write: click a line and type · Esc finishes the answer "
                         "(Esc again to leave Write)")

    def deactivate(self) -> None:
        self._pending = None
        self._pending_text = ""
        self._commit()

    def begin_at(self, page: int, x: float, y: float) -> None:
        """Start an answer at a point, following a printed line if one is near."""
        self._pending = (page, x, y)
        self._pending_text = ""
        self.view.set_text_input(True)
        if page not in self.tab.lines_cache:
            self.tab.message("Finding the answer lines…")
        self.tab.request_lines(page, lambda found, p=page: self._begin(p, found))

    def _begin(self, page: int, lines: list[dict[str, Any]]) -> None:
        if self.tab.tool is not self or self._pending is None or self._pending[0] != page:
            return
        _page, x, y = self._pending
        self._pending = None
        self.page = page
        item = self._page_item()
        chosen = self._nearest(lines, x, y)
        if chosen is not None:
            frame = Frame.on_rules(lines, chosen, x)
        else:
            frame = Frame.free(x, y, item.page_width if item else 595.0)
        style = Style.from_settings(self.tab.settings)
        if not self.tab.settings.handwriting_persist_size and chosen is not None:
            style = replace(style, size=max(MIN_SIZE, min(42.0, frame.pitch * 0.7)))
        self._open(page, "", frame, style)

    def _begin_rewrite(self, page: int, target: dict[str, Any],
                       at: tuple[float, float] | None = None) -> None:
        """Reopen a saved answer exactly where it is."""
        data = target.get("data") or {}
        self._pending = None
        self._pending_text = ""
        self.rewrite_target = str(target["id"])
        text, frame, style = open_answer(data)
        self._open(page, text, frame, style)
        self._saved = (text, style)
        self._seed = int(data.get("seed", self._seed))
        self.tab.set_editing_write_id(self.rewrite_target, page=page)
        self._sync_toolbar(style)
        if at is not None:
            position, upstream = self._hit(*at)
            self._move(position, upstream=upstream)
        self.tab.message("Editing your answer · Esc saves it")

    def _open(self, page: int, text: str, frame: Frame, style: Style) -> None:
        self.page = page
        self.frame = frame
        self.style = style
        self._seed = random.randrange(1, 1_000_000)
        self._warned = False
        self._goal_x = None
        self._saved = None
        self.buffer.reset(text)
        early, self._pending_text = self._pending_text, ""
        if early:
            # Typed while the answer lines were still being detected.
            self.buffer.insert(early)
        self.active = True
        self._start_caret()
        self._changed()
        self.tab.status_changed.emit()     # at once: this disarms the letter shortcuts
        self.tab.message(f"Writing · {style.family} · {style.size:g} pt")

    @staticmethod
    def _nearest(lines: list[dict[str, Any]], x: float, y: float) -> dict[str, Any] | None:
        from ..analysis.lines import snap_line

        # People click in the writing space above a rule as often as on it.
        best = snap_line(lines, x, y)
        if best is not None:
            return best
        # A slightly sloppy click should still follow the lines.
        near = [line for line in lines
                if float(line["x0"]) - 40.0 <= x <= float(line["x1"]) + 40.0
                and abs(float(line["y"]) - y) < 26.0]
        return min(near, key=lambda line: abs(float(line["y"]) - y), default=None)

    # -- geometry --------------------------------------------------------
    def _layout(self) -> None:
        text = self.text
        if self.preedit:
            text = text[:self.caret] + self.preedit + text[self.caret:]
        self.rows = self.style.layout(text, self.frame)

    def _caret_xy(self) -> tuple[float, float, float]:
        position = self.caret + len(self.preedit)
        row = self.rows[caret_row(self.rows, position, self.buffer.upstream)]
        return row.x_at(position), row.y - row.size * 0.9, row.y + row.size * 0.25

    def _hit(self, x: float, y: float) -> tuple[int, bool]:
        return hit(self.rows, x, y)

    def _active_hit(self, page: int, x: float, y: float) -> bool:
        if not self.active or page != self.page:
            return False
        for row in self.rows:
            right = row.x + max(24.0, row.width) + 60.0
            if (row.x - 12.0 <= x <= right
                    and row.y - row.size * 1.25 <= y <= row.y + row.size * 0.55):
                return True
        return False

    def _selection_rects(self) -> list[tuple[float, float, float, float]]:
        lo, hi = self.buffer.selection()
        if self.preedit:
            lo, hi = self.caret, self.caret + len(self.preedit)
        rects = []
        for row in self.rows:
            if lo == hi or row.end < lo or row.start >= hi:
                continue
            x0, x1 = row.x_at(max(lo, row.start)), row.x_at(min(hi, row.end))
            if hi > row.end and not row.wrapped:
                x1 += row.size * 0.3     # show that the line break is selected
            if x1 > x0:
                rects.append((x0, row.y - row.size * 0.9, x1 - x0, row.size * 1.15))
        return rects

    def _refresh(self) -> None:
        if not self.active:
            return
        self._layout()
        item = self._page_item()
        if item is not None:
            item.set_preview(
                lines=self.style.painted(printed_rows(self.rows)),
                caret=self._caret_xy() if self.caret_on else None,
                selections=self._selection_rects(),
            )
        self.tab.typing_changed()

    # -- editing ---------------------------------------------------------
    def _accepts(self, text: str) -> bool:
        """Refuse text that would run off the bottom of the page unseen."""
        item = self._page_item()
        if item is None or not self.rows:
            return True
        lo, hi = self.buffer.selection()
        after = self.text[:lo] + clean_text(text) + self.text[hi:]
        last = self.style.layout(after, self.frame)[-1].y
        bottom = float(item.page_height) - 3.0
        if last > bottom and last > self.rows[-1].y + 0.5:
            self.tab.message("No room left on this page — start higher up, "
                             "use a smaller size, or carry on on another page")
            return False
        return True

    def _changed(self, follow: bool = True) -> None:
        super()._changed(follow)
        past = self.frame.rows_past_rules(self.rows)
        if past and not self._warned:
            self.tab.message("Past the last answer line")
        self._warned = bool(past)

    def _move(self, position: int, extend: bool = False, upstream: bool = False) -> None:
        self._goal_x = None
        super()._move(position, extend, upstream)

    def _row_edge(self, end: bool) -> tuple[int, bool]:
        row = self.rows[caret_row(self.rows, self.caret, self.buffer.upstream)]
        if not end:
            return row.start, False
        position = row.last_position()
        return position, row.wrapped and position == row.end

    def _move_vertical(self, direction: int, extend: bool) -> None:
        index = caret_row(self.rows, self.caret, self.buffer.upstream) + direction
        if index < 0 or index >= len(self.rows):
            self._move(0 if index < 0 else len(self.text), extend)
            return
        goal = self._goal_x if self._goal_x is not None else self._caret_xy()[0]
        row = self.rows[index]
        position = min(row.position_at(goal), row.last_position())
        self._move(position, extend, row.wrapped and position == row.end)
        self._goal_x = goal      # keep the column across short rows

    def _type(self, text: str) -> None:
        self._goal_x = None
        super()._type(text)

    def _enter(self) -> None:
        if self._accepts("\n"):
            self.buffer.newline()
            self._goal_x = None
            self._changed()

    def _escape(self) -> None:
        # First Esc finishes the answer but keeps Write mode ready for the
        # next line; a second Esc leaves Write mode.
        self._commit()

    def _tab_key(self, backwards: bool) -> None:
        if not self._jump_block(-1 if backwards else 1) and not backwards:
            self._insert("    ")

    def _jump_block(self, direction: int) -> bool:
        """Tab / Shift+Tab: go to the next / previous group of answer lines."""
        page = self.page
        blocks: dict[int, dict[str, Any]] = {}
        for line in self.tab.lines_cache.get(page, []):
            first = blocks.get(int(line["block_id"]))
            if first is None or float(line["y"]) < float(first["y"]):
                blocks[int(line["block_id"])] = line
        ordered = sorted(blocks.values(), key=lambda line: (float(line["y"]), float(line["x0"])))
        here = self.frame.base_y + 2.0
        if direction > 0:
            # The current block starts at or above the caret's first row.
            options = [line for line in ordered if float(line["y"]) > here
                       and not any(abs(slot.y + 1.5 - float(line["y"])) < 1.0
                                   for slot in self.frame.slots)]
        else:
            options = [line for line in reversed(ordered) if float(line["y"]) < here - 1.0]
        if not options or page is None:
            return False
        x, y = float(options[0]["x0"]) + 2.0, float(options[0]["y"]) - 4.0
        self._commit()
        self.start_at(page, x, y)
        return True

    def _extra_key(self, key: int, ctrl: bool, alt: bool, shift: bool) -> bool:
        Key = Qt.Key
        if alt and not ctrl and Key.Key_1 <= key <= Key.Key_5:
            self._apply_preset(key - Key.Key_1)
        elif not ctrl or alt:
            return False
        elif key == Key.Key_BracketRight:     # Ctrl+= stays zoom
            self.set_size(self.size + 1.0)
        elif key == Key.Key_BracketLeft:
            self.set_size(self.size - 1.0)
        elif key == Key.Key_B:
            self._toggle_flag("bold")
        elif key == Key.Key_I:
            self._toggle_flag("italic")
        elif key == Key.Key_U:
            self._toggle_flag("underline")
        elif key == Key.Key_L and shift:
            self.toggle_bullet_list()
        elif key in (Key.Key_Return, Key.Key_Enter):
            self._commit()
        else:
            return False
        return True

    def key_press(self, event: Any) -> bool:
        if self.active:
            return super().key_press(event)
        key = event.key()
        if self._pending is None:
            if key == Qt.Key.Key_Escape:
                self.tab.set_tool_name("select")
                return True
            return False
        # Lines are still being detected: keep what is typed meanwhile.
        text = typed_text(event)
        if key == Qt.Key.Key_Escape:
            self._pending = None
            self._pending_text = ""
            self.view.set_text_input(False)
        elif key == Qt.Key.Key_Backspace:
            self._pending_text = self._pending_text[:-1]
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._pending_text += "\n"
        elif text:
            self._pending_text += text
        return True

    def input_method(self, preedit: str, commit: str, replace_from: int, replace_length: int) -> None:
        if not self.active and self._pending is not None:
            self._pending_text += commit
            return
        super().input_method(preedit, commit, replace_from, replace_length)

    # -- mouse -----------------------------------------------------------
    def start_at(self, page: int, x: float, y: float) -> None:
        """Reopen the answer at a point, or start a new one there."""
        target = self.tab.find_write_target(page, x, y)
        if target is not None:
            self._begin_rewrite(page, target, (x, y))
        else:
            self.begin_at(page, x, y)

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self.view.setFocus()
        self._goal_x = None
        if self._active_hit(page, point.x(), point.y()):
            self._press_in_text(point, event)
            return True
        self._commit()
        self.start_at(page, point.x(), point.y())
        return True

    def mouse_double_click(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if self.active and page == self.page and point is not None:
            self._select_word_at(point)
            return True
        return False

    def context_menu(self, page: int | None, point: QPointF | None, global_pos: Any) -> bool:
        if not self.active:
            return False
        menu = QMenu(self.view)
        cut = menu.addAction("Cut", self._cut_active)
        cut.setEnabled(self.buffer.has_selection)
        menu.addAction("Copy", self._copy_active)
        menu.addAction("Paste", self._paste_active)
        menu.addAction("Select All", self._select_all_active)
        menu.addSeparator()
        style_menu = menu.addMenu("Style")
        for flag, label in (("bold", "Bold (Ctrl+B)"), ("italic", "Italic (Ctrl+I)"),
                            ("underline", "Underline (Ctrl+U)"), ("strikeout", "Strikethrough")):
            action = style_menu.addAction(label, lambda checked=False, f=flag: self._toggle_flag(f))
            action.setCheckable(True)
            action.setChecked(getattr(self.style, flag))
        list_menu = menu.addMenu("Lists")
        list_menu.addAction("Bulleted list (Ctrl+Shift+L)", self.toggle_bullet_list)
        list_menu.addAction("Numbered list", self.toggle_numbered_list)
        case_menu = menu.addMenu("Change Case")
        for label, mode in CASE_MENU:
            case_menu.addAction(label, lambda checked=False, m=mode: self.transform_case(m))
        menu.addSeparator()
        menu.addAction("Increase Font Size (+2 pt)", lambda: self.set_size(self.size + 2.0))
        menu.addAction("Decrease Font Size (-2 pt)", lambda: self.set_size(self.size - 2.0))
        menu.addSeparator()
        menu.addAction("Finish Writing (Esc)", self._commit)
        menu.addAction("Discard Changes", self._cancel)
        menu.exec(global_pos)
        return True

    # -- finishing -------------------------------------------------------
    def draft_op(self) -> Operation | None:
        """The open answer as it would be saved now, or None if unchanged."""
        if not self.active or self.page is None:
            return None
        if self._saved == (self.text, self.style):
            return None
        if not self.text.strip() and self.rewrite_target is None:
            return None
        item = self._page_item()
        return answer_op(
            self.page, self.text, self.frame, self.style,
            int(item.rotation) if item else 0,
            bool(self.tab.settings.handwriting_realism), self._seed, self.rewrite_target,
        )

    def _close(self) -> None:
        item = self._page_item()
        if item is not None:
            item.set_preview(lines=[], caret=None, selections=[])
        reopened = self.rewrite_target is not None
        self.active = False
        self.rewrite_target = None
        self._saved = None
        self.rows = []
        self.buffer.reset()
        self._stop_caret()
        if reopened:
            # The toolbar showed the reopened answer's look; go back to ours.
            self.style = Style.from_settings(self.tab.settings)
            self._sync_toolbar(self.style)
        self.tab.status_changed.emit()

    def _cancel(self) -> None:
        """Throw away what was typed; a reopened answer stays as it was."""
        if not self.active:
            return
        page, target = self.page, self.rewrite_target
        self._close()
        if target is not None:
            self.tab.set_editing_write_id(None, page=page)

    def _commit(self) -> None:
        if not self.active:
            return
        self.preedit = ""
        self._layout()
        op = self.draft_op()
        page, target = self.page, self.rewrite_target
        painted = self.style.painted(printed_rows(self.rows))
        self._close()
        item = self._page_item()
        if item is not None and painted and (op is not None or target is not None):
            # Keep the text on screen until the re-rendered page arrives.
            item.set_commit_overlay(painted)
        if op is not None:
            self.tab.set_editing_write_id(None, rebuild=False)
            self.tab.push_op(op)
        elif target is not None:
            self.tab.set_editing_write_id(None, page=page)
