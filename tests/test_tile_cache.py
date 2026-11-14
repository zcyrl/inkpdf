"""Tests for the rendered-page tile cache."""

from __future__ import annotations

from PyQt6.QtGui import QImage

from inkipdf.viewer.tile_cache import TileCache


def test_invalidate_page_drops_only_that_pages_images() -> None:
    cache = TileCache()
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    cache.put(("doc", 2, 1.5, "normal", "sharp"), image)
    cache.put(("doc", 2, 1.5, "normal", "low"), image)
    cache.put(("doc", 3, 1.5, "normal", "sharp"), image)
    cache.put(("other", 2, 1.5, "normal", "sharp"), image)

    cache.invalidate_page("doc", 2)

    assert cache.get(("doc", 2, 1.5, "normal", "sharp")) is None
    assert cache.get(("doc", 2, 1.5, "normal", "low")) is None
    assert cache.get(("doc", 3, 1.5, "normal", "sharp")) is image
    assert cache.get(("other", 2, 1.5, "normal", "sharp")) is image
