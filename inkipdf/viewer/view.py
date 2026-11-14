"""The QGraphicsView based PDF page viewer."""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import (QEasingCurve, QEvent, QPoint, QPointF, QRectF, Qt,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import (QColor, QGuiApplication, QImage, QKeyEvent, QMouseEvent,
                         QNativeGestureEvent, QPainter, QTransform, QWheelEvent)
from PyQt6.QtWidgets import QFrame, QGraphicsScene, QGraphicsView

from ..settings import Settings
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
    link_clicked = pyqtSignal(str)
    selection_changed = pyqtSignal()
    cursor_page_changed = pyqtSignal(int)

    GAP = 18.0
    MARGIN = 24.0

    def __init__(self, settings: Settings, cache: TileCache, parent: Any = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.cache = cache
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setBackgroundBrush(QColor("#17171b"))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate)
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
        self._token_seq = 0
        self._pending: dict[tuple[int, str, float], int] = {}
        self._visible: set[int] = set()
        self._sharp_timer = QTimer(self)
        self._sharp_timer.setSingleShot(True)
        self._sharp_timer.setInterval(110)
        self._sharp_timer.timeout.connect(self._request_sharp)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(20)
        self._scroll_timer.timeout.connect(self._update_visible)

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
        self._g_pending = False

        scroll = self.verticalScrollBar()
        scroll.valueChanged.connect(self._on_scrolled)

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

    def set_color_mode(self, mode: str) -> None:
        if mode == self.color_mode:
            return
        self.color_mode = mode
        for item in self.pages:
            item.clear_image()
        self._gen += 1
        self._update_visible(force=True)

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
            item.setPos(0, 0)
            width, height = item.page_width * self.zoom, item.page_height * self.zoom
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
        y = self.MARGIN
        for row, row_width, row_height in measured:
            row_x = self.MARGIN + (scene_width - row_width) / 2
            x = row_x
            for item_index in row:
                item = self.pages[item_index]
                item.setPos(x, y)
                x += item.page_width * self.zoom + self.GAP
            y += row_height + self.GAP
        width = scene_width + self.MARGIN * 2
        height = max(100.0, y - self.GAP + self.MARGIN)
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
        self._gen += 1
        self._update_visible(force=True)

    # -- zoom ------------------------------------------------------------
    def set_zoom(self, zoom: float, anchor_pos: QPoint | None = None, fit: bool = False) -> None:
        zoom = max(0.25, min(8.0, float(zoom)))
        anchor = self._anchor(anchor_pos)
        self.zoom = zoom
        if not fit:
            self.fit_mode = None
        self._relayout()
        self._restore_anchor(anchor)
        self.zoom_changed.emit(self.zoom)
        self._gen += 1
        self._update_visible(force=True)

    def fit_width(self) -> None:
        if not self.pages:
            return
        if self.viewport().width() < 240:
            QTimer.singleShot(120, self.fit_width)
            return
        page = self.pages[max(0, min(self.current_page, len(self.pages) - 1))]
        width = self.viewport().height() if self.view_rotation % 180 else self.viewport().width()
        available = max(120, width - 2 * self.MARGIN)
        target_width = page.page_width
        if self.mode in {"two", "book"}:
            target_width = page.page_width * 2 + self.GAP
        self.fit_mode = "width"
        self.set_zoom(available / max(1.0, target_width), fit=True)

    def fit_page(self) -> None:
        if not self.pages:
            return
        page = self.pages[max(0, min(self.current_page, len(self.pages) - 1))]
        width = self.viewport().height() if self.view_rotation % 180 else self.viewport().width()
        height = self.viewport().width() if self.view_rotation % 180 else self.viewport().height()
        available_w = max(120, width - 2 * self.MARGIN)
        available_h = max(120, height - 2 * self.MARGIN)
        target_width = page.page_width
        if self.mode in {"two", "book"}:
            target_width = page.page_width * 2 + self.GAP
        self.fit_mode = "page"
        self.set_zoom(min(available_w / target_width, available_h / page.page_height), fit=True)

    def rotate_view(self, delta: int = 90) -> None:
        self.view_rotation = (self.view_rotation + delta) % 360
        self.setTransform(QTransform().rotate(self.view_rotation))
        self.fit_mode = None
        self._update_visible(force=True)

    def reset_view_rotation(self) -> None:
        self.view_rotation = 0
        self.setTransform(QTransform())
        self.fit_mode = None
        self._update_visible(force=True)

    def zoom_in(self) -> None:
        self.set_zoom(self.zoom * 1.2)

    def zoom_out(self) -> None:
        self.set_zoom(self.zoom / 1.2)

    def _anchor(self, screen_pos: QPoint | None = None) -> tuple[int, float, float]:
        pos = screen_pos or self.viewport().rect().center()
        scene_pos = self.mapToScene(pos)
        item = self._item_at_scene(scene_pos)
        if item is None:
            return (self.current_page, 0.5, 0.0)
        local = item.to_page(item.mapFromScene(scene_pos))
        return (item.index, max(0.0, min(1.0, local.y() / max(1.0, item.page_height))),
                local.x() / max(1.0, item.page_width))

    def _restore_anchor(self, anchor: tuple[int, float, float]) -> None:
        index, fraction, x_fraction = anchor
        if not self.pages or index >= len(self.pages):
            return
        if self.mode == "single":
            self.current_page = index
            return
        item = self.pages[index]
        target_y = item.pos().y() + fraction * item.page_height * self.zoom
        target_x = item.pos().x() + x_fraction * item.page_width * self.zoom
        view_center = self.viewport().rect().center()
        scene_target = QPointF(target_x, target_y)
        current_center = self.mapToScene(view_center)
        self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() + scene_target.y() - current_center.y()))
        self.horizontalScrollBar().setValue(
            int(self.horizontalScrollBar().value() + scene_target.x() - current_center.x())
        )

    # -- navigation ------------------------------------------------------
    def go_to_page(self, index: int) -> None:
        if not self.pages:
            return
        index = max(0, min(index, len(self.pages) - 1))
        self.current_page = index
        if self.mode == "single":
            self._relayout()
        else:
            item = self.pages[index]
            self.verticalScrollBar().setValue(max(0, int(item.pos().y() - 8)))
        self.page_changed.emit(index)
        self._update_visible(force=True)

    def next_page(self) -> None:
        step = 2 if self.mode in {"two", "book"} else 1
        self.go_to_page(self.current_page + step)

    def previous_page(self) -> None:
        step = 2 if self.mode in {"two", "book"} else 1
        self.go_to_page(self.current_page - step)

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

    def _update_visible(self, force: bool = False) -> None:
        if not self.pages:
            return
        visible = self.visible_page_indices()
        center = self.mapToScene(self.viewport().rect().center())
        near = sorted(visible, key=lambda i: abs(self.pages[i].sceneBoundingRect().center().y() - center.y()))
        if near and near[0] != self.current_page:
            self.current_page = near[0]
            self.page_changed.emit(self.current_page)
        wanted = set()
        for index in visible:
            wanted.update(range(max(0, index - 2), min(len(self.pages), index + 3)))
        self._visible = wanted
        for index in sorted(wanted):
            item = self.pages[index]
            key = self._key(index, self.zoom, "sharp")
            cached = self.cache.get(key)
            if cached is not None and (item.image is None or abs(item.image_scale - self.zoom) > 0.01):
                item.set_image(cached, self.zoom, "sharp")
            if item.image is None or abs(item.image_scale - self.zoom) > 0.02:
                self._request_render(index, "low")
        self._sharp_timer.start()

    def _key(self, page: int, scale: float, quality: str) -> tuple:
        return (self.doc_id, page, round(scale, 3), self.color_mode, quality)

    def _request_render(self, page: int, quality: str) -> None:
        scale = self.zoom if quality == "sharp" else min(self.zoom, 1.0)
        key = self._key(page, scale, quality)
        cached = self.cache.get(key)
        if cached is not None:
            self.on_render(page, cached, scale, quality, 0)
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
        dpr = QGuiApplication.primaryScreen().devicePixelRatio() if quality == "sharp" else 1.0
        self.render_requested.emit(page, scale, dpr, quality, token)

    def _request_sharp(self) -> None:
        if not self.pages:
            return
        for index in sorted(self._visible):
            if 0 <= index < len(self.pages):
                self._request_render(index, "sharp")

    def on_render(self, page: int, image: QImage, scale: float, quality: str, token: int) -> None:
        if page < 0 or page >= len(self.pages):
            return
        self._pending.pop((page, quality, round(scale, 3)), None)
        if quality == "sharp" and token and token != self._page_tokens.get(page):
            return
        item = self.pages[page]
        key = self._key(page, scale, quality)
        self.cache.put(key, image)
        if quality == "low" and item.image is not None and item.quality == "sharp" \
                and abs(item.image_scale - self.zoom) < 0.01:
            return
        item.set_image(image, scale, quality)

    def invalidate_page(self, page: int) -> None:
        self._page_tokens.pop(page, None)
        self.cache.invalidate_page(self.doc_id, page)
        if 0 <= page < len(self.pages):
            self.pages[page].clear_image()
        self._gen += 1
        self._update_visible(force=True)

    def invalidate_all(self) -> None:
        self.cache.invalidate_doc(self.doc_id)
        for item in self.pages:
            item.clear_image()
        self._gen += 1
        self._update_visible(force=True)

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
        elif link.get("name"):
            self.link_clicked.emit(f"named:{link['name']}")
        elif link.get("page") is not None:
            self.go_to_page(int(link["page"]))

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
        for item in self.pages:
            item.set_search(pages.get(item.index, []))
        self._scene.update()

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

    def _dispatch_page(self, pos: QPoint) -> tuple[int | None, QPointF | None]:
        item, point = self.item_at_view(pos)
        return (item.index if item else None, point)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._press_screen = event.position().toPoint()
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_down
        ):
            self._panning = True
            self._pan_origin = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self.tool is not None:
            page, point = self._dispatch_page(event.position().toPoint())
            self.tool.mouse_press(page, point, event)
        super().mousePressEvent(event)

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

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._space_down else Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        page, point = self._dispatch_page(event.position().toPoint())
        if self.tool is not None:
            self.tool.mouse_release(page, point, event)
        if event.button() == Qt.MouseButton.LeftButton and page is not None and point is not None:
            moved = self._press_screen is not None and (
                event.position().toPoint() - self._press_screen
            ).manhattanLength() < 4
            link = self.link_at(page, point.x(), point.y())
            if moved and link is not None:
                self.activate_link(link)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        page, point = self._dispatch_page(event.position().toPoint())
        if self.tool is not None and event.button() == Qt.MouseButton.LeftButton:
            if self.tool.mouse_double_click(page, point, event):
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        page, point = self._dispatch_page(event.pos())
        if self.tool is not None:
            if self.tool.context_menu(page, point, event.globalPos()):
                event.accept()
                return
        super().contextMenuEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            factor = 1.0018 ** delta
            self.set_zoom(self.zoom * factor, event.position().toPoint())
            event.accept()
            return
        super().wheelEvent(event)

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.NativeGesture and isinstance(event, QNativeGestureEvent):
            if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                factor = 1.0 + float(event.value())
                self.set_zoom(self.zoom * factor, event.position().toPoint())
                return True
        return super().viewportEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.tool is not None and self.tool.key_press(event):
            event.accept()
            return
        key = event.key()
        mods = event.modifiers()
        vim = bool(getattr(self.settings, "vim_keys", False))
        if key == Qt.Key.Key_Space:
            self.scroll_pages(int(self.viewport().height() * 0.88))
        elif key == Qt.Key.Key_Down or (vim and key == Qt.Key.Key_J):
            self.scroll_pages(120)
        elif key == Qt.Key.Key_Up or (vim and key == Qt.Key.Key_K):
            self.scroll_pages(-120)
        elif key == Qt.Key.Key_PageDown:
            self.scroll_pages(int(self.viewport().height() * 0.9))
        elif key == Qt.Key.Key_PageUp:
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

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        super().keyReleaseEvent(event)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if self.fit_mode == "width":
            self.fit_width()
        elif self.fit_mode == "page":
            self.fit_page()
        else:
            self._update_scrollbars(self._scene.sceneRect().width(), self._scene.sceneRect().height())
            self._update_visible(force=True)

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
