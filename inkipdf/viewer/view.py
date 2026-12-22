"""The QGraphicsView based PDF page viewer."""

from __future__ import annotations

import functools
import math
import time
from typing import Any, Callable

from PyQt6.QtCore import (QEasingCurve, QEvent, QPoint, QPointF, QRectF, Qt,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import (QColor, QEventPoint, QGuiApplication, QImage, QKeyEvent, QMouseEvent,
                         QNativeGestureEvent, QPainter, QTouchEvent, QTransform,
                         QWheelEvent)
from PyQt6.QtWidgets import QFrame, QGraphicsScene, QGraphicsView

from ..settings import Settings
from ..ui_theme import (active_theme, parse_color_rgba,
                        scrollbar_inset_stylesheet)
from .page_item import PageItem
from .search import SearchState
from .selection import (Selection, WordBox, build_words, line_indices,
                        paragraph_indices, range_indices, word_index_at,
                        word_indices, words_in_rect)
from .tile_cache import TileCache


class PdfView(QGraphicsView):
    page_changed = pyqtSignal(int)
    zoom_changed = pyqtSignal(float)
    render_requested = pyqtSignal(int, float, float, str, int)  # page, scale, dpr, quality, token
    tile_render_requested = pyqtSignal(int, float, float, object, int)  # page, scale, dpr, clip, token
    link_clicked = pyqtSignal(str)
    selection_changed = pyqtSignal()
    cursor_page_changed = pyqtSignal(int)
    view_changed = pyqtSignal()
    wanted_changed = pyqtSignal(object)  # set[int]: pages worth rendering now

    GAP = 18.0
    MARGIN = 24.0
    _DEEP_ZOOM_PIXEL_THRESHOLD = 4_500_000
    _BASE_TILE_MAX_PIXELS = 2_400_000

    @staticmethod
    def _guarded(method: Callable) -> Callable:
        """Wrap a Qt event handler so an error costs one event, not the app.

        PyQt6 aborts the whole process when an exception escapes a virtual
        method (mouse/key/paint handlers).  Users hit this as "the app closed
        randomly" — every handler that processes input must be safe.
        """
        @functools.wraps(method)
        def wrapper(self: "PdfView", *args: Any, **kwargs: Any) -> Any:
            try:
                return method(self, *args, **kwargs)
            except Exception:
                try:
                    self._log_input_error(method.__name__)
                except Exception:
                    pass
        return wrapper

    def __init__(self, settings: Settings, cache: TileCache, parent: Any = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.cache = cache
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setBackgroundBrush(parse_color_rgba(active_theme().canvas))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)
        self.top_inset = 0.0
        self.bottom_inset = 0.0
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setRenderHints(QPainter.RenderHint.Antialiasing)
        # Full viewport updates turn off QGraphicsView's scroll blitting.  With
        # fractional display scaling (125 %/150 % on Wayland) the blitted strip
        # lands on half pixels and leaves thin dark seams across the page -
        # the "random black lines".  Page images are native RGB32, so a full
        # repaint is cheap.
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setOptimizationFlag(QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing, True)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        self.doc_id = ""
        self.pages: list[PageItem] = []
        self.page_sizes: list[tuple[float, float, int]] = []
        self.zoom = 1.0
        self.mode = settings.page_mode
        self.fit_mode: str | None = None
        self.view_rotation = 0
        self.color_mode = "invert" if settings.invert_colors else ("sepia" if settings.sepia else "normal")
        self.current_page = 0
        self._gen = 0
        self._page_tokens: dict[int, int] = {}
        self._tile_tokens: dict[int, int] = {}
        self._token_seq = 0
        self._pending: dict[tuple[int, str, float], int] = {}
        self._tile_pending: dict[int, int] = {}
        self._visible: set[int] = set()
        self._fit_retry_scheduled = False
        self._single_wheel_until = 0.0
        self._sharp_timer = QTimer(self)
        self._sharp_timer.setSingleShot(True)
        self._sharp_timer.setInterval(90)
        self._sharp_timer.timeout.connect(self._request_sharp)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(20)
        self._scroll_timer.timeout.connect(self._update_visible)
        # Zoom renders are debounced: while the user is zooming the current
        # image is simply stretched; one sharp render fires when they stop.
        self._zoom_settle = QTimer(self)
        self._zoom_settle.setSingleShot(True)
        self._zoom_settle.setInterval(130)
        self._zoom_settle.timeout.connect(self._zoom_settled)
        # Touchpad pinch also synthesises plain wheel events, which used to
        # scroll the page while zooming.  Suppress wheels during/after a pinch.
        self._pinch_active = False
        self._pinch_until = 0.0

        self.words: dict[int, list[WordBox]] = {}
        self.links: dict[int, list[dict[str, Any]]] = {}
        self.text_lines: dict[int, list[dict[str, Any]]] = {}
        self.detected_lines: dict[int, list[dict[str, Any]]] = {}
        self.search = SearchState()
        self.debug_overlay = False
        self.selection: Selection | None = None
        self.tool: Any = None

        self._cursor_pos = QPoint(0, 0)
        self._press_screen: QPoint | None = None
        self._panning = False
        self._pan_origin: QPoint | None = None
        self._space_down = False
        self._space_panned = False
        self._space_shift = False
        self._g_pending = False

        scroll = self.verticalScrollBar()
        scroll.valueChanged.connect(self._on_scrolled)
        scroll.valueChanged.connect(lambda _v: self.view_changed.emit())
        self.horizontalScrollBar().valueChanged.connect(self._on_scrolled)
        self.horizontalScrollBar().valueChanged.connect(lambda _v: self.view_changed.emit())

        # Touch input: without accepting touch events, touchscreen taps and
        # drags never reached the tools.  One finger drives the active tool
        # exactly like the mouse; two fingers scroll and pinch-zoom.
        self._touch_tool_pressed = False
        self._touch_two = False
        self._touch_finger_scroll = False
        self._touch_scroll_last: QPointF | None = None
        self._touch_zoom_base = 1.0
        self._touch_dist0 = 1.0
        self._touch_last_centroid: QPointF | None = None
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.viewport().installEventFilter(self)

    # -- document --------------------------------------------------------
    def set_document(self, doc_id: str, pages: list[dict[str, Any]]) -> None:
        self.doc_id = doc_id
        self._scene.clear()
        self.pages.clear()
        self.words.clear()
        self.links.clear()
        self.text_lines.clear()
        self.detected_lines.clear()
        self.selection = None
        self.search = SearchState()
        self.page_sizes = [(float(p["width"]), float(p["height"]), int(p.get("rotation", 0))) for p in pages]
        for index, (width, height, rotation) in enumerate(self.page_sizes):
            item = PageItem(index, width, height, rotation)
            item.setParentItem(None)
            self._scene.addItem(item)
            self.pages.append(item)
        self._relayout()
        self.go_to_page(0)

    def _bump_generation(self) -> None:
        """Advance render generation and clear pending slots so stale drops never wedge pages."""
        self._gen += 1
        self._pending.clear()
        self._tile_pending.clear()

    def _dpr(self) -> float:
        try:
            dpr = float(self.devicePixelRatioF())
            if math.isfinite(dpr) and dpr >= 1.0:
                return dpr
        except Exception:
            pass
        screen = QGuiApplication.primaryScreen()
        return float(screen.devicePixelRatio()) if screen is not None else 1.0

    def set_color_mode(self, mode: str) -> None:
        if mode == self.color_mode:
            return
        self.color_mode = mode
        for item in self.pages:
            item.clear_image()
        self._bump_generation()
        self._update_visible(force=True)

    def replace_pages(self, pages: list[dict[str, Any]], keep_page: int | None = None) -> None:
        """Rebuild page items after a structural edit, keeping zoom/mode."""
        if keep_page is None:
            keep_page = self.current_page
        self._scene.clear()
        self.pages.clear()
        self.words.clear()
        self.links.clear()
        self.text_lines.clear()
        self.detected_lines.clear()
        self.selection = None
        self.search = SearchState()
        self._visible.clear()
        self._pending.clear()
        self._tile_pending.clear()
        self._page_tokens.clear()
        self._tile_tokens.clear()
        self.page_sizes = [
            (float(p["width"]), float(p["height"]), int(p.get("rotation", 0)))
            for p in pages
        ]
        for index, (width, height, rotation) in enumerate(self.page_sizes):
            item = PageItem(index, width, height, rotation)
            item.setParentItem(None)
            self._scene.addItem(item)
            self.pages.append(item)
        if not self.pages:
            self.current_page = 0
            self._scene.setSceneRect(QRectF(0, 0, 100, 100))
            self.viewport().update()
            return
        self.current_page = max(0, min(int(keep_page), len(self.pages) - 1))
        self._bump_generation()
        self._relayout()
        self.go_to_page(self.current_page)
        self.viewport().update()


    def update_theme(self) -> None:
        """Re-read the active theme after the user switches palettes."""
        self.setBackgroundBrush(parse_color_rgba(active_theme().canvas))
        if self.top_inset > 0.0 or self.bottom_inset > 0.0:
            self.verticalScrollBar().setStyleSheet(
                scrollbar_inset_stylesheet(active_theme(), self.top_inset, self.bottom_inset)
            )
        self._scene.update()
        self.viewport().update()
        self.view_changed.emit()

    def set_chrome_insets(self, top: float, bottom: float) -> None:
        """Reserve top/bottom canvas padding so pages rest cleanly between floating bars."""
        top = max(0.0, float(top))
        bottom = max(0.0, float(bottom))
        if abs(top - self.top_inset) < 0.5 and abs(bottom - self.bottom_inset) < 0.5:
            return
        anchor = self._anchor() if self.pages else None
        self.top_inset = top
        self.bottom_inset = bottom
        if top > 0.0 or bottom > 0.0:
            self.verticalScrollBar().setStyleSheet(
                scrollbar_inset_stylesheet(active_theme(), top, bottom)
            )
        else:
            self.verticalScrollBar().setStyleSheet("")
        self._relayout()
        if self.fit_mode == "page":
            self.fit_page()
        elif anchor is not None:
            self._restore_anchor(anchor)
        self.viewport().update()
        self.view_changed.emit()

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def generation(self) -> int:
        return self._gen

    # -- layout ----------------------------------------------------------
    def _relayout(self) -> None:
        if not self.pages:
            self._scene.setSceneRect(QRectF(0, 0, 100, 100))
            return
        for item in self.pages:
            item.set_zoom(self.zoom)
            item.setVisible(True)
        if self.mode == "single":
            index = max(0, min(self.current_page, len(self.pages) - 1))
            for pos, item in enumerate(self.pages):
                item.setVisible(pos == index)
            item = self.pages[index]
            top_pad = self.top_inset + (self.MARGIN if self.top_inset > 0.0 else 0.0)
            bottom_pad = self.bottom_inset + (self.MARGIN if self.bottom_inset > 0.0 else 0.0)
            item.setPos(0, top_pad)
            width = item.page_width * self.zoom
            height = item.page_height * self.zoom + top_pad + bottom_pad
            self._scene.setSceneRect(QRectF(0, 0, width, height))
            self._update_scrollbars(width, height)
            return
        rows: list[list[int]] = []
        if self.mode == "two":
            for start in range(0, len(self.pages), 2):
                rows.append(list(range(start, min(start + 2, len(self.pages)))))
        elif self.mode == "book":
            rows.append([0])
            for start in range(1, len(self.pages), 2):
                rows.append(list(range(start, min(start + 2, len(self.pages)))))
        else:
            rows = [[index] for index in range(len(self.pages))]
        measured: list[tuple[list[int], float, float]] = []
        scene_width = 0.0
        for row in rows:
            row_width = sum(self.pages[i].page_width * self.zoom for i in row) + self.GAP * (len(row) - 1)
            row_height = max(self.pages[i].page_height * self.zoom for i in row)
            measured.append((row, row_width, row_height))
            scene_width = max(scene_width, row_width)
        y = self.MARGIN + self.top_inset
        for row, row_width, row_height in measured:
            row_x = self.MARGIN + (scene_width - row_width) / 2
            x = row_x
            for item_index in row:
                item = self.pages[item_index]
                item.setPos(round(x), round(y))  # whole pixels: crisp edges
                x += item.page_width * self.zoom + self.GAP
            y += row_height + self.GAP
        width = scene_width + self.MARGIN * 2
        height = max(100.0, y - self.GAP + self.MARGIN + self.bottom_inset)
        self._scene.setSceneRect(QRectF(0, 0, width, height))

    def _update_scrollbars(self, width: float, height: float) -> None:
        # QGraphicsView keeps scrollbar ranges in sync with sceneRect; this
        # helper only exists to refresh the viewport after a layout change.
        self.viewport().update()

    def set_mode(self, mode: str) -> None:
        if mode not in {"continuous", "single", "two", "book"}:
            return
        anchor = self._anchor()
        self.mode = mode
        self._relayout()
        self._restore_anchor(anchor)
        self._bump_generation()
        self._update_visible(force=True)

    # -- zoom ------------------------------------------------------------
    def set_zoom(self, zoom: float, anchor_pos: QPoint | None = None, fit: bool = False) -> None:
        zoom = max(0.25, min(8.0, float(zoom)))
        anchor_screen = (self.viewport().rect().center() if anchor_pos is None
                         else QPoint(anchor_pos))
        anchor = self._anchor(anchor_screen)
        self.zoom = zoom
        if not fit:
            self.fit_mode = None
        for item in self.pages:
            if item.tile_image is not None and abs(item.tile_scale - zoom) > 0.05:
                item.clear_tile()
        self._relayout()
        self._restore_anchor(anchor, anchor_screen)
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()
        self._bump_generation()
        # Defer re-rendering until the zoom gesture settles.  Re-rendering on
        # every pinch/wheel step flooded the worker and washed the page out.
        self._zoom_settle.start()

    def _zoom_settled(self) -> None:
        self._update_visible(force=True)

    def fit_width(self) -> None:
        if not self.pages:
            return
        if self.viewport().width() < 120 and not self.isVisible():
            if not self._fit_retry_scheduled:
                self._fit_retry_scheduled = True
                QTimer.singleShot(80, self._retry_fit_width)
            return
        page = self.pages[max(0, min(self.current_page, len(self.pages) - 1))]
        width = self.viewport().height() if self.view_rotation % 180 else self.viewport().width()
        available = max(120, width - 2 * self.MARGIN)
        target_width = page.page_width
        if self.mode in {"two", "book"}:
            target_width = page.page_width * 2 + self.GAP
        self.fit_mode = "width"
        self.set_zoom(available / max(1.0, target_width), fit=True)

    def _retry_fit_width(self) -> None:
        self._fit_retry_scheduled = False
        if self.fit_mode == "width" or self.pages:
            self.fit_width()

    def fit_page(self) -> None:
        if not self.pages:
            return
        page = self.pages[max(0, min(self.current_page, len(self.pages) - 1))]
        width = self.viewport().height() if self.view_rotation % 180 else self.viewport().width()
        height = self.viewport().width() if self.view_rotation % 180 else self.viewport().height()
        available_w = max(120, width - 2 * self.MARGIN)
        available_h = max(120, height - 2 * self.MARGIN - self.top_inset - self.bottom_inset)
        target_width = page.page_width
        if self.mode in {"two", "book"}:
            target_width = page.page_width * 2 + self.GAP
        self.fit_mode = "page"
        self.set_zoom(min(available_w / target_width, available_h / page.page_height), fit=True)

    def rotate_view(self, delta: int = 90) -> None:
        self.view_rotation = (self.view_rotation + delta) % 360
        self.setTransform(QTransform().rotate(self.view_rotation))
        self.fit_mode = None
        self._bump_generation()
        self._update_visible(force=True)
        self.view_changed.emit()

    def reset_view_rotation(self) -> None:
        self.view_rotation = 0
        self.setTransform(QTransform())
        self.fit_mode = None
        self._bump_generation()
        self._update_visible(force=True)
        self.view_changed.emit()

    def zoom_in(self) -> None:
        self.set_zoom(self.zoom * 1.2)

    def zoom_out(self) -> None:
        self.set_zoom(self.zoom / 1.2)

    def _anchor(self, screen_pos: QPoint | None = None) -> tuple[int, float, float]:
        pos = screen_pos if screen_pos is not None else self.viewport().rect().center()
        if isinstance(pos, QPointF):
            pos = pos.toPoint()
        scene_pos = self.mapToScene(pos)
        item = self._item_at_scene(scene_pos)
        if item is None:
            return (self.current_page, 0.5, 0.0)
        local = item.to_page(item.mapFromScene(scene_pos))
        return (item.index, max(0.0, min(1.0, local.y() / max(1.0, item.page_height))),
                local.x() / max(1.0, item.page_width))

    def _restore_anchor(self, anchor: tuple[int, float, float],
                        screen_pos: QPoint | None = None) -> None:
        """Scroll so that the anchored page point sits at ``screen_pos`` again.

        Using viewport pixel deltas works identically for 0°, 90°, 180° and 270°
        view rotations while preserving exact sub-pixel zoom anchoring.
        """
        index, fraction, x_fraction = anchor
        if not self.pages or index >= len(self.pages):
            return
        pos = screen_pos if screen_pos is not None else self.viewport().rect().center()
        if self.mode == "single":
            self.current_page = index
        item = self.pages[index]
        target_x = item.pos().x() + x_fraction * item.page_width * self.zoom
        target_y = item.pos().y() + fraction * item.page_height * self.zoom
        if self.view_rotation % 360 == 0:
            current = self.mapToScene(pos)
            dx = target_x - current.x()
            dy = target_y - current.y()
        else:
            mapped = self.mapFromScene(QPointF(target_x, target_y))
            dx = float(mapped.x() - pos.x())
            dy = float(mapped.y() - pos.y())
        self.verticalScrollBar().setValue(int(round(self.verticalScrollBar().value() + dy)))
        self.horizontalScrollBar().setValue(int(round(self.horizontalScrollBar().value() + dx)))

    # -- navigation ------------------------------------------------------
    def go_to_page(self, index: int) -> None:
        if not self.pages:
            return
        index = max(0, min(index, len(self.pages) - 1))
        self.current_page = index
        if self.mode == "single":
            self._relayout()
            self.verticalScrollBar().setValue(0)
        else:
            item = self.pages[index]
            if self.view_rotation % 360 != 0:
                self.centerOn(item.sceneBoundingRect().center())
            elif index == 0 and self.top_inset > 0.0:
                self.verticalScrollBar().setValue(0)
            else:
                scroll_y = max(0, int(item.pos().y() - self.top_inset - 8))
                self.verticalScrollBar().setValue(scroll_y)
        self.page_changed.emit(index)
        self._update_visible(force=True)
        self.view_changed.emit()

    def scroll_to_rect(self, page: int, rect: QRectF) -> None:
        """Scroll smoothly so ``rect`` (in PDF points on ``page``) sits clearly in view."""
        if not self.pages or not (0 <= page < len(self.pages)):
            return
        if self.mode == "single" and page != self.current_page:
            self.current_page = page
            self._relayout()
            self.page_changed.emit(page)
        item = self.pages[page]
        scene_pt = item.pos() + QPointF(rect.center().x() * self.zoom, rect.center().y() * self.zoom)
        if self.view_rotation % 360 != 0:
            self.centerOn(scene_pt)
        else:
            vp = self.viewport().rect()
            usable_h = max(40.0, vp.height() - self.top_inset - self.bottom_inset)
            desired_y = self.top_inset + usable_h * 0.42
            current = self.mapToScene(QPoint(vp.center().x(), int(round(desired_y))))
            self.verticalScrollBar().setValue(
                int(round(self.verticalScrollBar().value() + scene_pt.y() - current.y()))
            )
            self.horizontalScrollBar().setValue(
                int(round(self.horizontalScrollBar().value() + scene_pt.x() - current.x()))
            )
        self.current_page = page
        self.page_changed.emit(page)
        self._update_visible(force=True)
        self.view_changed.emit()

    def ensure_visible(self, page: int, rect: QRectF, margin: float = 28.0) -> None:
        """Scroll just enough to show ``rect`` (PDF points); no-op if visible."""
        if not 0 <= page < len(self.pages) or not self.pages[page].isVisible():
            return
        item = self.pages[page]
        shown = self.mapFromScene(item.mapToScene(QRectF(
            rect.x() * self.zoom, rect.y() * self.zoom,
            rect.width() * self.zoom, rect.height() * self.zoom))).boundingRect()
        port = self.viewport().rect().adjusted(
            int(margin), int(self.top_inset + margin),
            -int(margin), -int(self.bottom_inset + margin))
        for low, high, port_low, port_high, bar in (
            (shown.top(), shown.bottom(), port.top(), port.bottom(), self.verticalScrollBar()),
            (shown.left(), shown.right(), port.left(), port.right(), self.horizontalScrollBar()),
        ):
            if high > port_high:
                bar.setValue(bar.value() + high - port_high)
            elif low < port_low:
                bar.setValue(bar.value() + low - port_low)

    # -- input methods ---------------------------------------------------
    # Dead keys, Compose sequences, accents and emoji pickers only reach a
    # widget that declares itself a text field, so the page becomes one while
    # a typing tool has a caret on it.
    def set_text_input(self, enabled: bool) -> None:
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, enabled)
        if self.hasFocus():
            QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImEnabled)

    def text_input_moved(self) -> None:
        if self.hasFocus():
            QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImCursorRectangle)

    @_guarded
    def inputMethodEvent(self, event: Any) -> None:
        handler = getattr(self.tool, "input_method", None)
        if handler is None:
            event.ignore()
            return
        handler(event.preeditString(), event.commitString(),
                event.replacementStart(), event.replacementLength())
        event.accept()

    def inputMethodQuery(self, query: Qt.InputMethodQuery) -> Any:
        buffer = getattr(self.tool, "buffer", None)
        if query == Qt.InputMethodQuery.ImEnabled:
            return self.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        if buffer is not None:
            if query == Qt.InputMethodQuery.ImCursorRectangle:
                caret = self.tool.caret_rect()
                if caret is not None and 0 <= caret[0] < len(self.pages):
                    item, rect = self.pages[caret[0]], caret[1]
                    shown = self.mapFromScene(item.mapToScene(QRectF(
                        rect.x() * self.zoom, rect.y() * self.zoom,
                        1.0, rect.height() * self.zoom))).boundingRect()
                    return QRectF(shown)
            start, _end = buffer.paragraph_at(buffer.caret)
            if query == Qt.InputMethodQuery.ImSurroundingText:
                return buffer.text[start:_end]
            if query == Qt.InputMethodQuery.ImCursorPosition:
                return buffer.caret - start
            if query == Qt.InputMethodQuery.ImAnchorPosition:
                anchor = buffer.caret if buffer.anchor is None else buffer.anchor
                return max(0, min(_end, anchor) - start)
            if query == Qt.InputMethodQuery.ImCurrentSelection:
                return buffer.selected_text()
        return super().inputMethodQuery(query)

    def _spread_rows(self) -> list[list[int]]:
        n = len(self.pages)
        if n == 0:
            return []
        if self.mode == "two":
            return [list(range(start, min(start + 2, n))) for start in range(0, n, 2)]
        if self.mode == "book":
            rows = [[0]]
            for start in range(1, n, 2):
                rows.append(list(range(start, min(start + 2, n))))
            return rows
        return [[index] for index in range(n)]

    def next_page(self) -> None:
        if not self.pages:
            return
        if self.mode in {"two", "book"}:
            rows = self._spread_rows()
            cur_row = next((i for i, r in enumerate(rows) if self.current_page in r), 0)
            target_row = min(len(rows) - 1, cur_row + 1)
            self.go_to_page(rows[target_row][0])
            return
        self.go_to_page(self.current_page + 1)

    def previous_page(self) -> None:
        if not self.pages:
            return
        if self.mode in {"two", "book"}:
            rows = self._spread_rows()
            cur_row = next((i for i, r in enumerate(rows) if self.current_page in r), 0)
            target_row = max(0, cur_row - 1)
            self.go_to_page(rows[target_row][0])
            return
        self.go_to_page(self.current_page - 1)

    def scroll_pages(self, amount: int) -> None:
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + amount)

    def current_item(self) -> PageItem | None:
        if not self.pages:
            return None
        return self.pages[max(0, min(self.current_page, len(self.pages) - 1))]

    # -- visible rendering ----------------------------------------------
    def _on_scrolled(self) -> None:
        if not self._scroll_timer.isActive():
            self._scroll_timer.start()

    def _item_at_scene(self, point: QPointF) -> PageItem | None:
        for item in self._scene.items(point):
            if isinstance(item, PageItem):
                return item
        return None

    def item_at_view(self, pos: QPoint) -> tuple[PageItem | None, QPointF | None]:
        scene_pos = self.mapToScene(pos)
        item = self._item_at_scene(scene_pos)
        if item is None:
            return None, None
        return item, item.to_page(item.mapFromScene(scene_pos))

    def visible_page_indices(self) -> list[int]:
        rect = self.mapToScene(self.viewport().rect()).boundingRect()
        result = []
        for item in self.pages:
            if item.isVisible() and item.sceneBoundingRect().intersects(rect):
                result.append(item.index)
        return result

    def _is_deep_zoom(self, item: PageItem, dpr: float) -> bool:
        total = self.zoom * dpr
        return (item.page_width * item.page_height * total * total) > self._DEEP_ZOOM_PIXEL_THRESHOLD

    def _base_scale_for(self, item: PageItem, dpr: float) -> float:
        if not self._is_deep_zoom(item, dpr):
            return self.zoom
        area = max(1.0, item.page_width * item.page_height)
        max_total = (self._BASE_TILE_MAX_PIXELS / area) ** 0.5
        return max(0.25, min(self.zoom, max_total / max(1.0, dpr)))

    def _visible_clip_for(self, item: PageItem) -> tuple[float, float, float, float] | None:
        scene_vp = self.mapToScene(self.viewport().rect()).boundingRect()
        inter = item.sceneBoundingRect().intersected(scene_vp)
        if inter.isEmpty() or inter.width() < 2.0 or inter.height() < 2.0:
            return None
        local = item.mapRectFromScene(inter)
        x0 = local.left() / self.zoom
        y0 = local.top() / self.zoom
        x1 = local.right() / self.zoom
        y1 = local.bottom() / self.zoom
        pad_x = max(40.0, (x1 - x0) * 0.35)
        pad_y = max(40.0, (y1 - y0) * 0.35)
        cx0 = max(0.0, math.floor(x0 - pad_x))
        cy0 = max(0.0, math.floor(y0 - pad_y))
        cx1 = min(item.page_width, math.ceil(x1 + pad_x))
        cy1 = min(item.page_height, math.ceil(y1 + pad_y))
        if cx1 - cx0 < 2.0 or cy1 - cy0 < 2.0:
            return None
        return (float(cx0), float(cy0), float(cx1), float(cy1))

    def _tile_covers_visible(self, item: PageItem) -> bool:
        if item.tile_image is None or item.tile_rect is None:
            return False
        if abs(item.tile_scale - self.zoom) > 0.03:
            return False
        scene_vp = self.mapToScene(self.viewport().rect()).boundingRect()
        inter = item.sceneBoundingRect().intersected(scene_vp)
        if inter.isEmpty():
            return True
        local = item.mapRectFromScene(inter)
        vx0 = max(0.0, local.left() / self.zoom)
        vy0 = max(0.0, local.top() / self.zoom)
        vx1 = min(item.page_width, local.right() / self.zoom)
        vy1 = min(item.page_height, local.bottom() / self.zoom)
        tx0, ty0, tx1, ty1 = item.tile_rect
        return tx0 <= vx0 + 1.0 and ty0 <= vy0 + 1.0 and tx1 >= vx1 - 1.0 and ty1 >= vy1 - 1.0

    def _update_visible(self, force: bool = False) -> None:
        if not self.pages:
            return
        visible = self.visible_page_indices()
        center = self.mapToScene(self.viewport().rect().center())
        near = sorted(visible, key=lambda i: abs(self.pages[i].sceneBoundingRect().center().y() - center.y()))
        if near and near[0] != self.current_page:
            self.current_page = near[0]
            self.page_changed.emit(self.current_page)
        visible_set = set(visible)
        wanted = set()
        for index in visible:
            wanted.update(range(max(0, index - 1), min(len(self.pages), index + 2)))
        self._visible = wanted
        self.wanted_changed.emit(set(wanted))
        dpr = self._dpr()
        for index in sorted(wanted):
            item = self.pages[index]
            base_scale = self._base_scale_for(item, dpr)
            key = self._key(index, base_scale, "sharp", dpr)
            cached = self.cache.get(key)
            if cached is not None and (item.image is None or abs(item.image_scale - base_scale) > 0.01):
                item.set_image(cached, base_scale, "sharp")
            if item.image is None and item._last_image is None and index in visible_set:
                # Truly unrendered page: request a fast low-res preview immediately.
                self._request_render(index, "low")
        self._sharp_timer.start()

    def _key(self, page: int, scale: float, quality: str, dpr: float = 1.0) -> tuple:
        return (self.doc_id, page, round(scale, 3), round(dpr, 2), self.color_mode, quality)

    def _request_render(self, page: int, quality: str) -> None:
        if not (0 <= page < len(self.pages)):
            return
        item = self.pages[page]
        dpr = self._dpr() if quality == "sharp" else 1.0
        if quality == "sharp":
            scale = self._base_scale_for(item, dpr)
        else:
            scale = max(0.25, min(self.zoom * 0.5, 0.55))
        key = self._key(page, scale, quality, dpr)
        cached = self.cache.get(key)
        if cached is not None:
            self.on_render(page, cached, scale, quality, 0, dpr=dpr)
            return
        pending_key = (page, quality, round(scale, 3))
        if pending_key in self._pending:
            return
        token = self._token_seq + 1
        self._token_seq = token
        self._pending[pending_key] = token
        if quality == "sharp":
            self._page_tokens[page] = token
        else:
            self._page_tokens.setdefault(page, token)
        self.render_requested.emit(page, scale, dpr, quality, token)

    def _request_deep_tile(self, page: int) -> None:
        if not (0 <= page < len(self.pages)):
            return
        item = self.pages[page]
        dpr = self._dpr()
        if not self._is_deep_zoom(item, dpr):
            item.clear_tile()
            return
        if self._tile_covers_visible(item):
            return
        clip = self._visible_clip_for(item)
        if clip is None:
            return
        token = self._token_seq + 1
        self._token_seq = token
        self._tile_tokens[page] = token
        self._tile_pending[page] = token
        self.tile_render_requested.emit(page, self.zoom, dpr, clip, token)

    def _request_sharp(self) -> None:
        if not self.pages:
            return
        visible_set = set(self.visible_page_indices())
        # Render actually visible pages first, then immediate neighbors.
        ordered = sorted(self._visible, key=lambda idx: (0 if idx in visible_set else 1, idx))
        dpr = self._dpr()
        for index in ordered:
            if 0 <= index < len(self.pages):
                item = self.pages[index]
                base_scale = self._base_scale_for(item, dpr)
                if item.image is None or item.quality != "sharp" or abs(item.image_scale - base_scale) > 0.02:
                    self._request_render(index, "sharp")
                if index in visible_set:
                    self._request_deep_tile(index)

    @_guarded
    def on_render_dropped(self, page: int, quality: str, scale: float) -> None:
        self._pending.pop((page, quality, round(scale, 3)), None)
        if quality == "tile":
            self._tile_pending.pop(page, None)

    def on_render(
        self,
        page: int,
        image: QImage,
        scale: float,
        quality: str,
        token: int,
        *,
        dpr: float | None = None,
        clip: tuple[float, float, float, float] | None = None,
    ) -> None:
        if page < 0 or page >= len(self.pages):
            return
        if clip is not None:
            if self._tile_pending.get(page) == token:
                self._tile_pending.pop(page, None)
            if token and token != self._tile_tokens.get(page):
                return
            if abs(scale - self.zoom) > 0.05:
                return
            self.pages[page].set_tile(image, tuple(float(v) for v in clip), scale)
            self.view_changed.emit()
            return
        self._pending.pop((page, quality, round(scale, 3)), None)
        item = self.pages[page]
        use_dpr = float(dpr) if dpr is not None else (self._dpr() if quality == "sharp" else 1.0)
        if quality == "sharp":
            if token and token != self._page_tokens.get(page):
                return
            expected = self._base_scale_for(item, use_dpr)
            if abs(scale - expected) > 0.06 and abs(scale - self.zoom) > 0.06:
                return
        else:
            if item.image is not None and item.quality == "sharp":
                return
        key = self._key(page, scale, quality, use_dpr)
        self.cache.put(key, image)
        if quality == "low" and item.image is not None and item.quality == "sharp" \
                and abs(item.image_scale - self._base_scale_for(item, self._dpr())) < 0.02:
            return
        item.set_image(image, scale, quality)
        self.view_changed.emit()

    def invalidate_page(self, page: int) -> None:
        self._page_tokens.pop(page, None)
        self._tile_tokens.pop(page, None)
        self._tile_pending.pop(page, None)
        for key in [k for k in self._pending if k[0] == page]:
            self._pending.pop(key, None)
        self.cache.invalidate_page(self.doc_id, page)
        if 0 <= page < len(self.pages):
            self.pages[page].clear_image()
        self._bump_generation()
        self._update_visible(force=True)
        self._sharp_timer.stop()
        self._request_sharp()

    def invalidate_pages(self, pages: list[int]) -> None:
        """Invalidate only the specified pages instead of wiping the whole cache."""
        if not pages:
            return
        for page in pages:
            self._page_tokens.pop(page, None)
            self._tile_tokens.pop(page, None)
            self._tile_pending.pop(page, None)
            self.cache.invalidate_page(self.doc_id, page)
            if 0 <= page < len(self.pages):
                self.pages[page].clear_image()
        self._bump_generation()
        self._update_visible(force=True)
        self._sharp_timer.stop()
        self._request_sharp()

    def invalidate_all(self) -> None:
        self._page_tokens.clear()
        self._tile_tokens.clear()
        self.cache.invalidate_doc(self.doc_id)
        for item in self.pages:
            item.clear_image()
        self._bump_generation()
        self._update_visible(force=True)
        self._sharp_timer.stop()
        self._request_sharp()

    # -- data ------------------------------------------------------------
    def set_words(self, page: int, raw_words: list[dict[str, Any]]) -> None:
        self.words[page] = build_words(page, raw_words)
        if self.debug_overlay:
            self._update_debug()

    def set_links(self, page: int, links: list[dict[str, Any]]) -> None:
        self.links[page] = links

    def set_text_lines(self, page: int, lines: list[dict[str, Any]]) -> None:
        self.text_lines[page] = lines

    def set_detected_lines(self, page: int, lines: list[dict[str, Any]]) -> None:
        self.detected_lines[page] = lines
        if self.debug_overlay:
            self._update_debug()

    def set_debug_overlay(self, enabled: bool) -> None:
        self.debug_overlay = enabled
        self._update_debug()

    def _update_debug(self) -> None:
        for item in self.pages:
            words = [word.rect for word in self.words.get(item.index, [])]
            lines = [(line["x0"], line["x1"], line["y"])
                     for line in self.detected_lines.get(item.index, [])]
            item.set_debug(words, lines, self.debug_overlay)

    def link_at(self, page: int, x: float, y: float) -> dict[str, Any] | None:
        for link in self.links.get(page, []):
            rect = link.get("rect")
            if not rect:
                continue
            if rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
                return link
        return None

    def activate_link(self, link: dict[str, Any]) -> None:
        if link.get("uri"):
            self.link_clicked.emit(str(link["uri"]))
        elif link.get("file"):
            self.link_clicked.emit(str(link["file"]))
        elif link.get("page") is not None:
            target_page = int(link["page"])
            to_pt = link.get("to")
            if to_pt and len(to_pt) >= 2 and 0 <= target_page < len(self.pages):
                self.scroll_to_rect(target_page, QRectF(float(to_pt[0]), float(to_pt[1]), 1.0, 1.0))
            else:
                self.go_to_page(target_page)
        elif link.get("name"):
            self.link_clicked.emit(f"named:{link['name']}")

    # -- selection -------------------------------------------------------
    def clear_selection(self) -> None:
        self.selection = None
        for item in self.pages:
            item.set_selection([])
        self.selection_changed.emit()

    def apply_selection(self, page: int, indices: list[int]) -> None:
        words = self.words.get(page, [])
        indices = [i for i in indices if 0 <= i < len(words)]
        if not indices:
            self.clear_selection()
            return
        selection = Selection(page, words, sorted(indices))
        self.selection = selection
        for item in self.pages:
            item.set_selection(selection.rects() if item.index == page else [])
        self.selection_changed.emit()

    def select_words_in_rect(self, page: int, rect: QRectF) -> None:
        indices = words_in_rect(self.words.get(page, []), rect)
        self.apply_selection(page, indices)

    def selected_text(self) -> str:
        if self.selection is None:
            return ""
        return self.selection.text(self.settings.dehyphenate_copy)

    # -- search ----------------------------------------------------------
    def set_search_state(self, state: SearchState) -> None:
        self.search = state
        pages = state.by_page()
        active = state.active_hit()
        for item in self.pages:
            rects = pages.get(item.index, [])
            active_rect = active.rect if (active is not None and active.page == item.index) else None
            if rects or item.search_rects or active_rect is not None or item.active_search_rect is not None:
                item.set_search(rects, active_rect)

    def refresh_search_overlays(self) -> None:
        self.set_search_state(self.search)

    # -- events ----------------------------------------------------------
    def set_tool(self, tool: Any) -> None:
        if self.tool is not None and hasattr(self.tool, "deactivate"):
            self.tool.deactivate()
        self.tool = tool
        if tool is not None and hasattr(tool, "activate"):
            tool.activate()
        self.setCursor(tool.cursor if tool is not None else Qt.CursorShape.ArrowCursor)

    def _restore_tool_cursor(self) -> None:
        if self._space_down:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif self.tool is not None:
            self.setCursor(self.tool.cursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def _dispatch_page(self, pos: QPoint) -> tuple[int | None, QPointF | None]:
        item, point = self.item_at_view(pos)
        return (item.index if item else None, point)

    @_guarded
    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._press_screen = event.position().toPoint()
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_down
        ):
            self._panning = True
            if self._space_down:
                self._space_panned = True
            self._pan_origin = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self.tool is not None:
            page, point = self._dispatch_page(event.position().toPoint())
            self.tool.mouse_press(page, point, event)
        super().mousePressEvent(event)

    @_guarded
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._cursor_pos = event.position().toPoint()
        if getattr(self.settings, "reading_ruler", False):
            self.viewport().update()
        if self._panning and self._pan_origin is not None:
            delta = event.position().toPoint() - self._pan_origin
            self._pan_origin = event.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        if self.tool is not None:
            page, point = self._dispatch_page(event.position().toPoint())
            self.tool.mouse_move(page, point, event)
        super().mouseMoveEvent(event)

    @_guarded
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self._restore_tool_cursor()
            event.accept()
            return
        page, point = self._dispatch_page(event.position().toPoint())
        if self.tool is not None:
            self.tool.mouse_release(page, point, event)
        tool_name = getattr(self.tool, "name", "select")
        if (
            tool_name in {"select", "scroll"}
            and event.button() == Qt.MouseButton.LeftButton
            and page is not None
            and point is not None
        ):
            moved = self._press_screen is not None and (
                event.position().toPoint() - self._press_screen
            ).manhattanLength() < 4
            link = self.link_at(page, point.x(), point.y())
            if moved and link is not None:
                self.activate_link(link)
        super().mouseReleaseEvent(event)

    @_guarded
    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        page, point = self._dispatch_page(event.position().toPoint())
        if self.tool is not None and event.button() == Qt.MouseButton.LeftButton:
            if hasattr(self.tool, "mouse_double_click") and self.tool.mouse_double_click(page, point, event):
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    @_guarded
    def contextMenuEvent(self, event: Any) -> None:
        page, point = self._dispatch_page(event.pos())
        if self.tool is not None:
            if self.tool.context_menu(page, point, event.globalPos()):
                event.accept()
                return
        super().contextMenuEvent(event)

    @_guarded
    def wheelEvent(self, event: QWheelEvent) -> None:
        # Touchpad pinch gestures are followed by synthesised wheel events on
        # some platforms; without this guard zooming also scrolled the page.
        now = time.monotonic()
        if self._pinch_active or now < self._pinch_until:
            event.accept()
            return
        mods = event.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                factor = 1.0018 ** delta
                self.set_zoom(self.zoom * factor, event.position().toPoint())
            event.accept()
            return
        if mods & Qt.KeyboardModifier.ShiftModifier:
            delta = event.angleDelta().y() or event.angleDelta().x()
            if delta:
                hbar = self.horizontalScrollBar()
                hbar.setValue(hbar.value() - int(round(delta * 0.6)))
            event.accept()
            return
        if self.mode == "single" and self.pages:
            dy = event.angleDelta().y()
            vbar = self.verticalScrollBar()
            if dy < 0 and vbar.value() >= vbar.maximum():
                if now >= self._single_wheel_until and self.current_page < len(self.pages) - 1:
                    self._single_wheel_until = now + 0.18
                    self.next_page()
                event.accept()
                return
            if dy > 0 and vbar.value() <= vbar.minimum():
                if now >= self._single_wheel_until and self.current_page > 0:
                    self._single_wheel_until = now + 0.18
                    self.previous_page()
                event.accept()
                return
        super().wheelEvent(event)

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.NativeGesture and isinstance(event, QNativeGestureEvent):
            try:
                gesture = event.gestureType()
                if gesture == Qt.NativeGestureType.BeginNativeGesture:
                    self._pinch_active = True
                    return True
                if gesture == Qt.NativeGestureType.EndNativeGesture:
                    self._pinch_active = False
                    self._pinch_until = time.monotonic() + 0.25
                    return True
                if gesture == Qt.NativeGestureType.ZoomNativeGesture:
                    self._pinch_active = True
                    factor = 1.0 + float(event.value())
                    if math.isfinite(factor) and 0.1 <= factor <= 10.0:
                        self.set_zoom(self.zoom * factor, event.position().toPoint())
                    return True
            except Exception:
                self._log_input_error("gesture")
                return True
        return super().viewportEvent(event)

    # -- touch input -----------------------------------------------------
    def _log_input_error(self, source: str) -> None:
        """Log instead of dying.

        PyQt6 aborts the whole application when a Python exception escapes an
        event handler.  An input glitch must cost a gesture, never the app.
        """
        import sys
        import traceback

        from ..settings import cache_dir

        text = traceback.format_exc()
        print(f"[inkpdf] {source} input error:\n{text}", file=sys.stderr, flush=True)
        try:
            log = cache_dir() / "input-error.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(text, encoding="utf-8")
        except OSError:
            pass

    def eventFilter(self, obj: Any, event: QEvent) -> bool:
        if obj is self.viewport() and isinstance(event, QTouchEvent):
            try:
                return self._touch_event(event)
            except Exception:
                self._log_input_error("touch")
                return True
        return super().eventFilter(obj, event)

    def _synthetic_mouse(self, ev_type: QEvent.Type, pos: QPointF,
                         button: Qt.MouseButton, buttons: Qt.MouseButton) -> QMouseEvent:
        return QMouseEvent(ev_type, pos, button, buttons, Qt.KeyboardModifier.NoModifier)

    def _forward_touch_to_tool(self, phase: str, pos: QPointF) -> None:
        """Replay a finger as the mouse press/move/release the tools expect."""
        page, point = self._dispatch_page(pos.toPoint())
        tool = self.tool
        if tool is None:
            return
        if phase == "press":
            event = self._synthetic_mouse(QEvent.Type.MouseButtonPress, pos,
                                          Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
            self._press_screen = pos.toPoint()
            tool.mouse_press(page, point, event)
        elif phase == "move":
            self._cursor_pos = pos.toPoint()
            event = self._synthetic_mouse(QEvent.Type.MouseMove, pos,
                                          Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
            tool.mouse_move(page, point, event)
        else:
            event = self._synthetic_mouse(QEvent.Type.MouseButtonRelease, pos,
                                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
            tool.mouse_release(page, point, event)

    @staticmethod
    def _touch_pos(point: Any) -> QPointF:
        """Local position of a touch point, tolerating undelivered events."""
        pos = point.position()
        if pos.isNull():
            try:
                scene = point.scenePosition()
            except (AttributeError, TypeError):
                return pos
            if not scene.isNull():
                return scene
        return pos

    def _touch_centroid(self, points: list[Any]) -> QPointF:
        x = sum(self._touch_pos(p).x() for p in points) / len(points)
        y = sum(self._touch_pos(p).y() for p in points) / len(points)
        return QPointF(x, y)

    @staticmethod
    def _touch_finger_distance(p1: Any, p2: Any) -> float | None:
        """Finger separation, or None when a touch frame reports junk data."""
        try:
            a = PdfView._touch_pos(p1)
            b = PdfView._touch_pos(p2)
            dx = float(b.x()) - float(a.x())
            dy = float(b.y()) - float(a.y())
        except (TypeError, AttributeError, ValueError):
            return None
        if not (math.isfinite(dx) and math.isfinite(dy)):
            return None
        return max(1.0, (dx * dx + dy * dy) ** 0.5)

    def _touch_event(self, event: QTouchEvent) -> bool:
        event.accept()
        # PyQt6 >= 6.7 exposes QTouchEvent.points(); older Qt5-style bindings
        # used touchPoints().  Missing either is what crashed the app before.
        getter = getattr(event, "points", None) or getattr(event, "touchPoints", None)
        points = list(getter()) if getter is not None else []
        active = [p for p in points if p.state() != QEventPoint.State.Released]

        if len(active) >= 2:
            # Two fingers: scroll with the centroid, pinch to zoom.  Any tool
            # drag in progress is finished off so a finger never draws halfway.
            p1, p2 = active[0], active[1]
            if not self._touch_two:
                self._touch_two = True
                if self._touch_tool_pressed:
                    self._forward_touch_to_tool("release", self._touch_pos(p1))
                    self._touch_tool_pressed = False
                self._touch_zoom_base = self.zoom
                self._touch_dist0 = self._touch_finger_distance(p1, p2)
                self._touch_last_centroid = self._touch_centroid(active)
                return True
            centroid = self._touch_centroid(active)
            last = self._touch_last_centroid
            if last is not None:
                delta = centroid - last
                if math.isfinite(delta.x()) and math.isfinite(delta.y()):
                    self._touch_last_centroid = centroid
                    self.horizontalScrollBar().setValue(
                        self.horizontalScrollBar().value() - int(round(delta.x()))
                    )
                    self.verticalScrollBar().setValue(
                        self.verticalScrollBar().value() - int(round(delta.y()))
                    )
            dist = self._touch_finger_distance(p1, p2)
            if dist is not None and self._touch_dist0:
                factor = dist / self._touch_dist0
                if abs(factor - 1.0) > 0.02:
                    # One glitchy touch frame must not fling the zoom away.
                    factor = max(0.2, min(5.0, factor))
                    self.set_zoom(self._touch_zoom_base * factor, centroid.toPoint())
            elif dist is not None and not self._touch_dist0:
                self._touch_dist0 = dist
            return True

        if self._touch_two:
            # Pinch still has a finger on screen: keep it inert until lifted.
            if not active:
                self._touch_two = False
                self._touch_last_centroid = None
            return True

        released = [p for p in points if p.state() == QEventPoint.State.Released]
        if not active:
            if self._touch_tool_pressed:
                pos = self._touch_pos(released[0]) if released else QPointF(self._cursor_pos)
                self._forward_touch_to_tool("release", pos)
                self._touch_tool_pressed = False
            self._touch_finger_scroll = False
            self._touch_scroll_last = None
            return True

        single = active[0]
        if single.state() == QEventPoint.State.Pressed:
            # A bare finger must not poke the page while browsing: in Select
            # and Scroll modes one finger scrolls (like every PDF reader),
            # which also keeps a resting palm from selecting text or popping
            # up boxes.  Inking/writing tools get the finger as input.
            tool_name = getattr(self.tool, "name", "select")
            self._touch_finger_scroll = tool_name in {"select", "scroll"}
            if self._touch_finger_scroll:
                self._touch_scroll_last = self._touch_pos(single)
                return True
            self._forward_touch_to_tool("press", self._touch_pos(single))
            self._touch_tool_pressed = True
        elif self._touch_tool_pressed:
            self._forward_touch_to_tool("move", self._touch_pos(single))
        elif getattr(self, "_touch_finger_scroll", False):
            pos = self._touch_pos(single)
            last = getattr(self, "_touch_scroll_last", None)
            if last is not None:
                delta = pos - last
                self._touch_scroll_last = pos
                self.horizontalScrollBar().setValue(
                    self.horizontalScrollBar().value() - int(round(delta.x()))
                )
                self.verticalScrollBar().setValue(
                    self.verticalScrollBar().value() - int(round(delta.y()))
                )
        return True

    @_guarded
    def event(self, event: QEvent) -> bool:
        # While text is being typed onto the page, plain keys and editing
        # chords belong to the text - never to a window shortcut (W, H, 1-4,
        # Ctrl+Z...), even if an action's enabled state is momentarily stale.
        if event.type() == QEvent.Type.ShortcutOverride and self.tool is not None:
            tab = getattr(self.tool, "tab", None)
            typing = bool(tab is not None and hasattr(tab, "is_typing") and tab.is_typing())
            if typing or getattr(self.tool, "_pending", None) is not None and \
                    getattr(self.tool, "name", "") == "write":
                mods = event.modifiers()
                ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
                alt = bool(mods & Qt.KeyboardModifier.AltModifier)
                editing = {Qt.Key.Key_Z, Qt.Key.Key_Y, Qt.Key.Key_A, Qt.Key.Key_C,
                           Qt.Key.Key_X, Qt.Key.Key_V, Qt.Key.Key_B, Qt.Key.Key_I,
                           Qt.Key.Key_U, Qt.Key.Key_Backspace, Qt.Key.Key_Delete,
                           Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight,
                           Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Insert,
                           Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home,
                           Qt.Key.Key_End}
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    editing.add(Qt.Key.Key_L)        # bulleted list
                    editing.discard(Qt.Key.Key_I)    # invert page colours
                function_key = Qt.Key.Key_F1 <= event.key() <= Qt.Key.Key_F35
                if not function_key and ((not ctrl and not alt) or (ctrl and event.key() in editing)):
                    event.accept()
                    return True
        # Qt turns Tab into "focus the next widget" before keyPressEvent, which
        # silently moved the keyboard away from the answer being typed.
        if (event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
                and not event.modifiers() & Qt.KeyboardModifier.ControlModifier
                and getattr(self.tool, "active", False)
                and hasattr(self.tool, "buffer")):
            self.keyPressEvent(event)
            return True
        return super().event(event)

    @_guarded
    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.tool is not None and self.tool.key_press(event):
            event.accept()
            return
        key = event.key()
        mods = event.modifiers()
        vim = bool(getattr(self.settings, "vim_keys", False))
        if key == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self._space_down = True
                self._space_panned = False
                self._space_shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        elif key == Qt.Key.Key_Down or (vim and key == Qt.Key.Key_J):
            self.scroll_pages(120)
        elif key == Qt.Key.Key_Up or (vim and key == Qt.Key.Key_K):
            self.scroll_pages(-120)
        elif key == Qt.Key.Key_Right and self.horizontalScrollBar().maximum() == 0:
            self.next_page()
        elif key == Qt.Key.Key_Left and self.horizontalScrollBar().maximum() == 0:
            self.previous_page()
        elif key == Qt.Key.Key_PageDown:
            if self.mode == "single":
                self.next_page()
            else:
                self.scroll_pages(int(self.viewport().height() * 0.9))
        elif key == Qt.Key.Key_PageUp:
            if self.mode == "single":
                self.previous_page()
            else:
                self.scroll_pages(-int(self.viewport().height() * 0.9))
        elif key == Qt.Key.Key_Home or (vim and key == Qt.Key.Key_G and mods & Qt.KeyboardModifier.ShiftModifier):
            self.go_to_page(len(self.pages) - 1 if vim and key == Qt.Key.Key_G else 0)
        elif key == Qt.Key.Key_End:
            self.go_to_page(len(self.pages) - 1)
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) and mods & Qt.KeyboardModifier.ControlModifier:
            self.zoom_in()
        elif key == Qt.Key.Key_Minus and mods & Qt.KeyboardModifier.ControlModifier:
            self.zoom_out()
        elif key == Qt.Key.Key_Escape:
            if self.tool is not None and getattr(self.tool, "name", "select") not in {
                "select", "edit", "write"
            }:
                self.tool.tab.set_tool_name("select")
            else:
                self.clear_selection()
        elif vim and key == Qt.Key.Key_G:
            if self._g_pending:
                self._g_pending = False
                self.go_to_page(0)
            else:
                self._g_pending = True
                QTimer.singleShot(500, self._clear_g)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _clear_g(self) -> None:
        self._g_pending = False

    @_guarded
    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat() and self._space_down:
            was_panned = self._space_panned
            shift = self._space_shift
            self._space_down = False
            self._space_panned = False
            self._space_shift = False
            if not self._panning:
                self._restore_tool_cursor()
            if not was_panned:
                step = int(self.viewport().height() * 0.88)
                self.scroll_pages(-step if shift else step)
            event.accept()
            return
        super().keyReleaseEvent(event)

    @_guarded
    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self.fit_mode == "width":
            self.fit_width()
        elif self.fit_mode == "page":
            self.fit_page()
        else:
            self._update_scrollbars(self._scene.sceneRect().width(), self._scene.sceneRect().height())
            self._update_visible(force=True)
        self.view_changed.emit()

    @_guarded
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(rect, parse_color_rgba(active_theme().canvas))
        # Soft layered shadow lifts each page off the translucent canvas.
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        for item in self.pages:
            if not item.isVisible():
                continue
            box = item.sceneBoundingRect()
            if not box.adjusted(-14, -14, 14, 18).intersects(rect):
                continue
            for spread, alpha in ((10, 9), (6, 16), (3, 26), (1, 40)):
                painter.setBrush(QColor(0, 0, 0, alpha))
                painter.drawRoundedRect(box.adjusted(-spread, -spread + 2, spread, spread + 3),
                                        spread + 1, spread + 1)
        painter.restore()

    @_guarded
    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        if not getattr(self.settings, "reading_ruler", False):
            return
        scene_pos = self.mapToScene(self._cursor_pos)
        band = 34.0
        painter.fillRect(
            QRectF(rect.x(), rect.y(), rect.width(), max(0.0, scene_pos.y() - rect.y() - band)),
            QColor(0, 0, 0, 120),
        )
        top = scene_pos.y() + band
        painter.fillRect(
            QRectF(rect.x(), top, rect.width(), max(0.0, rect.bottom() - top)),
            QColor(0, 0, 0, 120),
        )
