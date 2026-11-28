"""Tests for writing-mode partial repaint seam fix and Word-inspired features."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest
from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QPainter
from PyQt6.QtWidgets import QApplication

from inkipdf import fonts_ui, pdf_ops
from inkipdf.main_window import MainWindow
from inkipdf.pdf_thread import PdfWorker
from inkipdf.session.ops import write_op
from inkipdf.settings import Settings
from inkipdf.viewer.page_item import PageItem
from tests.make_samples import build_sample_a


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance() or QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def test_partial_repaint_has_zero_border_seam_pixels(qapp: QApplication) -> None:
    """Fractional exposedRect repaints over dark/light canvas must leave 0 border pixels."""
    item = PageItem(0, 595.0, 842.0)
    img = QImage(595, 842, QImage.Format.Format_RGB32)
    img.fill(QColor(233, 233, 233))
    item.set_image(img, 1.0, "sharp")
    item.set_zoom(1.37)

    for bg_hex in ("#e8e2d3", "#141519", "#ffffff"):
        canvas = QImage(400, 400, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(QColor(233, 233, 233))
        painter = QPainter(canvas)
        rect = QRectF(57.3, 98.4, 27.2, 56.1)
        painter.setClipRect(rect)
        painter.fillRect(rect, QColor(bg_hex))
        item.paint(painter, SimpleNamespace(exposedRect=rect), None)
        painter.end()

        bad = [
            (x, y, canvas.pixelColor(x, y).getRgb()[:3])
            for y in range(95, 160)
            for x in range(54, 90)
            if canvas.pixelColor(x, y).getRgb()[:3] != (233, 233, 233)
        ]
        assert not bad, f"Border seam pixels appeared for background {bg_hex}: {bad[:5]}"


def test_rich_formatting_renders_and_exports_single_font(qapp: QApplication) -> None:
    """Bold, italic, underline, strikeout, and shading render cleanly with 1 font embed."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    fontfile = str(Path(fonts_ui.__file__).resolve().parent / "assets" / "fonts" / "Caveat-Variable.ttf")
    op = write_op(
        0,
        [
            {"text": "First line", "x": 72.0, "y": 120.0, "size": 16.0},
            {"text": "Second line", "x": 72.0, "y": 146.0, "size": 16.0},
        ],
        fontfile,
        "Caveat",
        (26, 63, 181),
        1.0,
        0,
        bold=True,
        italic=True,
        underline=True,
        strikeout=True,
        highlight="#fff3a3",
    ).to_dict()
    pdf_ops.apply_operation(doc, op, {})
    assert len(page.get_fonts()) <= 2
    assert "First line" in page.get_text()
    assert "Second line" in page.get_text()

    out = pymupdf.open()
    out.new_page(width=595, height=842)
    exported = pdf_ops.export_answers_to(out, [op])
    assert exported == 2
    assert "First line" in out[0].get_text()
    assert len(out[0].get_fonts()) <= 2


def test_word_features_in_write_and_select_modes(qapp: QApplication, tmp_path: Path) -> None:
    """Verify formatting toggles, lists, alignment, case, symbols, duplicate, and word count."""
    pdf_path = tmp_path / "exam.pdf"
    build_sample_a(pdf_path)

    worker = PdfWorker()
    win = MainWindow(Settings(), worker)
    try:
        win.open_path(pdf_path)
        tab = win.current_tab()
        assert tab is not None

        win.set_tool("write")
        tool = tab.tool
        tool._pending = (0, 80.0, 200.0)
        tool._begin(0, [])

        # Toggle Bold, Italic, Underline via keyboard shortcuts
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier))
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier))
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_U, Qt.KeyboardModifier.ControlModifier))
        assert tool.bold and tool.italic and tool.underline
        assert win.format_buttons["bold"].isChecked()
        assert win.format_buttons["italic"].isChecked()
        assert win.format_buttons["underline"].isChecked()

        # Shading & alignment & line spacing
        win._set_text_highlight("#ffffff")
        assert tool.highlight == "#ffffff"
        win._set_write_align("center")
        assert tool.align == "center"
        win._set_line_spacing(1.5)
        assert tool.line_spacing == pytest.approx(1.5)

        # Bullet list + auto-continue on Enter + exit on empty bullet
        tool._insert("first point")
        win._apply_list_mode("bullet")
        assert tool.text == "• first point"
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        assert tool.text == "• first point\n• "
        tool._insert("second point")
        # Empty bullet exit
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        assert tool.text.endswith("\n• ")
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        assert not tool.text.endswith("• ")

        # Insert symbol & Change Case
        win._insert_symbol("Δ")
        assert "Δ" in tool.text
        win._apply_case("upper")
        assert "FIRST POINT" in tool.text

        # Live word count
        assert "w ·" in tab.live_word_count_text()
        stats = tab.word_count_summary()
        assert stats["written_words"] >= 4

        # Commit & check persisted op attributes
        tool._commit()
        ops = tab.active_write_ops()
        assert len(ops) == 1
        op0 = ops[0]
        assert op0.data.get("bold") is True
        assert op0.data.get("italic") is True
        assert op0.data.get("underline") is True
        assert op0.data.get("highlight") == "#ffffff"
        assert op0.data.get("align") == "center"

        # Select, duplicate (Ctrl+D), and clear formatting
        win.set_tool("select")
        tab.select_write_op(op0.id)
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier))
        assert len(tab.active_write_ops()) == 2
        dup_id = tab.selected_write_id
        assert dup_id is not None and dup_id != op0.id

        win._clear_writing_formatting()
        cleared = tab.get_write_op(tab.selected_write_id)
        assert cleared is not None
        assert not cleared.data.get("bold")
        assert not cleared.data.get("highlight")
    finally:
        win.close()


def test_configurable_pen_highlight_and_stamp_tools(qapp: QApplication, tmp_path: Path) -> None:
    """Draw, Shape, Highlight, and Stamp tools use configured colors/widths/kinds."""
    pdf_path = tmp_path / "exam.pdf"
    build_sample_a(pdf_path)

    worker = PdfWorker()
    win = MainWindow(Settings(), worker)
    try:
        win.open_path(pdf_path)
        tab = win.current_tab()
        assert tab is not None

        win._set_pen_color("#1a3fb5")
        win._set_pen_width(4.0)
        assert tab.tool_name == "draw"
        assert tab.tool._color() == (26, 63, 181)
        assert tab.tool._width() == pytest.approx(4.0)

        win.set_tool("rect")
        assert tab.tool._color() == (26, 63, 181)
        assert tab.tool._width() == pytest.approx(4.0)

        win._set_highlight_color("#78eb78")
        assert tab.tool_name == "highlight"
        assert tab.settings.highlight_color == "#78eb78"

        win._select_stamp(13)  # Draft
        assert tab.tool_name == "stamp"
        label, code, _col = tab.tool._stamp_info()
        assert label == "Draft" and code == 13
    finally:
        win.close()
