"""Text editing and line layout for the typing tools, free of any Qt code.

Three small pieces:

``TextBuffer``
    The text, the caret, the selection and undo.  Knows nothing about pages.
``Frame``
    *Where* text may go on a page: the ruled lines it follows, or a free box.
    It is saved with every answer, so reopening one puts each row back exactly
    where it was instead of guessing the lines again.
``layout``
    Pure function: text + frame + size -> positioned rows.

All geometry is in PDF points, y grows downward, and ``y`` is a text baseline.
"""

from __future__ import annotations

import math
import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

# Letters sit slightly above the printed rule instead of touching it.
RULE_GAP = 1.5
PAGE_MARGIN = 24.0
DEFAULT_PITCH = 22.0
# A click this close to the start of a rule means "start of the line".
LINE_START_SNAP = 28.0
# Never start so far right that not even a short word fits.
MIN_FIRST_ROW = 60.0

_WORD = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*")
_LIST_PREFIX = re.compile(r"^( *)(• |- |(\d+)([.)]) )")
_ZWJ = "\u200d"


# -- text helpers --------------------------------------------------------
def clean_text(text: str, multiline: bool = True) -> str:
    """Make pasted or composed text safe to lay out and embed in a PDF."""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n")
    out: list[str] = []
    for char in text:
        if char in "\n\r\x0b\x0c\x85\u2028\u2029":
            out.append("\n" if multiline else " ")
        elif char == "\t":
            out.append("    ")
        elif char == _ZWJ:
            out.append(char)
        elif unicodedata.category(char) == "Zs":
            out.append(" ")
        elif unicodedata.category(char) in {"Cc", "Cf", "Cs", "Co", "Cn"}:
            continue
        else:
            out.append(char)
    return "".join(out)


def apply_text_case(text: str, mode: str) -> str:
    """Transform ``text`` according to a Word-style Change Case mode."""
    if mode == "lower":
        return text.lower()
    if mode == "upper":
        return text.upper()
    if mode == "title":
        return _WORD.sub(lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), text)
    if mode == "toggle":
        return text.swapcase()
    # "sentence": capitalise the first letter and letters after . ! ? or a newline.
    chars = list(text.lower())
    capitalise = True
    for index, char in enumerate(chars):
        if capitalise and char.isalpha():
            chars[index] = char.upper()
            capitalise = False
        elif char in ".!?\n":
            capitalise = True
        elif not char.isspace() and char not in "\"'(•-":
            capitalise = False
    return "".join(chars)


def toggle_list(lines: list[str], mode: str) -> list[str]:
    """Add bullets/numbers to every line, or remove them if all have them."""
    def matches(line: str) -> bool:
        found = _LIST_PREFIX.match(line)
        return bool(found) and (found.group(3) is not None) == (mode == "number")

    remove = all(matches(line) for line in lines)
    out = []
    for number, line in enumerate(lines, start=1):
        found = _LIST_PREFIX.match(line)
        indent = found.group(1) if found else ""
        body = line[found.end():] if found else line
        prefix = "" if remove else (f"{number}. " if mode == "number" else "• ")
        out.append(indent + prefix + body)
    return out


def _extends_previous(char: str) -> bool:
    return (unicodedata.combining(char) != 0
            or char == _ZWJ
            or "\ufe00" <= char <= "\ufe0f"
            or "\U0001f3fb" <= char <= "\U0001f3ff")


# -- the text buffer -----------------------------------------------------
class TextBuffer:
    """Editable text with a caret, a selection and word-sized undo steps."""

    UNDO_LIMIT = 500

    def __init__(self, text: str = "", multiline: bool = True) -> None:
        self.multiline = multiline
        self.reset(text)

    def reset(self, text: str = "") -> None:
        self.text = text
        self.caret = len(text)
        self.anchor: int | None = None
        # At a soft wrap one position is both "end of this row" and "start of
        # the next"; ``upstream`` says the caret belongs to the earlier row.
        self.upstream = False
        self._undo: list[tuple[str, int, int | None]] = []
        self._redo: list[tuple[str, int, int | None]] = []
        self._group = ""

    # selection
    @property
    def has_selection(self) -> bool:
        return self.anchor is not None and self.anchor != self.caret

    def selection(self) -> tuple[int, int]:
        if not self.has_selection:
            return self.caret, self.caret
        return min(self.anchor, self.caret), max(self.anchor, self.caret)  # type: ignore[type-var]

    def selected_text(self) -> str:
        lo, hi = self.selection()
        return self.text[lo:hi]

    def select(self, anchor: int, caret: int) -> None:
        size = len(self.text)
        self.anchor = max(0, min(size, anchor))
        self.caret = max(0, min(size, caret))
        self.upstream = False
        self._group = ""

    def move_to(self, position: int, extend: bool = False, upstream: bool = False) -> None:
        if extend:
            if self.anchor is None:
                self.anchor = self.caret
        else:
            self.anchor = None
        self.caret = max(0, min(len(self.text), position))
        self.upstream = upstream
        self._group = ""

    # positions
    def left_of(self, position: int) -> int:
        position = max(0, position - 1)
        while position > 0 and (_extends_previous(self.text[position])
                                or self.text[position - 1] == _ZWJ):
            position -= 1
        return position

    def right_of(self, position: int) -> int:
        size = len(self.text)
        position = min(size, position + 1)
        while position < size and (_extends_previous(self.text[position])
                                   or self.text[position - 1] == _ZWJ):
            position += 1
        return position

    def word_left(self, position: int) -> int:
        while position > 0 and self.text[position - 1].isspace():
            position -= 1
        while position > 0 and not self.text[position - 1].isspace():
            position -= 1
        return position

    def word_right(self, position: int) -> int:
        size = len(self.text)
        while position < size and not self.text[position].isspace():
            position += 1
        while position < size and self.text[position].isspace():
            position += 1
        return position

    def word_at(self, position: int) -> tuple[int, int]:
        """The word under ``position`` without its surrounding punctuation."""
        lo, hi = self.paragraph_at(position)
        for match in _WORD.finditer(self.text, lo, hi):
            if match.start() <= position <= match.end():
                return match.start(), match.end()
        return position, min(hi, position + 1)

    def paragraph_at(self, position: int) -> tuple[int, int]:
        start = self.text.rfind("\n", 0, position) + 1
        end = self.text.find("\n", position)
        return start, len(self.text) if end < 0 else end

    # editing
    def _replace(self, lo: int, hi: int, new: str, group: str = "") -> None:
        """Every change goes through here, so every change can be undone."""
        if not group or group != self._group:
            self._undo.append((self.text, self.caret, self.anchor))
            del self._undo[:-self.UNDO_LIMIT]
        self._group = group
        self._redo.clear()
        self.text = self.text[:lo] + new + self.text[hi:]
        self.caret = lo + len(new)
        self.anchor = None
        self.upstream = False

    def insert(self, text: str) -> None:
        """Insert as one undo step (paste, symbols, newline)."""
        text = clean_text(text, self.multiline)
        if text or self.has_selection:
            self._replace(*self.selection(), text)

    def type(self, text: str) -> None:
        """Insert typed characters; one undo step per word."""
        text = clean_text(text, self.multiline)
        if not text:
            return
        lo, hi = self.selection()
        starts_word = not text[0].isspace() and (lo == 0 or self.text[lo - 1].isspace())
        if starts_word or lo != hi:
            self._group = ""
        self._replace(lo, hi, text, "type")
        # A combining accent typed after its letter joins it.
        joined = unicodedata.normalize("NFC", self.text[:self.caret])
        if len(joined) != self.caret:
            self.text = joined + self.text[self.caret:]
            self.caret = len(joined)

    def delete(self, forward: bool = False, word: bool = False) -> bool:
        lo, hi = self.selection()
        if lo == hi:
            if forward:
                hi = self.word_right(hi) if word else self.right_of(hi)
            else:
                lo = self.word_left(lo) if word else self.left_of(lo)
            if lo == hi:
                return False
            group = "" if word else ("del" if forward else "back")
        else:
            group = ""
        self._replace(lo, hi, "", group)
        return True

    def newline(self) -> None:
        """Enter: continues lists, and leaves a list from an empty item."""
        if not self.multiline:
            return
        if self.has_selection:
            self.insert("\n")
            return
        start, end = self.paragraph_at(self.caret)
        found = _LIST_PREFIX.match(self.text[start:end])
        if found is None or self.caret < start + found.end():
            self.insert("\n")
            return
        if not self.text[start + found.end():end].strip():
            self._replace(start, end, "")
            return
        indent, marker, number, dot = found.groups()
        prefix = f"{int(number) + 1}{dot} " if number else marker
        self.insert(f"\n{indent}{prefix}")

    def set_list(self, mode: str) -> None:
        lo, hi = self.selection()
        start = self.paragraph_at(lo)[0]
        end = self.paragraph_at(hi)[1]
        self._replace(start, end, "\n".join(toggle_list(self.text[start:end].split("\n"), mode)))

    def change_case(self, mode: str) -> None:
        selected = self.has_selection
        caret = self.caret
        lo, hi = self.selection() if selected else (0, len(self.text))
        changed = apply_text_case(self.text[lo:hi], mode)
        self._replace(lo, hi, changed)
        if selected:
            self.anchor = lo
        else:
            self.caret = min(caret, len(self.text))

    def _swap(self, source: list, target: list) -> bool:
        if not source:
            return False
        target.append((self.text, self.caret, self.anchor))
        self.text, self.caret, self.anchor = source.pop()
        self.upstream = False
        self._group = ""
        return True

    def undo(self) -> bool:
        return self._swap(self._undo, self._redo)

    def redo(self) -> bool:
        return self._swap(self._redo, self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)


# -- where text goes -----------------------------------------------------
@dataclass(frozen=True)
class Slot:
    """One baseline that can hold a row of text."""

    y: float
    x0: float
    x1: float


@dataclass
class Frame:
    x0: float                 # box used for centre/right alignment
    x1: float                 # right edge where text wraps
    start_x: float            # where the first row starts
    base_y: float             # first baseline
    pitch: float = DEFAULT_PITCH
    slots: list[Slot] = field(default_factory=list)  # empty = free writing

    @property
    def ruled(self) -> bool:
        return bool(self.slots)

    @classmethod
    def free(cls, x: float, y: float, page_width: float) -> "Frame":
        x1 = page_width - PAGE_MARGIN
        start = max(PAGE_MARGIN, min(x, x1 - MIN_FIRST_ROW))
        return cls(PAGE_MARGIN, x1, start, y)

    @classmethod
    def on_rules(cls, lines: Iterable[dict[str, Any]], chosen: dict[str, Any],
                 x: float) -> "Frame":
        """Follow the printed rules from ``chosen`` down through its block."""
        x0, x1, y = float(chosen["x0"]), float(chosen["x1"]), float(chosen["y"])
        slots = [Slot(y - RULE_GAP, x0, x1)]
        below = sorted(
            (line for line in lines
             if line.get("block_id") == chosen.get("block_id") and float(line["y"]) > y),
            key=lambda line: float(line["y"]),
        )
        for line in below:
            lx0, lx1, ly = float(line["x0"]), float(line["x1"]), float(line["y"])
            overlaps = min(lx1, x1) - max(lx0, x0) > 0
            if overlaps and ly - RULE_GAP - slots[-1].y > 4.0:
                slots.append(Slot(ly - RULE_GAP, lx0, lx1))
        start = max(x0, min(x, x1 - MIN_FIRST_ROW))
        if start - x0 < LINE_START_SNAP:
            start = x0
        pitch = float(chosen.get("pitch", 0) or 0) or DEFAULT_PITCH
        return cls(x0, x1, start, slots[0].y, pitch, slots)

    @classmethod
    def from_rows(cls, data: dict[str, Any]) -> "Frame":
        """Rebuild a frame for answers saved before frames were stored."""
        rows = data.get("lines") or [{}]
        first = rows[0]
        ys = [float(row.get("y", 100.0)) for row in rows]
        gaps = [b - a for a, b in zip(ys, ys[1:]) if b - a > 1.0]
        size = float(first.get("size", 14.0))
        # ``slot`` skips rules for double spacing, so recover the single pitch.
        step = max(1, int(float(data.get("line_spacing", 1.0) or 1.0) + 0.25))
        pitch = (min(gaps) if gaps else free_pitch(size, 1.0) * step) / step
        source = str(data.get("source_text") or "")
        blank = len(source) - len(source.lstrip("\n"))
        top = ys[0] - blank * step * pitch
        # The first row may start mid-line; the others show the real left edge.
        x0 = float(data.get("box_x0", min(float(row.get("x", 40.0)) for row in rows)))
        x1 = float(data.get("box_x1", x0 + 450.0))
        last = max(0, round((ys[-1] - top) / pitch))
        slots = []
        for index in range(last + 1):
            y = top + index * pitch
            slots.append(Slot(min(ys, key=lambda known: abs(known - y))
                              if min(abs(known - y) for known in ys) < pitch * 0.4 else y, x0, x1))
        start = float(first.get("x", x0)) if data.get("align", "left") == "left" else x0
        return cls(x0, x1, start if not blank else x0, top, pitch, slots)

    def shifted(self, dx: float, dy: float) -> "Frame":
        return Frame(self.x0 + dx, self.x1 + dx, self.start_x + dx, self.base_y + dy, self.pitch,
                     [Slot(s.y + dy, s.x0 + dx, s.x1 + dx) for s in self.slots])

    def slot(self, row: int, size: float, spacing: float) -> Slot:
        if not self.slots:
            y = self.base_y + free_pitch(size, spacing) * row
            return Slot(y, self.start_x, self.x1)
        # Rules are fixed by the paper: double spacing, or letters too tall
        # for one gap, use every second rule.
        step = max(1, int(spacing + 0.25), math.ceil(size * 0.72 / max(1.0, self.pitch)))
        index = row * step
        if index < len(self.slots):
            return self.slots[index]
        last = self.slots[-1]
        return Slot(last.y + self.pitch * (index - len(self.slots) + 1), last.x0, last.x1)

    def rows_past_rules(self, rows: list["Row"]) -> int:
        if not self.slots:
            return 0
        return sum(1 for row in rows if row.y > self.slots[-1].y + 1.0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "x0": self.x0, "x1": self.x1, "start_x": self.start_x,
            "base_y": self.base_y, "pitch": self.pitch,
            "slots": [[round(s.y, 3), round(s.x0, 3), round(s.x1, 3)] for s in self.slots],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Frame":
        return cls(float(raw["x0"]), float(raw["x1"]), float(raw["start_x"]),
                   float(raw["base_y"]), float(raw.get("pitch") or DEFAULT_PITCH),
                   [Slot(*(float(v) for v in item)) for item in raw.get("slots", [])])

    @classmethod
    def of(cls, data: dict[str, Any]) -> "Frame":
        """The frame of a saved answer, whatever version wrote it."""
        raw = data.get("frame")
        if isinstance(raw, dict):
            try:
                return cls.from_dict(raw)
            except (KeyError, TypeError, ValueError):
                pass
        return cls.from_rows(data)


def free_pitch(size: float, spacing: float) -> float:
    return max(min(DEFAULT_PITCH, size * DEFAULT_PITCH / 14.0), size * 1.35) * spacing


# -- layout --------------------------------------------------------------
@dataclass
class Row:
    text: str
    x: float
    y: float
    size: float
    start: int                # index of the first character in the source text
    limit: float              # right edge of the row
    edges: list[float]        # x offset before each character, plus the end
    wrapped: bool = False     # the paragraph continues on the next row

    @property
    def end(self) -> int:
        return self.start + len(self.text)

    @property
    def width(self) -> float:
        return self.edges[-1]

    def x_at(self, position: int) -> float:
        column = max(0, min(len(self.text), position - self.start))
        x = self.x + self.edges[column]
        # Spaces that hang past the margin do not drag the caret along.
        return min(x, max(self.limit, self.x)) if self.text[:column].endswith(" ") else x

    def position_at(self, x: float) -> int:
        target = x - self.x
        column = min(bisect_left(self.edges, target), len(self.text))
        if column and target - self.edges[column - 1] < self.edges[column] - target:
            column -= 1
        return self.start + column

    def last_position(self) -> int:
        """Where the End key goes: before the space a soft wrap swallowed."""
        return self.start + len(self.text.rstrip(" ")) if self.wrapped else self.end

    def printed(self) -> dict[str, Any] | None:
        """The row as it is stored and drawn: without outer spaces."""
        body = self.text.strip(" ")
        if not body:
            return None
        lead = len(self.text) - len(self.text.lstrip(" "))
        return {"text": body, "x": self.x + self.edges[lead], "y": self.y, "size": self.size}


def layout(text: str, frame: Frame, size: float, advance: Callable[[str], float],
           align: str = "left", spacing: float = 1.0) -> list[Row]:
    """Wrap ``text`` into rows.  ``advance`` gives one character's width."""
    rows: list[Row] = []
    offset = 0
    for paragraph in text.split("\n"):
        found = _LIST_PREFIX.match(paragraph)
        hang = sum(advance(c) for c in paragraph[:found.end()]) if found and align == "left" else 0.0
        begin = 0
        while True:
            slot = frame.slot(len(rows), size, spacing)
            left = frame.start_x if not rows else slot.x0
            if begin:
                left += hang
            box_x0 = slot.x0 if frame.ruled else frame.x0
            available = max(size, slot.x1 - (left if align == "left" else box_x0))
            edges = [0.0]
            end = begin
            split = -1
            while end < len(paragraph):
                char = paragraph[end]
                width = edges[-1] + advance(char)
                # A space never causes a wrap; it hangs over the margin.
                if char != " " and width > available and end > begin:
                    break
                edges.append(width)
                end += 1
                if char == " " and paragraph[begin:end].strip(" "):
                    split = end
            wrapped = end < len(paragraph)
            if wrapped and split > begin:
                end = split
            segment = paragraph[begin:end]
            edges = edges[:len(segment) + 1]
            x = left
            if align != "left":
                visible = edges[len(segment.rstrip(" "))]
                room = max(0.0, slot.x1 - box_x0 - visible)
                x = box_x0 + (room / 2.0 if align == "center" else room)
            rows.append(Row(segment, x, slot.y, size, offset + begin, slot.x1, edges, wrapped))
            begin = end
            if not wrapped:
                break
        offset += len(paragraph) + 1
    return rows


def caret_row(rows: list[Row], position: int, upstream: bool = False) -> int:
    """Index of the row that shows the caret."""
    for index, row in enumerate(rows):
        if position < row.end or (position == row.end and (upstream or not row.wrapped)):
            return index
    return max(0, len(rows) - 1)


def hit(rows: list[Row], x: float, y: float) -> tuple[int, bool]:
    """Text position nearest a point, and whether it is a row's soft end."""
    row = min(rows, key=lambda item: abs(item.y - item.size * 0.35 - y))
    position = min(row.position_at(x), row.last_position())
    return position, row.wrapped and position == row.end


def printed_rows(rows: list[Row]) -> list[dict[str, Any]]:
    return [item for item in (row.printed() for row in rows) if item is not None]

