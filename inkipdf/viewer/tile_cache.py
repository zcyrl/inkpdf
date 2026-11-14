"""Memory-bounded LRU cache for rendered QImages."""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from PyQt6.QtGui import QImage


class TileCache:
    def __init__(self, max_bytes: int = 512 * 1024 * 1024) -> None:
        self.max_bytes = max(16 * 1024 * 1024, int(max_bytes))
        self._items: OrderedDict[Any, QImage] = OrderedDict()
        self._bytes = 0

    @property
    def used_bytes(self) -> int:
        return self._bytes

    def get(self, key: Any) -> QImage | None:
        image = self._items.get(key)
        if image is None:
            return None
        self._items.move_to_end(key)
        return image

    def put(self, key: Any, image: QImage) -> None:
        cost = int(image.sizeInBytes())
        old = self._items.pop(key, None)
        if old is not None:
            self._bytes -= int(old.sizeInBytes())
        self._items[key] = image
        self._bytes += cost
        while self._bytes > self.max_bytes and self._items:
            _, evicted = self._items.popitem(last=False)
            self._bytes -= int(evicted.sizeInBytes())

    def invalidate_doc(self, doc_id: str) -> None:
        for key in [key for key in self._items if isinstance(key, tuple) and key and key[0] == doc_id]:
            image = self._items.pop(key)
            self._bytes -= int(image.sizeInBytes())

    def invalidate_page(self, doc_id: str, page: int) -> None:
        for key in [
            key
            for key in self._items
            if isinstance(key, tuple) and len(key) > 1 and key[0] == doc_id and key[1] == page
        ]:
            image = self._items.pop(key)
            self._bytes -= int(image.sizeInBytes())

    def clear(self) -> None:
        self._items.clear()
        self._bytes = 0
