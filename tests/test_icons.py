"""Theme icon rendering: crisp multi-resolution glyphs."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from inkipdf import icons


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    return app


def test_icons_include_high_resolution_variants(qapp) -> None:
    sizes = {size.width() for size in icons.icon("menu").availableSizes()}
    assert {18, 36, 54, 72} <= sizes


def test_each_toolbar_icon_renders_visible_pixels(qapp) -> None:
    names = (
        "menu", "sidebar", "undo", "redo", "open", "save", "find", "theme",
        "fullscreen", "settings", "scroll", "select", "highlight", "draw",
        "note", "write", "edit", "eyedropper", "shapes", "ink", "pages",
        "outline", "marks", "notes", "blocks", "eraser", "bold", "italic",
        "underline", "strikeout", "highlight_fill", "align_left",
        "align_center", "align_right", "bullet_list", "number_list",
        "line_spacing", "clear_format", "symbol", "stamp",
    )
    for name in names:
        image = icons.icon(name).pixmap(36, 36).toImage()
        opaque = sum(
            1
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).alpha() > 0
        )
        assert opaque > 20, f"{name} icon rendered almost empty"
