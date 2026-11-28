"""Search result models shared by the viewer and the sidebar."""

from __future__ import annotations

from dataclasses import dataclass, field

from PyQt6.QtCore import QRectF


@dataclass
class SearchHit:
    page: int
    rect: QRectF
    snippet: str = ""

    @classmethod
    def from_dict(cls, raw: dict) -> "SearchHit":
        box = raw["rect"]
        return cls(
            page=int(raw["page"]),
            rect=QRectF(float(box[0]), float(box[1]), float(box[2]) - float(box[0]),
                        float(box[3]) - float(box[1])),
            snippet=str(raw.get("snippet", "")),
        )


@dataclass
class SearchState:
    query: str = ""
    case_sensitive: bool = False
    whole_word: bool = False
    hits: list[SearchHit] = field(default_factory=list)
    current: int = -1
    done: bool = False

    def by_page(self) -> dict[int, list[QRectF]]:
        pages: dict[int, list[QRectF]] = {}
        for hit in self.hits:
            pages.setdefault(hit.page, []).append(hit.rect)
        return pages

    def active_hit(self) -> SearchHit | None:
        if 0 <= self.current < len(self.hits):
            return self.hits[self.current]
        return None

    def next_hit(self) -> SearchHit | None:
        if not self.hits:
            return None
        self.current = (self.current + 1) % len(self.hits)
        return self.hits[self.current]

    def previous_hit(self) -> SearchHit | None:
        if not self.hits:
            return None
        self.current = (self.current - 1) % len(self.hits)
        return self.hits[self.current]
