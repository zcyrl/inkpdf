"""Tests for SVG tab close icons, oval pill tabs, translucent canvas, and progressive blur."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf as fitz
from PyQt6.QtCore import QPoint, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter
from PyQt6.QtWidgets import QApplication, QWidget

from inkipdf.document_tab import DocumentTab
from inkipdf.glass import ProgressiveBlurOverlay, TabArea
from inkipdf.main_window import MainWindow
from inkipdf.pdf_thread import PdfWorker
from inkipdf.session.store import SessionData
from inkipdf.settings import Settings
from inkipdf.ui_theme import (THEMES, active_theme, apply_theme,
                              arrow_icon_path, close_icon_path, get_theme,
                              parse_color_rgba, scrollbar_inset_stylesheet)
from inkipdf.viewer.tile_cache import TileCache
from inkipdf.viewer.view import PdfView


_KEEP_APP: QApplication | None = None


def _app() -> QApplication:
    global _KEEP_APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    inst = QApplication.instance()
    if isinstance(inst, QApplication):
        return inst
    _KEEP_APP = QApplication([])
    return _KEEP_APP


def test_parse_color_rgba_and_svg_icons() -> None:
    app = _app()
    assert app is not None
    c_hex = parse_color_rgba("#363026")
    assert c_hex.isValid() and c_hex.alpha() == 255
    c_rgba = parse_color_rgba("rgba(241, 237, 227, 186)")
    assert c_rgba.isValid() and (c_rgba.red(), c_rgba.green(), c_rgba.blue(), c_rgba.alpha()) == (241, 237, 227, 186)
    c_float = parse_color_rgba("rgba(10, 20, 30, 0.5)")
    assert c_float.isValid() and 126 <= c_float.alpha() <= 129

    for theme in THEMES.values():
        for variant in ("idle", "hover", "pressed"):
            p = close_icon_path(theme, variant)
            assert p.exists() and p.suffix == ".svg"
            txt = p.read_text(encoding="utf-8")
            assert "<svg" in txt and "<path" in txt
            pm = QIcon(str(p)).pixmap(QSize(18, 18))
            assert not pm.isNull() and pm.width() >= 18
        for direction in ("up", "down"):
            ap = arrow_icon_path(theme, direction)
            assert ap.exists() and ap.suffix == ".svg"
            assert "<svg" in ap.read_text(encoding="utf-8")


def test_apply_all_themes_and_scrollbar_qss() -> None:
    app = _app()
    for tid in THEMES:
        theme = get_theme(tid)
        apply_theme(app, theme)
        assert active_theme().id == tid
        qss = app.styleSheet()
        assert "border-radius: 16px" in qss
        assert "qproperty-drawBase: 0" in qss
        assert "tab-close-" in qss and ".svg" in qss
        sb_css = scrollbar_inset_stylesheet(theme, 108.0, 28.0)
        assert "margin: 112px 2px 32px 2px" in sb_css
        assert "{{" not in sb_css and "}}" not in sb_css
    apply_theme(app, get_theme("light-mocha"))


def test_tab_area_lifecycle_and_move() -> None:
    app = _app()
    assert app is not None
    area = TabArea()
    w1, w2, w3 = QWidget(), QWidget(), QWidget()
    i1 = area.addTab(w1, "One.pdf")
    i2 = area.addTab(w2, "Two.pdf")
    i3 = area.addTab(w3, "Three.pdf")
    assert (i1, i2, i3) == (0, 1, 2)
    assert area.count() == 3
    assert not area.tabBar().drawBase()

    area.setCurrentIndex(1)
    assert area.currentWidget() is w2

    # Simulate dragging tab 0 -> 2 and verify widget mapping tracks reorder
    area.bar.moveTab(0, 2)
    assert [area.widget(i) for i in range(3)] == [w2, w3, w1]
    assert area.indexOf(w1) == 2

    area.removeTab(1)
    assert area.count() == 2
    assert area.indexOf(w3) == -1


def test_pdf_view_draw_background_no_alpha_accumulation() -> None:
    app = _app()
    apply_theme(app, get_theme("light-mocha"))
    view = PdfView(Settings(), TileCache())
    view.resize(400, 300)
    expected = parse_color_rgba(active_theme().canvas)

    img = QImage(400, 300, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    for _ in range(3):
        painter = QPainter(img)
        view.drawBackground(painter, QRectF(0, 0, 400, 300))
        painter.end()

    sample = img.pixelColor(10, 10)
    # CompositionMode_Source prevents alpha stacking across repeated repaints
    assert abs(sample.alpha() - expected.alpha()) <= 2


def test_progressive_blur_overlay_and_chrome_insets(tmp_path: Path) -> None:
    app = _app()
    settings = Settings()
    settings.sidebar_visible = True
    worker = PdfWorker()
    worker.start()
    try:
        pdf_path = tmp_path / "sample.pdf"
        doc = fitz.open()
        for idx in range(2):
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 90), f"Sample Heading {idx + 1}", fontsize=20)
        doc.save(str(pdf_path))
        doc.close()

        win = MainWindow(settings, worker)
        win.resize(1280, 820)
        win.open_path(pdf_path)
        win.open_path(pdf_path)  # idempotent duplicate check
        pdf2 = tmp_path / "second.pdf"
        pdf2.write_bytes(pdf_path.read_bytes())
        win.open_path(pdf2)
        assert win.tabs.count() == 2
        assert win._top_blur.isVisibleTo(win._root)
        assert win._bottom_blur.isVisibleTo(win._root)

        tab = win.current_tab()
        assert isinstance(tab, DocumentTab)
        for _ in range(30):
            app.processEvents()
        win.show()
        for _ in range(20):
            app.processEvents()

        # Chrome insets reserve space on both viewer and sidebar
        assert tab.view.top_inset > 80
        assert tab.view.bottom_inset >= 26
        assert tab.sidebar.layout().contentsMargins().top() == int(tab.view.top_inset)

        # Open floating find bar cleanly below top chrome
        tab.find_bar.open("Heading")
        app.processEvents()
        assert tab.find_bar.y() >= int(tab.view.top_inset)

        # Progressive blur renders across empty and scrolled content without errors
        win._top_blur.invalidate()
        img = QImage(win._top_blur.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        win._top_blur.render(img)
        # Solid bar region should have higher alpha than bottom tip of the feather apron
        top_alpha = img.pixelColor(200, 12).alpha()
        feather_tip_alpha = img.pixelColor(200, img.height() - 1).alpha()
        assert top_alpha > feather_tip_alpha

        # Theme switch + flash message update cleanly
        win.apply_theme_choice("dark")
        assert active_theme().id == "dark"
        assert "Dark" in win.status_label.text()

        # Presentation mode hides translucent chrome and zeroes insets, then restores
        win.toggle_presentation()
        assert not win._top_chrome.isVisibleTo(win._root)
        assert not win._top_blur.isVisibleTo(win._root)
        assert tab.view.top_inset == 0.0
        win.toggle_presentation()
        assert win._top_chrome.isVisibleTo(win._root)
        assert tab.view.top_inset > 80.0

        win.close()
    finally:
        worker.stop()
        worker.wait(1000)
        apply_theme(app, get_theme("light-mocha"))
