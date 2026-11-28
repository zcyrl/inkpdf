"""Zoom-in-place regression tests: the page point under the cursor must not move."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import QApplication

from inkipdf.settings import Settings
from inkipdf.viewer.tile_cache import TileCache
from inkipdf.viewer.view import PdfView


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def view(qapp: QApplication) -> PdfView:
    view = PdfView(Settings(), TileCache())
    view.resize(800, 900)
    view.show()
    qapp.processEvents()
    view.set_document("zoom-test", [{"width": 595.0, "height": 842.0, "rotation": 0}])
    view.set_zoom(1.5)
    return view


def _page_point(view: PdfView, pos: QPoint):
    """The PDF page coordinate (page index, x, y) currently under ``pos``."""
    item, point = view.item_at_view(pos)
    if item is None or point is None:
        return (None, None, None)
    return (item.index, round(point.x(), 1), round(point.y(), 1))


def test_cursor_zoom_stays_in_place(view: PdfView) -> None:
    """Zooming with a cursor anchor keeps the page point under the cursor fixed."""
    view.set_mode("continuous")
    pos = QPoint(int(view.viewport().width() * 0.5), int(view.viewport().height() * 0.45))
    start = _page_point(view, pos)
    zoom = view.zoom
    for _step in range(6):
        zoom *= 1.3
        view.set_zoom(zoom, pos)
        index, x, y = _page_point(view, pos)
        s_index, s_x, s_y = start
        # Scrollbar values are integers, so each step may wiggle by <1 px;
        # what must NOT happen is the large drift toward the viewport centre.
        assert index == s_index and abs(x - s_x) <= 1.0 and abs(y - s_y) <= 1.0, (
            f"content drifted from under the cursor at zoom {zoom:.2f}: "
            f"{start} -> {_page_point(view, pos)}"
        )


def test_pinch_zoom_stepwise_stays_in_place(view: PdfView) -> None:
    """Many small zoom steps (like a pinch gesture) accumulate no drift."""
    view.set_mode("continuous")
    pos = QPoint(int(view.viewport().width() * 0.55), int(view.viewport().height() * 0.6))
    start = _page_point(view, pos)
    zoom = view.zoom
    for _step in range(20):
        zoom *= 1.06
        view.set_zoom(zoom, pos)
    index, x, y = _page_point(view, pos)
    s_index, s_x, s_y = start
    assert index == s_index and abs(x - s_x) <= 1.5 and abs(y - s_y) <= 1.5, (
        f"pinch drifted from under the finger at zoom {zoom:.2f}: {start} -> {_page_point(view, pos)}"
    )


def test_center_zoom_still_anchors_center(view: PdfView) -> None:
    """Keyboard zoom (no anchor given) keeps the page point at the viewport center fixed."""
    view.set_mode("continuous")
    center = view.viewport().rect().center()
    start = _page_point(view, center)
    for step in range(4):
        view.set_zoom(view.zoom * 1.5)
        index, x, y = _page_point(view, center)
        s_index, s_x, s_y = start
        assert index == s_index and abs(x - s_x) <= 1.0 and abs(y - s_y) <= 1.0, (
            f"center drifted at zoom step {step}: {start} -> {_page_point(view, center)}"
        )


def test_zoom_stays_in_place_single_mode(view: PdfView) -> None:
    """Single-page mode must also zoom around the cursor, not jump around."""
    view.set_mode("single")
    pos = QPoint(int(view.viewport().width() * 0.5), int(view.viewport().height() * 0.5))
    start = _page_point(view, pos)
    zoom = view.zoom
    for _step in range(6):
        zoom *= 1.3
        view.set_zoom(zoom, pos)
        index, x, y = _page_point(view, pos)
        s_index, s_x, s_y = start
        assert index == s_index and abs(x - s_x) <= 1.0 and abs(y - s_y) <= 1.0, (
            f"single-mode drift at zoom {zoom:.2f}: {start} -> {_page_point(view, pos)}"
        )
