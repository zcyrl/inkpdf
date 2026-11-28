"""Write-tool UX regressions: no lost keystrokes, Esc flow, touch-safe modes."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication

from inkipdf.main_window import MainWindow
from inkipdf.pdf_thread import PdfWorker
from inkipdf.settings import Settings


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def session(qapp: QApplication):
    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.resize(1100, 900)
    win.show()
    sample = Path("/tmp/op/inkpdf/exam.pdf")
    if not sample.exists():
        sample = Path(__file__).resolve().parent / "samples" / "a_dotted_text.pdf"
    win.open_path(str(sample))
    for _ in range(300):
        qapp.processEvents()
        if win.current_tab() and win.current_tab().opened_ok:
            break
    for _ in range(30):
        qapp.processEvents()
    tab = win.current_tab()
    assert tab is not None and tab.opened_ok
    win.set_tool("write")
    yield win, tab, tab.view, qapp
    worker.stop()


def _click(view, x: float, y: float) -> None:
    view.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(x, y),
                                     Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                     Qt.KeyboardModifier.NoModifier))
    view.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(x, y),
                                       Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                                       Qt.KeyboardModifier.NoModifier))


def _type(view, text: str) -> None:
    for ch in text:
        view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, ch))


def test_no_keystrokes_lost_while_lines_are_detected(session) -> None:
    """Typing immediately after the click must never drop characters."""
    from PyQt6.QtCore import QPointF

    win, tab, view, qapp = session
    tab.lines_cache.pop(0, None)  # force the async detect path
    _click(view, 200, 260)
    _type(view, "Photosynthesis is")  # typed before _begin ran
    for _ in range(60):
        qapp.processEvents()
    tool = tab.tool
    assert tool.active, "writing should have started"
    assert tool.text.startswith("Photosynthesis is"), (
        f"typed text was lost, got {tool.text[:30]!r}"
    )


def test_esc_finishes_block_but_stays_in_write_mode(session) -> None:
    win, tab, view, qapp = session
    _click(view, 200, 260)
    for _ in range(40):
        qapp.processEvents()
    _type(view, "first block")
    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                 Qt.KeyboardModifier.NoModifier))
    for _ in range(20):
        qapp.processEvents()
    assert tab.tool_name == "write", "Esc must keep Write mode ready for the next line"
    assert not tab.tool.active
    # a second Esc leaves Write mode
    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                 Qt.KeyboardModifier.NoModifier))
    assert tab.tool_name == "select"


def test_commit_keeps_text_visible_on_the_page(session) -> None:
    """After committing, the text must be part of the rendered page."""
    win, tab, view, qapp = session
    _click(view, 200, 260)
    for _ in range(40):
        qapp.processEvents()
    _type(view, "Visible after commit")
    view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                 Qt.KeyboardModifier.NoModifier))
    for _ in range(120):
        qapp.processEvents()
    assert any(op.kind == "write" for op in tab.undo.ops)
    item = view.pages[0]
    assert item.image is not None, "page must re-render after commit"
