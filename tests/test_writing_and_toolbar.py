"""Tests for writing fonts, size controls, selection, toolbar responsiveness, and real PDFs."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtWidgets import QApplication

from inkipdf import fonts_ui, pdf_ops
from inkipdf.analysis.lines import detect_answer_lines
from inkipdf.analysis.text_style import extract_text_lines
from inkipdf.main_window import MainWindow
from inkipdf.pdf_thread import PdfWorker
from inkipdf.settings import Settings
from tests.make_samples import build_sample_a


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def test_discover_and_register_all_bundled_fonts(qapp: QApplication) -> None:
    """All 13 bundled handwriting fonts and system print fonts are discovered and loadable."""
    fonts = fonts_ui.discover_handwriting_fonts()
    assert len(fonts) >= 13
    names = [name for name, _path in fonts]
    for expected in (
        "Caveat",
        "Kalam",
        "Patrick Hand",
        "Indie Flower",
        "Architects Daughter",
        "Handlee",
        "Gochi Hand",
        "Short Stack",
        "Comic Neue",
        "Courgette",
        "Dancing Script",
        "Homemade Apple",
        "Permanent Marker",
    ):
        assert any(expected.lower() in n.lower() for n in names), f"Missing font {expected}"
    for _display, path in fonts[:13]:
        assert Path(path).exists()
        fam = fonts_ui.register_font(path)
        assert fam


def test_toolbar_stays_enabled_during_writing_and_text_focus(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Top toolbar buttons and actions must remain clickable while typing or focusing inputs."""
    pdf_path = tmp_path / "exam.pdf"
    build_sample_a(pdf_path)

    settings = Settings(handwriting_size=16.0, handwriting_persist_size=True)
    worker = PdfWorker()
    win = MainWindow(settings, worker)
    try:
        win.open_path(pdf_path)
        tab = win.current_tab()
        assert tab is not None

        # Switch to Write tool and start active typing
        win.set_tool("write")
        write_tool = tab.tool
        write_tool._pending = (0, 80.0, 200.0)
        write_tool._begin(0, [])
        assert tab.is_typing()

        win._update_tool_shortcuts()
        # Every tool action and timer action must stay enabled so toolbar is always touchable!
        for name, action in win.tool_actions.items():
            assert action.isEnabled(), f"Toolbar action {name} was disabled during typing!"
            assert action.shortcut().isEmpty(), f"Single-key shortcut for {name} should be suppressed while typing"
        assert win.timer_action.isEnabled()

        # Continuous scrolling must NOT prematurely commit active writing
        tab.view.mode = "continuous"
        write_tool._insert("Active answer")
        tab._page_changed(0)
        assert write_tool.active
        assert write_tool.text == "Active answer"

        # Changing font size via toolbar immediately updates active writing size
        win._ink_size(24.0)
        assert write_tool.size == pytest.approx(24.0)
        assert all(row.size == pytest.approx(24.0) for row in write_tool.rows)

        # Step size buttons
        win._step_ink_size(2.0)
        assert write_tool.size == pytest.approx(26.0)
    finally:
        win.close()


def test_write_tool_text_selection_and_editing(
    qapp: QApplication, tmp_path: Path
) -> None:
    """WriteTool supports character/word selection, drag selection, replace, and clipboard ops."""
    pdf_path = tmp_path / "exam.pdf"
    build_sample_a(pdf_path)

    settings = Settings(handwriting_size=15.0, handwriting_persist_size=True)
    worker = PdfWorker()
    win = MainWindow(settings, worker)
    try:
        win.open_path(pdf_path)
        tab = win.current_tab()
        assert tab is not None
        win.set_tool("write")
        tool = tab.tool
        tool._pending = (0, 80.0, 200.0)
        tool._begin(0, [])

        tool._insert("Hello world test")
        assert tool.text == "Hello world test"

        # Double-click on 'world' to select that word
        row = tool.rows[0]
        world_x = row.x + tool._measure("Hello ") + 5.0
        tool.mouse_double_click(0, QPointF(world_x, row.y - 4.0), None)
        assert tool._has_selection()
        lo, hi = tool._selection_range()
        assert tool.text[lo:hi] == "world"
        assert len(tool._selection_rects()) == 1

        # Typing replaces the selected word
        tool._insert("planet")
        assert tool.text == "Hello planet test"
        assert not tool._has_selection()

        # Select all and delete
        tool._select_all_active()
        assert tool._selection_range() == (0, len("Hello planet test"))
        tool._delete_before()
        assert tool.text == ""
    finally:
        win.close()


def test_select_move_resize_restyle_and_delete_typed_data(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Typed text can be selected, moved, resized, restyled, edited, and deleted."""
    pdf_path = tmp_path / "exam.pdf"
    build_sample_a(pdf_path)

    settings = Settings(handwriting_size=14.0, handwriting_persist_size=True)
    worker = PdfWorker()
    win = MainWindow(settings, worker)
    try:
        win.open_path(pdf_path)
        tab = win.current_tab()
        assert tab is not None

        # Create a typed answer via WriteTool
        win.set_tool("write")
        wtool = tab.tool
        wtool._pending = (0, 72.0, 220.0)
        wtool._begin(0, [])
        wtool._insert("Matched pairs sample")
        wtool._commit()

        ops = tab.active_write_ops()
        assert len(ops) == 1
        op0 = ops[0]

        # Select the typed block in SelectTool
        win.set_tool("select")
        target = tab.find_write_target(0, 80.0, 216.0)
        assert target is not None
        assert target["id"] == op0.id

        tab.select_write_op(op0.id)
        assert tab.selected_write_id == op0.id

        # Resize the selected typed block
        tab.resize_write_op(op0.id, new_size=22.0)
        resized = tab.get_write_op(tab.selected_write_id)
        assert resized is not None
        assert resized.data["lines"][0]["size"] == pytest.approx(22.0)

        # Move the selected typed block
        tab.move_write_op(tab.selected_write_id, 25.0, 15.0)
        moved = tab.get_write_op(tab.selected_write_id)
        assert moved is not None
        assert moved.data["lines"][0]["x"] == pytest.approx(72.0 + 25.0)
        assert moved.data["lines"][0]["y"] == pytest.approx(220.0 + 15.0)

        # Restyle color via toolbar while selected
        win._ink_color("#c81e1e")
        restyled = tab.get_write_op(tab.selected_write_id)
        assert restyled is not None
        assert tuple(restyled.data["color"]) == (200, 30, 30)

        # Delete the selected typed block and verify undo restores it
        tab.delete_write_op(tab.selected_write_id)
        assert len(tab.active_write_ops()) == 0
        tab.undo_action()
        assert len(tab.active_write_ops()) == 1
    finally:
        win.close()


def test_real_past_paper_9990_page_30_if_present() -> None:
    """Verify the exact past paper from the user's screenshot (9990 Classified page 30)."""
    paper = Path("/home/vom/Downloads/Telegram Desktop/9990 Classified - Question Paper.pdf")
    if not paper.exists():
        pytest.skip("9990 Classified - Question Paper.pdf not present")

    doc = pymupdf.open(str(paper))
    try:
        page = doc[30]
        # 1. Detect answer lines on hybrid page 30: must find the 18 real answer lines
        #    and NOT mistake the '2024 / 21 / Oct-Nov / Q1' link underline for an answer line.
        lines = detect_answer_lines(page)
        assert len(lines) == 18
        assert all(line.y > 150.0 for line in lines)

        # 2. Writing on page 30 must wrap the dangling CTM so text stays at 14.0 pt
        from inkipdf.session.ops import write_op

        fonts = fonts_ui.discover_handwriting_fonts()
        op = write_op(
            page=30,
            lines=[
                {
                    "text": "Matched pairs design pairs participants on key variables",
                    "x": lines[0].x0 + 4.0,
                    "y": lines[0].y - 1.5,
                    "size": 14.0,
                }
            ],
            fontfile=fonts[0][1],
            fontname=fonts[0][0],
            color=(26, 63, 181),
            opacity=1.0,
            rotation=0,
            realism=False,
            seed=42,
        )
        pdf_ops.apply_write(doc, op.to_dict())
        extracted = extract_text_lines(page)
        matched = [
            ln for ln in extracted if "Matched pairs design pairs participants" in ln.text
        ]
        assert len(matched) == 1
        assert matched[0].spans[0].size == pytest.approx(14.0, abs=0.5)
    finally:
        doc.close()
