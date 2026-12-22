"""Typing in the real window, driven by real key and mouse events."""

from __future__ import annotations

import time
from pathlib import Path

import pymupdf
import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QInputMethodEvent, QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from inkipdf import fonts_ui
from inkipdf.main_window import MainWindow
from inkipdf.pdf_thread import PdfWorker
from inkipdf.session import store
from inkipdf.settings import Settings

Key, Mod = Qt.Key, Qt.KeyboardModifier
CTRL, SHIFT, NONE = Mod.ControlModifier, Mod.ShiftModifier, Mod.NoModifier


class App:
    def __init__(self, qapp: QApplication, path: Path) -> None:
        self.qapp, self.path = qapp, path
        self.worker = PdfWorker()
        self.worker.start()
        self.win = MainWindow(Settings(), self.worker)
        self.win.resize(1200, 900)
        self.win.show()
        self.win.open_path(path)
        self.wait(lambda: self.win.current_tab() and self.win.current_tab().opened_ok)
        self.tab = self.win.current_tab()
        self.view = self.tab.view
        self.win.set_tool("write")
        self.wait(lambda: self.view.pages[0].quality == "sharp")

    @property
    def tool(self):
        return self.tab.tool

    def wait(self, ready, timeout: float = 5.0) -> None:
        end = time.monotonic() + timeout
        while not ready():
            assert time.monotonic() < end, "timed out"
            self.qapp.processEvents()
            time.sleep(0.002)

    def click(self, x: float, y: float, page: int = 0) -> None:
        item = self.view.pages[page]
        point = self.view.mapFromScene(item.mapToScene(item.to_item(QPointF(x, y))))
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, NONE, point)
        self.wait(lambda: self.tool.active)

    def type(self, text: str) -> None:
        for char in text:
            key = {"\n": Key.Key_Return, " ": Key.Key_Space}.get(char, 0)
            QApplication.sendEvent(self.view, QKeyEvent(QEvent.Type.KeyPress, key, NONE, char))

    def key(self, key, mod=NONE) -> None:
        QTest.keyClick(self.view, key, mod)

    def finish(self) -> None:
        self.key(Key.Key_Escape)
        self.wait(lambda: not self.view.pages[0].commit_lines)

    def answers(self) -> list[list[tuple[str, float, float]]]:
        return [[(l["text"], round(l["x"], 2), round(l["y"], 2)) for l in op.data["lines"]]
                for op in self.tab.active_write_ops()]

    def close(self) -> None:
        self.win.close()
        self.worker.stop()
        self.worker.wait(3000)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture
def app(qapp, tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 70), "1 (a) Explain why the rate increases.", fontsize=11)
    for y in (120, 144, 168, 192, 330, 354):
        page.draw_line((60, y), (535, y), width=0.5)
    page.insert_text((60, 290), "(b) State two uses of ethanol.", fontsize=11)
    doc.new_page(width=595, height=842)
    doc.save(tmp_path / "exam.pdf")
    running = App(qapp, tmp_path / "exam.pdf")
    yield running
    running.close()


def test_reopening_without_changes_changes_nothing(app) -> None:
    app.click(62, 115)
    app.type("\n  second line\n\nfourth")
    app.finish()
    before = app.answers()
    for _ in range(3):
        app.click(90, 140)
        assert app.tool.text == "\n  second line\n\nfourth"
        app.key(Key.Key_Escape)
    assert app.answers() == before
    assert len(app.tab.undo.ops) == 1


def test_end_and_home_stay_on_the_visual_row(app) -> None:
    app.click(62, 115)
    app.type("many particles " * 8)
    assert len(app.tool.rows) == 2
    app.key(Key.Key_Home, CTRL)
    top = app.tool._caret_xy()[1]
    app.key(Key.Key_End)
    assert app.tool._caret_xy()[1] == top
    app.key(Key.Key_Down)
    app.key(Key.Key_Home)
    assert app.tool.caret == app.tool.rows[1].start


def test_tab_moves_between_answers_and_keeps_the_keyboard(app) -> None:
    app.click(62, 115)
    app.type("first")
    app.key(Key.Key_Tab)
    assert app.view.hasFocus() and app.tool.active
    app.type("second")
    app.key(Key.Key_Backtab, SHIFT)
    assert app.tool.text == "first", "going back reopens the answer, not a new one on top"
    app.key(Key.Key_Escape)
    assert [rows[0][0] for rows in app.answers()] == ["first", "second"]
    assert app.answers()[1][0][2] == pytest.approx(328.5, abs=0.5)


def test_dead_keys_and_compose_reach_the_answer(app) -> None:
    assert not app.view.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
    app.click(62, 115)
    assert app.view.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
    app.type("caf")
    QApplication.sendEvent(app.view, QInputMethodEvent("´", []))
    assert app.tool.text == "caf" and app.view.pages[0].preview_lines[0]["text"] == "caf´"
    done = QInputMethodEvent()
    done.setCommitString("é")
    QApplication.sendEvent(app.view, done)
    assert app.tool.text == "café"
    app.key(Key.Key_Escape)
    assert not app.view.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)


def test_changing_one_thing_keeps_the_rest_of_the_look(app) -> None:
    app.win._ink_color("#15803d")
    app.click(62, 115)
    app.type("green")
    app.finish()
    app.win._ink_color("#c81e1e")
    app.click(70, 115)
    app.win._toggle_write_format("bold", True)
    app.finish()
    data = app.tab.active_write_ops()[0].data
    assert data["color"] == [21, 128, 61] and data["bold"]
    assert app.tool.color == (200, 30, 30), "new answers use the chosen ink"


def test_typing_cannot_run_off_the_page(app) -> None:
    app.click(100, 800)
    app.type("a\nb\nc\nd\ne")
    assert app.tool.rows[-1].y <= 842
    assert "No room" in app.win.status_label.text()


def test_writing_below_the_window_scrolls_into_view(app) -> None:
    app.click(62, 115)
    app.tool._insert("\n" * 24 + "here")
    x, _top, bottom = app.tool._caret_xy()
    item = app.view.pages[0]
    point = app.view.mapFromScene(item.mapToScene(item.to_item(QPointF(x, bottom))))
    assert app.view.viewport().rect().contains(point)


def test_undo_prefers_the_open_text_and_never_eats_other_answers(app) -> None:
    app.click(62, 115)
    app.type("kept")
    app.finish()
    app.click(62, 325)
    app.type("two words")
    app.key(Key.Key_Z, CTRL)
    assert app.tool.text == "two "
    app.key(Key.Key_Z, CTRL)
    assert app.tool.text == "" and len(app.answers()) == 1
    app.key(Key.Key_Z, CTRL)      # nothing typed here: now it is the answer's turn
    assert app.answers() == [] and not app.tool.active


def test_saving_mid_sentence_keeps_the_caret_and_the_words(app) -> None:
    app.click(62, 115)
    app.type("saved while typing")
    saved = []
    app.tab.saved.connect(lambda _tab: saved.append(1))
    app.tab.save_document()
    app.wait(lambda: saved)
    assert app.tool.active
    app.type(" more")
    app.key(Key.Key_Escape)
    with pymupdf.open(app.path) as doc:
        assert "saved while typing" in doc[0].get_text()
    assert app.answers()[0][0][0] == "saved while typing more"


def test_crash_recovery_includes_the_open_answer(app) -> None:
    app.click(62, 115)
    app.type("not finished yet")
    app.tab._autosave()
    recovered = store.load_recovery(app.tab.sha)
    assert recovered is not None
    assert recovered.ops[-1].data["source_text"] == "not finished yet"


def test_restyling_a_finished_answer_rewraps_on_its_lines(app) -> None:
    app.click(62, 115)
    text = "the particles collide more often " * 5
    app.type(text)
    app.finish()
    app.win.set_tool("select")
    op = app.tab.active_write_ops()[0]
    app.tab.resize_write_op(op.id, new_size=20.0)
    rows = app.answers()[0]
    assert {y for _t, _x, y in rows} <= {118.5, 142.5, 166.5, 190.5} and len(rows) > 2
    app.tab.restyle_write_op(app.tab.selected_write_id, bold=True)
    app.tab.edit_write_op(app.tab.selected_write_id)
    assert app.tool.text == text, "wrapped rows must not turn into separate paragraphs"


def test_shortcuts_come_back_exactly_as_defined(app) -> None:
    app.click(62, 115)
    assert app.win.undo_action.shortcuts() == []
    app.type("wHt 1")
    app.key(Key.Key_Escape)
    assert app.tab.tool_name == "write" and app.answers()[0][0][0] == "wHt 1"
    app.qapp.processEvents()
    assert [k.toString() for k in app.win.timer_action.shortcuts()] == ["Ctrl+T"]
    assert "Ctrl+=" in [k.toString() for k in app.win.zoom_in_action.shortcuts()]
    assert [k.toString() for k in app.win.undo_action.shortcuts()] == ["Ctrl+Z"]


def test_undo_after_inserting_a_page_refreshes_the_right_page(app) -> None:
    app.click(62, 115)
    app.type("moves down")
    app.finish()
    app.tab.insert_blank_pages(0, 1, 595.0, 842.0, {"pattern": "blank"})
    app.wait(lambda: app.tab.page_count == 3)
    op = app.tab.active_write_ops()[0]
    app.tab.move_write_op(op.id, 5.0, 0.0)
    asked = []
    app.tab._rebuild = lambda structural=False, affected_pages=None: asked.append(affected_pages)
    app.tab.undo_action()
    assert asked == [[1]]


@pytest.mark.parametrize("name, path", fonts_ui.DEFAULT_HANDWRITING_FONTS)
@pytest.mark.parametrize("bold", [False, True])
def test_screen_and_pdf_agree_on_text_width(qapp, name: str, path: str, bold: bool) -> None:
    file = str(Path(fonts_ui.__file__).parent / path)
    text = "AVATAR Wave To Yo, office waffle collide fjord"
    width = fonts_ui.text_width(fonts_ui.register_font(file), text, 14.0, bold=bold)
    assert width == pytest.approx(pymupdf.Font(fontfile=file).text_length(text, 14.0), abs=0.4)


def test_answers_from_older_versions_keep_their_rows(qapp) -> None:
    """Rows saved with other letter widths, or without the typed source."""
    from inkipdf.tools.typing_engine import printed_rows
    from inkipdf.tools.write import open_answer

    file = str(Path(fonts_ui.__file__).parent / "assets/fonts/Kalam-Regular.ttf")
    rows = ["a long first row that reaches beyond the recorded right edge", "short", "then this"]
    data = {"fontfile": file, "color": [0, 0, 0], "box_x0": 60.0, "box_x1": 300.0,
            "lines": [{"text": text, "x": 60.0, "y": 100.0 + 20 * i, "size": 14.0}
                      for i, text in enumerate(rows)]}
    for source in (None, " ".join(rows)):
        text, frame, style = open_answer({**data, "source_text": source})
        shown = printed_rows(style.layout(text, frame))
        assert [(row["text"], row["y"]) for row in shown] == [
            (row["text"], row["y"]) for row in data["lines"]]
