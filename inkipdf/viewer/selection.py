"""Word based text selection and reading-order mapping."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from PyQt6.QtCore import QRectF


@dataclass(frozen=True)
class WordBox:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    block: int
    line: int
    word_no: int

    @property
    def rect(self) -> QRectF:
        return QRectF(self.x0, self.y0, self.x1 - self.x0, self.y1 - self.y0)

    @classmethod
    def from_dict(cls, page: int, raw: dict[str, Any]) -> "WordBox":
        return cls(
            page=page,
            x0=float(raw["x0"]),
            y0=float(raw["y0"]),
            x1=float(raw["x1"]),
            y1=float(raw["y1"]),
            text=str(raw["text"]),
            block=int(raw["block"]),
            line=int(raw["line"]),
            word_no=int(raw["word"]),
        )


def build_words(page: int, raw_words: Iterable[dict[str, Any]]) -> list[WordBox]:
    return [WordBox.from_dict(page, raw) for raw in raw_words]


def words_in_rect(words: list[WordBox], rect: QRectF) -> list[int]:
    result: list[int] = []
    for index, word in enumerate(words):
        box = word.rect
        if rect.intersects(box) or box.contains(rect.center()):
            result.append(index)
    return result


def word_index_at(words: list[WordBox], x: float, y: float, pad: float = 1.5) -> int | None:
    for index, word in enumerate(words):
        box = word.rect.adjusted(-pad, -pad, pad, pad)
        if box.contains(x, y):
            return index
    return None


def word_indices(words: list[WordBox], index: int) -> list[int]:
    if not words or index < 0 or index >= len(words):
        return []
    word = words[index]
    return [i for i, w in enumerate(words) if w.block == word.block and w.line == word.line]


def line_indices(words: list[WordBox], index: int) -> list[int]:
    return word_indices(words, index)


def paragraph_indices(words: list[WordBox], index: int) -> list[int]:
    if not words or index < 0 or index >= len(words):
        return []
    block = words[index].block
    return [i for i, word in enumerate(words) if word.block == block]


def range_indices(words: list[WordBox], anchor: int, cursor: int) -> list[int]:
    if not words:
        return []
    low, high = sorted((max(0, anchor), min(len(words) - 1, cursor)))
    return list(range(low, high + 1))


@dataclass
class Selection:
    page: int
    words: list[WordBox]
    indices: list[int]

    @property
    def empty(self) -> bool:
        return not self.indices

    def rects(self) -> list[QRectF]:
        return [self.words[index].rect for index in self.indices]

    def text(self, dehyphenate: bool = False) -> str:
        if self.empty:
            return ""
        ordered = [self.words[index] for index in self.indices]
        chunks: list[str] = []
        previous: WordBox | None = None
        for word in ordered:
            if previous is None:
                chunks.append(word.text)
            elif word.block != previous.block:
                chunks.append("\n" + word.text)
            elif word.line != previous.line:
                chunks.append("\n" + word.text)
            else:
                chunks.append(" " + word.text)
            previous = word
        text = "".join(chunks)
        if dehyphenate:
            text = text.replace("-\n", "")
        return text

    def bbox(self) -> QRectF:
        rects = self.rects()
        if not rects:
            return QRectF()
        result = QRectF(rects[0])
        for rect in rects[1:]:
            result = result.united(rect)
        return result
