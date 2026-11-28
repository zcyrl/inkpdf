"""Scroll tool and touchscreen input tests."""

from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QEventPoint, QMouseEvent
from PyQt6.QtWidgets import QApplication

from inkipdf.settings import Settings
from inkipdf.tools.scroll import ScrollTool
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
    view.set_document("scroll-test", [{"width": 595.0, "height": 842.0, "rotation": 0}])
    view.set_zoom(2.0)
    qapp.processEvents()
    return view


def _mouse(view: PdfView, ev_type: QEvent.Type, x: float, y: float,
           button: Qt.MouseButton, buttons: Qt.MouseButton) -> QMouseEvent:
    return QMouseEvent(ev_type, QPointF(x, y), button, buttons, Qt.KeyboardModifier.NoModifier)


def test_scroll_tool_drags_the_page(view: PdfView) -> None:
    tool = ScrollTool(view, SimpleNamespace(message=lambda *a: None))
    view.set_tool(tool)
    vsb, hsb = view.verticalScrollBar(), view.horizontalScrollBar()
    vsb.setValue(300)
    hsb.setValue(50)
    tool.mouse_press(None, None, _mouse(view, QEvent.Type.MouseButtonPress, 400, 400,
                                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
    tool.mouse_move(None, None, _mouse(view, QEvent.Type.MouseMove, 340, 330,
                                       Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
    tool.mouse_release(None, None, _mouse(view, QEvent.Type.MouseButtonRelease, 340, 330,
                                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))
    assert hsb.value() == 110, "dragging left must move the view right"
    assert vsb.value() == 370, "dragging up must move the view down"


class _FakePoint:
    def __init__(self, pid: int, state: QEventPoint.State, pos: tuple[float, float]) -> None:
        self._id = pid
        self._state = state
        self._pos = QPointF(*pos)

    def id(self) -> int:
        return self._id

    def state(self) -> QEventPoint.State:
        return self._state

    def position(self) -> QPointF:
        return self._pos


class _FakeTouchEvent:
    def __init__(self, points: list[_FakePoint]) -> None:
        self._points = points

    def points(self) -> list[_FakePoint]:
        return self._points

    def touchPoints(self) -> list[_FakePoint]:
        return self._points

    def accept(self) -> None:
        pass


def test_two_finger_drag_scrolls(view: PdfView) -> None:
    vsb = view.verticalScrollBar()
    vsb.setValue(400)
    started = vsb.value()
    pressed = [
        _FakePoint(1, QEventPoint.State.Pressed, (200, 300)),
        _FakePoint(2, QEventPoint.State.Pressed, (400, 300)),
    ]
    view._touch_event(_FakeTouchEvent(pressed))
    moved = [
        _FakePoint(1, QEventPoint.State.Updated, (200, 380)),
        _FakePoint(2, QEventPoint.State.Updated, (400, 380)),
    ]
    view._touch_event(_FakeTouchEvent(moved))
    assert vsb.value() < started, "fingers moving down must scroll the content down"
    released = [
        _FakePoint(1, QEventPoint.State.Released, (200, 380)),
        _FakePoint(2, QEventPoint.State.Released, (400, 380)),
    ]
    view._touch_event(_FakeTouchEvent(released))


def test_two_finger_spread_zooms(view: PdfView) -> None:
    before = view.zoom
    view._touch_event(_FakeTouchEvent([
        _FakePoint(1, QEventPoint.State.Pressed, (200, 400)),
        _FakePoint(2, QEventPoint.State.Pressed, (400, 400)),
    ]))
    view._touch_event(_FakeTouchEvent([
        _FakePoint(1, QEventPoint.State.Updated, (140, 400)),
        _FakePoint(2, QEventPoint.State.Updated, (460, 400)),
    ]))
    assert view.zoom > before * 1.2, "spreading fingers must zoom in"
    view._touch_event(_FakeTouchEvent([
        _FakePoint(1, QEventPoint.State.Released, (140, 400)),
        _FakePoint(2, QEventPoint.State.Released, (460, 400)),
    ]))


def test_single_finger_drives_ink_tools(view: PdfView) -> None:
    """One finger replays press/move/release on drawing/writing tools."""
    class RecordingScroll(ScrollTool):
        name = "write"  # pretend to be an ink tool

        def __init__(self, *a) -> None:
            super().__init__(*a)
            self.events: list[str] = []

        def mouse_press(self, *a) -> bool:
            self.events.append("press")
            return True

        def mouse_move(self, *a) -> bool:
            self.events.append("move")
            return True

        def mouse_release(self, *a) -> bool:
            self.events.append("release")
            return True

    tool = RecordingScroll(view, SimpleNamespace(message=lambda *a: None))
    view.set_tool(tool)
    view._touch_event(_FakeTouchEvent([_FakePoint(1, QEventPoint.State.Pressed, (300, 300))]))
    view._touch_event(_FakeTouchEvent([_FakePoint(1, QEventPoint.State.Updated, (320, 330))]))
    view._touch_event(_FakeTouchEvent([_FakePoint(1, QEventPoint.State.Released, (320, 330))]))
    assert tool.events == ["press", "move", "release"], (
        f"one finger must replay press/move/release on ink tools, got {tool.events}"
    )


def test_single_finger_scrolls_in_select_and_scroll_mode(view: PdfView) -> None:
    """In Select/Scroll mode a finger scrolls — no phantom clicks or selections."""
    class RecordingScroll(ScrollTool):
        def __init__(self, *a) -> None:
            super().__init__(*a)
            self.events: list[str] = []

        def mouse_press(self, *a) -> bool:
            self.events.append("press")
            return True

        def mouse_move(self, *a) -> bool:
            self.events.append("move")
            return True

        def mouse_release(self, *a) -> bool:
            self.events.append("release")
            return True

    tool = RecordingScroll(view, SimpleNamespace(message=lambda *a: None))
    view.set_tool(tool)
    vsb = view.verticalScrollBar()
    vsb.setValue(400)
    started = vsb.value()
    view._touch_event(_FakeTouchEvent([_FakePoint(1, QEventPoint.State.Pressed, (300, 300))]))
    view._touch_event(_FakeTouchEvent([_FakePoint(1, QEventPoint.State.Updated, (300, 380))]))
    view._touch_event(_FakeTouchEvent([_FakePoint(1, QEventPoint.State.Released, (300, 380))]))
    assert tool.events == [], "fingers must not click the page in Scroll mode"
    assert vsb.value() < started, "finger drag must scroll the content"


def test_touch_is_accepted_on_viewport(view: PdfView) -> None:
    assert bool(view.viewport().testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents))


def test_junk_touch_frame_cannot_break_zooming(view: PdfView) -> None:
    """A glitchy frame (NaN/garbage coordinates) must be skipped, not fatal."""
    import math

    view._touch_event(_FakeTouchEvent([
        _FakePoint(1, QEventPoint.State.Pressed, (200, 400)),
        _FakePoint(2, QEventPoint.State.Pressed, (400, 400)),
    ]))
    before = view.zoom
    # NaN positions from a glitched touch frame
    view._touch_event(_FakeTouchEvent([
        _FakePoint(1, QEventPoint.State.Updated, (float("nan"), 400)),
        _FakePoint(2, QEventPoint.State.Updated, (460, 400)),
    ]))
    assert view.zoom == before, "junk frame must not change zoom"
    # absurd spread in one frame must be clamped, not flung
    view._touch_event(_FakeTouchEvent([
        _FakePoint(1, QEventPoint.State.Updated, (1.0, 400)),
        _FakePoint(2, QEventPoint.State.Updated, (5000.0, 400)),
    ]))
    assert view.zoom <= before * 5.0 + 0.01, "single-frame zoom factor must be clamped"
    view._touch_event(_FakeTouchEvent([
        _FakePoint(1, QEventPoint.State.Released, (1.0, 400)),
        _FakePoint(2, QEventPoint.State.Released, (5000.0, 400)),
    ]))


def test_real_touch_event_two_finger_scroll(view: PdfView) -> None:
    """A genuine QTouchEvent (PyQt6 .points() API) must scroll, not crash."""
    from PyQt6.QtGui import QTouchEvent

    vsb = view.verticalScrollBar()
    vsb.setValue(400)
    started = vsb.value()
    view._touch_event(QTouchEvent(
        QEvent.Type.TouchBegin, None, Qt.KeyboardModifier.NoModifier,
        [
            QEventPoint(1, QEventPoint.State.Pressed, QPointF(200, 300), QPointF(200, 300)),
            QEventPoint(2, QEventPoint.State.Pressed, QPointF(400, 300), QPointF(400, 300)),
        ],
    ))
    view._touch_event(QTouchEvent(
        QEvent.Type.TouchUpdate, None, Qt.KeyboardModifier.NoModifier,
        [
            QEventPoint(1, QEventPoint.State.Updated, QPointF(200, 380), QPointF(200, 380)),
            QEventPoint(2, QEventPoint.State.Updated, QPointF(400, 380), QPointF(400, 380)),
        ],
    ))
    assert vsb.value() < started, "real touch event must scroll the content down"
    view._touch_event(QTouchEvent(
        QEvent.Type.TouchEnd, None, Qt.KeyboardModifier.NoModifier,
        [
            QEventPoint(1, QEventPoint.State.Released, QPointF(200, 380), QPointF(200, 380)),
            QEventPoint(2, QEventPoint.State.Released, QPointF(400, 380), QPointF(400, 380)),
        ],
    ))


def test_real_touch_event_pinch_zooms(view: PdfView) -> None:
    """A genuine QTouchEvent pinch must zoom without crashing (regression)."""
    from PyQt6.QtGui import QTouchEvent

    before = view.zoom
    view._touch_event(QTouchEvent(
        QEvent.Type.TouchBegin, None, Qt.KeyboardModifier.NoModifier,
        [
            QEventPoint(1, QEventPoint.State.Pressed, QPointF(250, 400), QPointF(250, 400)),
            QEventPoint(2, QEventPoint.State.Pressed, QPointF(350, 400), QPointF(350, 400)),
        ],
    ))
    view._touch_event(QTouchEvent(
        QEvent.Type.TouchUpdate, None, Qt.KeyboardModifier.NoModifier,
        [
            QEventPoint(1, QEventPoint.State.Updated, QPointF(180, 400), QPointF(180, 400)),
            QEventPoint(2, QEventPoint.State.Updated, QPointF(420, 400), QPointF(420, 400)),
        ],
    ))
    assert view.zoom > before * 1.2, "real pinch must zoom in"
    view._touch_event(QTouchEvent(
        QEvent.Type.TouchEnd, None, Qt.KeyboardModifier.NoModifier,
        [
            QEventPoint(1, QEventPoint.State.Released, QPointF(180, 400), QPointF(180, 400)),
            QEventPoint(2, QEventPoint.State.Released, QPointF(420, 400), QPointF(420, 400)),
        ],
    ))


def test_touch_exception_never_kills_the_view(view: PdfView, monkeypatch: pytest.MonkeyPatch) -> None:
    """The event filter must swallow errors from the touch path (PyQt6 aborts otherwise)."""
    from PyQt6.QtGui import QTouchEvent

    def boom(self, event):
        raise RuntimeError("synthetic touch failure")

    monkeypatch.setattr(PdfView, "_touch_event", boom)
    real_event = QTouchEvent(QEvent.Type.TouchBegin, None, Qt.KeyboardModifier.NoModifier, [])
    assert view.eventFilter(view.viewport(), real_event) is True, (
        "event filter must return True and keep the app alive"
    )
