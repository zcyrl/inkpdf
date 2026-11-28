"""One open PDF: viewer, sidebar, session, tools and editing actions."""

from __future__ import annotations

import copy
import mimetypes
from collections import deque
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QPoint, QRectF, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QImage, QPainter
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (QFileDialog, QInputDialog, QMenu, QMessageBox,
                             QSplitter, QVBoxLayout, QWidget)

from . import pdf_thread
from .find_bar import FindBar
from .session import store
from .session.ops import (Operation, annot_delete_op, annot_modify_op,
                          annot_op, current_page_map, edit_op, form_op,
                          page_delete_op, page_insert_op, rewrite_op, write_op)
from .session.store import SessionData
from .session.undo import UndoStack
from .settings import Settings
from .sidebar import Sidebar
from .tools.select import SelectTool
from .viewer.search import SearchHit, SearchState
from .viewer.tile_cache import TileCache
from .viewer.view import PdfView

HIGHLIGHT_COLORS = {
    "Yellow": (255, 224, 40),
    "Green": (120, 235, 120),
    "Pink": (255, 120, 190),
    "Blue": (90, 180, 255),
    "Orange": (255, 160, 60),
}


class DocumentTab(QWidget):
    title_changed = pyqtSignal()
    opened = pyqtSignal()
    password_required = pyqtSignal(object)
    status_changed = pyqtSignal()
    close_requested = pyqtSignal(object)
    saved = pyqtSignal(object)

    def __init__(
        self,
        main: Any,
        worker: pdf_thread.PdfWorker,
        settings: Settings,
        path: Path,
        doc_id: str,
        sha: str,
        base_path: Path,
        session: SessionData | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.main = main
        self.worker = worker
        self.settings = settings
        self.path = path
        self.doc_id = doc_id
        self.sha = sha
        self.base_path = base_path
        self.session = session or SessionData(source_sha256=sha)
        self.undo = UndoStack(self.session.ops)
        self.bookmarks = list(self.session.bookmarks)
        self.marks = dict(self.session.marks)
        self.opened_ok = False
        self.dirty = False
        self.meta: dict[str, Any] = {}
        self.page_count = 0
        self._password = ""
        self._next_token_value = 1000
        self._bg_callbacks: dict[int, Callable[[tuple[int, int, int]], None]] = {}
        self._style_callbacks: dict[int, Callable[[dict[str, Any]], None]] = {}
        self._pixel_callbacks: dict[int, Callable[[tuple[int, int, int]], None]] = {}
        self._form_callbacks: dict[int, Callable[[list[dict[str, Any]]], None]] = {}
        self._snapshot_callbacks: dict[int, Callable[[QImage], None]] = {}
        self._line_callbacks: dict[int, list[Callable[[list[dict]], None]]] = {}
        self._text_callbacks: dict[int, list[Callable[[list[dict]], None]]] = {}
        self._thumb_queue: deque[int] = deque()
        self._thumb_requested: set[int] = set()
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(40)
        self._thumb_timer.timeout.connect(self._process_thumb_queue)
        self._words_requested: set[int] = set()
        self._links_requested: set[int] = set()
        self._annots_requested: set[int] = set()
        self.native_annots: dict[int, list[dict[str, Any]]] = {}
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(30_000)
        self._autosave_timer.timeout.connect(self._autosave)
        self._search_token = 0
        self.lines_cache: dict[int, list[dict[str, Any]]] = {}
        self.text_lines_cache: dict[int, list[dict[str, Any]]] = {}
        self.history: list[int] = []
        self.history_pos = -1
        self.timer_overlay = None
        self.questions_loaded = False
        self._question_token = 0
        self._print_painter: QPainter | None = None
        self._print_printer: QPrinter | None = None
        self._print_started = False
        self.answers_visible = bool(settings.show_answers)
        self.selected_write_id: str | None = None
        self._editing_write_id: str | None = None
        self._op_pages: dict[str, int | None] = {}
        self._write_bbox_cache: dict[str, tuple[float, float, float, float] | None] = {}
        self._structure_pending = False
        self._pending_focus_page: int | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._chrome_top = 0
        self._chrome_bottom = 0
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.sidebar = Sidebar(self.splitter)
        self.sidebar.setMinimumWidth(220)
        self.sidebar.setMaximumWidth(560)
        self.view = PdfView(settings, TileCache(settings.cache_mb * 1024 * 1024), self.splitter)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.view)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([280, 1060])
        layout.addWidget(self.splitter, 1)
        self.sidebar.setVisible(settings.sidebar_visible)
        self.find_bar = FindBar(self)

        self.tool = SelectTool(self.view, self)
        self.view.set_tool(self.tool)
        self.tool_name = "select"
        self._connect()

    # -- wiring ----------------------------------------------------------
    def _connect(self) -> None:
        self.view.render_requested.connect(self._request_render)
        self.view.wanted_changed.connect(lambda pages: self.worker.set_wanted(self.doc_id, pages))
        self.view.tile_render_requested.connect(self._request_tile_render)
        self.view.page_changed.connect(self._page_changed)
        self.view.zoom_changed.connect(self._zoom_changed)
        self.view.link_clicked.connect(self._link_clicked)
        self.view.selection_changed.connect(self.status_changed)
        self.sidebar.page_requested.connect(self.jump_to_page)
        self.sidebar.page_insert_requested.connect(self.open_insert_page_dialog)
        self.sidebar.pages_delete_requested.connect(self.delete_pages)
        self.sidebar.thumbnail_needed.connect(self._queue_thumbnail)
        self.sidebar.bookmark_add_requested.connect(self.add_bookmark)
        self.sidebar.bookmark_remove_requested.connect(self.remove_bookmark)
        self.sidebar.search_hit_activated.connect(self.goto_search_index)
        self.sidebar.annotation_activated.connect(self._on_annotation_activated)
        self.sidebar.annotation_delete_requested.connect(self.delete_annotation)
        self.sidebar.annotation_recolor_requested.connect(self.recolor_annotation)
        self.sidebar.question_activated.connect(self.jump_to_page)
        self.sidebar.currentChanged.connect(self._sidebar_tab_changed)
        self.find_bar.search_requested.connect(self.start_search)
        self.find_bar.next_requested.connect(self.next_search_hit)
        self.find_bar.previous_requested.connect(self.previous_search_hit)
        self.find_bar.opened.connect(self._place_find_bar)
        self.find_bar.closed.connect(self._search_closed)
        self.splitter.splitterMoved.connect(lambda _p, _i: self._on_splitter_moved())

    def begin_open(self, password: str = "") -> None:
        self._password = password
        self.worker.submit(
            "open_document",
            doc_id=self.doc_id,
            base_path=str(self.base_path),
            path=str(self.path),
            password=password,
            ops=[op.to_dict() for op in self._visible_ops()],
        )

    def _request_render(self, page: int, scale: float, dpr: float, quality: str,
                        token: int) -> None:
        visible = set(self.view.visible_page_indices())
        self.worker.submit(
            "render",
            doc_id=self.doc_id,
            page=page,
            scale=scale,
            dpr=dpr,
            quality=quality,
            color_mode=self.view.color_mode,
            gen=self.view.generation,
            token=token,
            priority_hint=1 if page in visible else 2,
        )

    def _request_tile_render(
        self,
        page: int,
        scale: float,
        dpr: float,
        clip: tuple[float, float, float, float],
        token: int,
    ) -> None:
        self.worker.submit(
            "render",
            doc_id=self.doc_id,
            page=page,
            scale=scale,
            dpr=dpr,
            quality="tile",
            clip=list(clip),
            color_mode=self.view.color_mode,
            gen=self.view.generation,
            token=token,
            priority_hint=1,
        )

    # -- worker events ---------------------------------------------------
    def handle_result(self, kind: str, payload: dict[str, Any]) -> None:
        if payload.get("doc_id") not in (None, self.doc_id):
            return
        handler = getattr(self, f"_on_{kind}", None)
        if handler is not None:
            handler(payload)

    def _on_open_done(self, payload: dict[str, Any]) -> None:
        self.opened_ok = True
        self.page_count = int(payload["page_count"])
        self._recompute_op_pages()
        self.meta = dict(payload.get("meta") or {})
        self.encrypted = bool(payload.get("encrypted"))
        saved = self.settings.positions.get(str(self.path))
        self.view.set_document(self.doc_id, payload["pages"])
        self.view.set_color_mode(self.view.color_mode)
        self.sidebar.populate_thumbnails(self.page_count)
        self.sidebar.set_outline(list(payload.get("toc") or []))
        self.sidebar.set_bookmarks(self.bookmarks)
        self._refresh_annotations()
        self._thumb_timer.start()
        self._autosave_timer.start()
        if saved:
            mode = str(saved.get("mode", self.settings.page_mode))
            self.view.set_mode(mode)
            self.view.set_zoom(float(saved.get("zoom", 1.0)))
            self.view.go_to_page(int(saved.get("page", 0)))
        else:
            self.view.set_mode(self.settings.page_mode)
            if self.settings.default_zoom == "fit-page":
                self.view.fit_page()
            elif self.settings.default_zoom == "actual":
                self.view.set_zoom(1.0)
            else:
                self.view.fit_width()
            self.view.go_to_page(0)
        self.history = [self.view.current_page]
        self.history_pos = 0
        self.title_changed.emit()
        warnings = payload.get("warnings") or []
        if warnings:
            self.message(f"Restored with warnings: {warnings[0]}")
        self.opened.emit()
        self.status_changed.emit()

    def _on_open_error(self, payload: dict[str, Any]) -> None:
        if payload.get("needs_password"):
            self.password_required.emit(self)
            return
        QMessageBox.critical(self, "Could not open PDF", str(payload.get("message", "Unknown error")))
        self.close_requested.emit(self)

    def _on_render_dropped(self, payload: dict[str, Any]) -> None:
        self.view.on_render_dropped(int(payload["page"]), str(payload.get("quality", "sharp")),
                                    float(payload.get("scale", 1.0)))

    def _on_rendered(self, payload: dict[str, Any]) -> None:
        if int(payload.get("gen", 0)) < self.view.generation:
            return
        clip = payload.get("clip")
        self.view.on_render(
            int(payload["page"]),
            payload["image"],
            float(payload["scale"]),
            str(payload.get("quality", "sharp")),
            int(payload.get("token", 0)),
            dpr=float(payload["dpr"]) if "dpr" in payload else None,
            clip=tuple(clip) if clip else None,
        )

    def _on_thumbnail(self, payload: dict[str, Any]) -> None:
        self.sidebar.set_thumbnail(int(payload["page"]), payload["image"])

    def _on_words(self, payload: dict[str, Any]) -> None:
        page = int(payload["page"])
        self.view.set_words(page, payload.get("words") or [])
        self._words_requested.discard(page)

    def _on_links(self, payload: dict[str, Any]) -> None:
        page = int(payload["page"])
        self.view.set_links(page, payload.get("links") or [])
        self._links_requested.discard(page)

    def _on_annots(self, payload: dict[str, Any]) -> None:
        page = int(payload["page"])
        self._annots_requested.discard(page)
        annots = list(payload.get("annots") or [])
        had_any = bool(self.native_annots.get(page))
        self.native_annots[page] = annots
        if annots or had_any:
            self._refresh_annotations()

    def _on_lines(self, payload: dict[str, Any]) -> None:
        page = int(payload["page"])
        lines = list(payload.get("lines") or [])
        self.lines_cache[page] = lines
        self.view.set_detected_lines(page, lines)
        for callback in self._line_callbacks.pop(page, []):
            callback(lines)

    def _on_text_lines(self, payload: dict[str, Any]) -> None:
        page = int(payload["page"])
        lines = list(payload.get("lines") or [])
        self.text_lines_cache[page] = lines
        self.view.set_text_lines(page, lines)
        for callback in self._text_callbacks.pop(page, []):
            callback(lines)

    def _on_questions(self, payload: dict[str, Any]) -> None:
        if int(payload.get("token", 0)) != self._question_token:
            return
        entries = list(payload.get("entries") or [])
        self.questions_loaded = True
        self.sidebar.set_questions(entries)
        self.message(f"Found {len(entries)} answer blocks")

    def scan_questions(self) -> None:
        if not self.opened_ok or self.questions_loaded:
            return
        self._question_token += 1
        self.message("Scanning answer blocks…")
        self.worker.submit(
            "detect_questions", doc_id=self.doc_id, token=self._question_token
        )

    def _sidebar_tab_changed(self, index: int) -> None:
        if index == self.sidebar.indexOf(self.sidebar.question_list):
            self.scan_questions()

    def _on_background(self, payload: dict[str, Any]) -> None:
        callback = self._bg_callbacks.pop(int(payload.get("token", 0)), None)
        if callback is not None:
            callback(tuple(payload.get("color", (255, 255, 255))))

    def _on_picked_style(self, payload: dict[str, Any]) -> None:
        callback = self._style_callbacks.pop(int(payload.get("token", 0)), None)
        if callback is not None:
            callback(payload)

    def _on_sampled_pixel(self, payload: dict[str, Any]) -> None:
        callback = self._pixel_callbacks.pop(int(payload.get("token", 0)), None)
        if callback is not None:
            callback(tuple(payload.get("color", (0, 0, 0))))

    def _on_snapshot_ready(self, payload: dict[str, Any]) -> None:
        callback = self._snapshot_callbacks.pop(int(payload.get("token", 0)), None)
        image = payload.get("image")
        if callback is not None and image is not None:
            callback(image)

    def _on_op_applied(self, payload: dict[str, Any]) -> None:
        page = int(payload["page"])
        self._words_requested.discard(page)
        self._links_requested.discard(page)
        self.view.invalidate_page(page)
        self.ensure_page_data(page, force=True)
        self.status_changed.emit()

    def _on_rebuilt(self, payload: dict[str, Any]) -> None:
        if payload.get("structural") and "pages" in payload:
            pages = list(payload.get("pages") or [])
            self.page_count = int(payload.get("page_count", len(pages)))
            self._words_requested.clear()
            self._links_requested.clear()
            self._annots_requested.clear()
            self.native_annots.clear()
            self._thumb_requested.clear()
            self._thumb_queue.clear()
            self.lines_cache.clear()
            self.text_lines_cache.clear()
            self._line_callbacks.clear()
            self._text_callbacks.clear()
            self._search_token += 1
            self._search_closed()
            self.questions_loaded = False
            self._question_token += 1
            self.sidebar.question_list.clear()
            self.view.cache.invalidate_doc(self.doc_id)
            self.sidebar.populate_thumbnails(self.page_count)
            self.sidebar.set_outline(list(payload.get("toc") or []))
            self.sidebar.set_bookmarks(self.bookmarks)
            focus = self._pending_focus_page
            if focus is None:
                focus = self.view.current_page
            focus_page = max(0, min(int(focus), max(0, len(pages) - 1)))
            self.view.replace_pages(pages, keep_page=focus_page)
            if self.view.fit_mode == "width":
                self.view.fit_width()
            elif self.view.fit_mode == "page":
                self.view.fit_page()
            self.view.go_to_page(focus_page)
            self._thumb_timer.start()
            self.history = [self.view.current_page]
            self.history_pos = 0
            self._pending_focus_page = None
            self._structure_pending = False
            self.view.setEnabled(True)
            self._recompute_op_pages()
            self._refresh_annotations()
            self.sidebar.select_thumb(self.view.current_page)
            self.ensure_page_data(self.view.current_page)
            self.status_changed.emit()
            return
        affected = payload.get("affected_pages")
        if isinstance(affected, list) and affected:
            valid = sorted({int(p) for p in affected if 0 <= int(p) < self.page_count})
            if valid:
                self.view.invalidate_pages(valid)
                for page in valid:
                    self.view.words.pop(page, None)
                    self._words_requested.discard(page)
                    self.lines_cache.pop(page, None)
                    self.text_lines_cache.pop(page, None)
                    self.ensure_page_data(page, force=True)
                self._refresh_annotations()
                self.status_changed.emit()
                return
        self.view.invalidate_all()
        self.view.words.clear()
        self._words_requested.clear()
        self.lines_cache.clear()
        self.text_lines_cache.clear()
        for page in self.view.visible_page_indices():
            self.ensure_page_data(page, force=True)
        self._refresh_annotations()
        self.status_changed.emit()

    def _on_saved(self, payload: dict[str, Any]) -> None:
        if not payload.get("is_copy"):
            store.clear_recovery(self.sha)
            self.dirty = False
            self.saved.emit(self)
        self.message(f"Saved {Path(payload['path']).name}")

    def _on_export_done(self, payload: dict[str, Any]) -> None:
        if payload.get("empty"):
            self.message("No typed or ink answers to export yet")
            return
        where = payload.get("path") or payload.get("directory") or ""
        self.message(f"Exported to {where}")

    def _on_print_page(self, payload: dict[str, Any]) -> None:
        if self._print_painter is None or self._print_printer is None:
            return
        printer = self._print_printer
        painter = self._print_painter
        if self._print_started:
            printer.newPage()
        self._print_started = True
        page_rect = printer.pageRect(QPrinter.Unit.DevicePixel)
        image = payload.get("image")
        if image is None:
            return
        target_size = page_rect.size().toSize()
        scaled = image.size().scaled(target_size, Qt.AspectRatioMode.KeepAspectRatio)
        x = page_rect.x() + (page_rect.width() - scaled.width()) / 2
        y = page_rect.y() + (page_rect.height() - scaled.height()) / 2
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(
            QRectF(x, y, scaled.width(), scaled.height()),
            image.scaled(scaled, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation),
        )

    def _on_print_done(self, payload: dict[str, Any]) -> None:
        if self._print_painter is not None:
            self._print_painter.end()
        self._print_painter = None
        self._print_printer = None
        self.message("Sent to printer")

    def _on_ocr_done(self, payload: dict[str, Any]) -> None:
        page = int(payload["page"])
        items = list(payload.get("items") or [])
        if items:
            self.undo.push(Operation("ocr", page, {"items": items}))
            self.dirty = True
        self.view.invalidate_page(page)
        self.ensure_page_data(page, force=True)
        self.message("OCR text layer added. Select and search the page now.")

    def _on_ocr_error(self, payload: dict[str, Any]) -> None:
        QMessageBox.information(self, "OCR unavailable", str(payload.get("message", "")))

    def _on_form_fields(self, payload: dict[str, Any]) -> None:
        callback = self._form_callbacks.pop(int(payload.get("token", 0)), None)
        if callback is not None:
            callback(payload.get("fields") or [])

    def _on_job_error(self, payload: dict[str, Any]) -> None:
        # A failed job never emits its result, which would leave the view's
        # pending map clogged (same requests silently dropped forever).
        self.view._pending.clear()
        self.view._tile_pending.clear()
        if payload.get("job") == "print_pages" and self._print_painter is not None:
            try:
                self._print_painter.end()
            except Exception:
                pass
            self._print_painter = None
            self._print_printer = None
        if payload.get("job") == "rebuild" and payload.get("structural"):
            self._structure_pending = False
            self._pending_focus_page = None
            self.view.setEnabled(True)
        self.message(f"{payload.get('job')} failed: {payload.get('message')}")

    # -- navigation ------------------------------------------------------
    def jump_to_page(self, page: int, record: bool = True) -> None:
        if not self.opened_ok or self.page_count == 0:
            return
        page = max(0, min(int(page), self.page_count - 1))
        if record:
            if self.history_pos < len(self.history) - 1:
                self.history = self.history[: self.history_pos + 1]
            if not self.history or self.history[-1] != page:
                self.history.append(page)
            self.history_pos = len(self.history) - 1
        self.view.go_to_page(page)

    def history_back(self) -> None:
        if self.history_pos > 0:
            self.history_pos -= 1
            self.view.go_to_page(self.history[self.history_pos])
            self.status_changed.emit()

    def history_forward(self) -> None:
        if self.history_pos < len(self.history) - 1:
            self.history_pos += 1
            self.view.go_to_page(self.history[self.history_pos])
            self.status_changed.emit()

    # -- page data -------------------------------------------------------
    def _page_changed(self, page: int) -> None:
        if (self.is_typing()
                and self.view.mode == "single"
                and page != getattr(self.tool, "page", page)
                and hasattr(self.tool, "_commit")):
            self.tool._commit()
        self.sidebar.select_thumb(page)
        for index in (page - 1, page, page + 1):
            if 0 <= index < self.page_count:
                self.ensure_page_data(index)
                self._queue_thumbnail(index)
        self.settings.remember_position(str(self.path), page, self.view.zoom, self.view.mode)
        self.status_changed.emit()

    def _zoom_changed(self, zoom: float) -> None:
        self.settings.remember_position(str(self.path), self.view.current_page, zoom, self.view.mode)
        self.status_changed.emit()

    def ensure_page_data(self, page: int, force: bool = False) -> None:
        if not self.opened_ok or not (0 <= page < self.page_count):
            return
        if force:
            self._words_requested.discard(page)
            self._links_requested.discard(page)
            self._annots_requested.discard(page)
            self.view.words.pop(page, None)
            self.view.links.pop(page, None)
            self.native_annots.pop(page, None)
        if page not in self.view.words and page not in self._words_requested:
            self._words_requested.add(page)
            self.worker.submit("words", doc_id=self.doc_id, page=page)
        if page not in self.view.links and page not in self._links_requested:
            self._links_requested.add(page)
            self.worker.submit("links", doc_id=self.doc_id, page=page)
        if page not in self.native_annots and page not in self._annots_requested:
            self._annots_requested.add(page)
            self.worker.submit("annots", doc_id=self.doc_id, page=page)

    def request_lines(self, page: int, callback: Callable[[list[dict]], None] | None = None) -> None:
        if page in self.lines_cache:
            if callback:
                callback(self.lines_cache[page])
            return
        if callback:
            self._line_callbacks.setdefault(page, []).append(callback)
        self.worker.submit("detect_lines", doc_id=self.doc_id, page=page)

    def request_text_lines(self, page: int,
                           callback: Callable[[list[dict]], None] | None = None) -> None:
        if page in self.text_lines_cache:
            if callback:
                callback(self.text_lines_cache[page])
            return
        if callback:
            self._text_callbacks.setdefault(page, []).append(callback)
        self.worker.submit("text_lines", doc_id=self.doc_id, page=page)

    def request_background(self, page: int, bbox: tuple[float, float, float, float],
                           callback: Callable[[tuple[int, int, int]], None]) -> None:
        token = self._next_token()
        self._bg_callbacks[token] = callback
        self.worker.submit("background", doc_id=self.doc_id, page=page, bbox=list(bbox), token=token)

    def request_pick_style(self, page: int, x: float, y: float,
                           callback: Callable[[dict[str, Any]], None]) -> None:
        token = self._next_token()
        self._style_callbacks[token] = callback
        self.worker.submit("pick_style", doc_id=self.doc_id, page=page, x=x, y=y, token=token)

    def request_pixel_color(self, page: int, x: float, y: float,
                            callback: Callable[[tuple[int, int, int]], None]) -> None:
        token = self._next_token()
        self._pixel_callbacks[token] = callback
        self.worker.submit("sample_pixel", doc_id=self.doc_id, page=page, x=x, y=y, token=token)

    def request_snapshot(self, page: int, rect: tuple[float, float, float, float],
                         callback: Callable[[QImage], None]) -> None:
        token = self._next_token()
        self._snapshot_callbacks[token] = callback
        self.worker.submit(
            "snapshot", doc_id=self.doc_id, page=page, rect=list(rect),
            scale=2.0, token=token,
        )

    def fill_forms(self) -> None:
        if not self.opened_ok:
            return
        target_page = self.view.current_page
        token = self._next_token()

        def got(fields: list[dict[str, Any]]) -> None:
            from .forms import FormFillerDialog

            dialog = FormFillerDialog(fields, self)
            if dialog.exec() == dialog.DialogCode.Accepted and fields:
                self.push_op(form_op(target_page, dialog.values()))
                self.message("Form fields updated")

        self._form_callbacks[token] = got
        self.worker.submit(
            "form_fields", doc_id=self.doc_id, page=target_page, token=token
        )

    def ocr_current_page(self) -> None:
        if not self.opened_ok:
            return
        page = self.view.current_page
        answer = QMessageBox.question(
            self, "OCR page",
            f"Run OCR on page {page + 1}? A text layer will be added so you can select and search it.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.message("Running OCR…")
            self.worker.submit("ocr_page", doc_id=self.doc_id, page=page)

    def refresh_ink_style(self) -> None:
        if self.tool is not None and hasattr(self.tool, "refresh_style"):
            self.tool.refresh_style()
        self.status_changed.emit()

    def _next_token(self) -> int:
        self._next_token_value += 1
        return self._next_token_value

    # -- thumbnails ------------------------------------------------------
    def _queue_thumbnail(self, page: int) -> None:
        if page < 0 or page >= self.page_count or page in self._thumb_requested:
            return
        self._thumb_requested.add(page)
        self._thumb_queue.append(page)
        if not self._thumb_timer.isActive():
            self._thumb_timer.start()

    def _process_thumb_queue(self) -> None:
        dpr = min(2.0, self.view._dpr())
        for _ in range(4):
            if not self._thumb_queue:
                self._thumb_timer.stop()
                return
            page = self._thumb_queue.popleft()
            self.worker.submit("thumbnail", doc_id=self.doc_id, page=page, width=150, dpr=dpr)

    # -- search ----------------------------------------------------------
    def start_search(self, query: str, case_sensitive: bool, whole_word: bool) -> None:
        self._search_token += 1
        token = self._search_token
        self.search = SearchState(query=query, case_sensitive=case_sensitive, whole_word=whole_word)
        self.sidebar.clear_search()
        if query.strip() and self.sidebar.isVisible():
            self.sidebar.setCurrentWidget(self.sidebar.search_list)
        self.view.set_search_state(self.search)
        self.find_bar.set_count(0, 0)
        if not query.strip():
            return
        self.worker.submit(
            "search",
            doc_id=self.doc_id,
            query=query,
            case_sensitive=case_sensitive,
            whole_word=whole_word,
            token=token,
        )

    def _on_search_page(self, payload: dict[str, Any]) -> None:
        if int(payload.get("token", 0)) != self._search_token:
            return
        for raw in payload.get("hits") or []:
            hit = SearchHit.from_dict(raw)
            self.search.hits.append(hit)
            self.sidebar.add_search_hit(hit.page, hit.snippet, len(self.search.hits))
        if self.search.current < 0 and self.search.hits:
            self.goto_search_index(0)
        else:
            self.view.set_search_state(self.search)
            self.find_bar.set_count(max(0, self.search.current + 1), len(self.search.hits))

    def _on_search_done(self, payload: dict[str, Any]) -> None:
        if int(payload.get("token", 0)) != self._search_token:
            return
        self.search.done = True
        total = len(self.search.hits)
        self.find_bar.set_count(max(0, self.search.current + 1), total)
        if total and self.search.current < 0:
            self.goto_search_index(0)
        self.message(f"{total} matches" if total else "No matches")

    def goto_search_index(self, index: int) -> None:
        if not (0 <= index < len(self.search.hits)):
            return
        self.search.current = index
        hit = self.search.hits[index]
        self.view.set_search_state(self.search)
        self.view.scroll_to_rect(hit.page, hit.rect)
        self.ensure_page_data(hit.page)
        if 0 <= index < self.sidebar.search_list.count():
            self.sidebar.search_list.setCurrentRow(index)
        self.find_bar.set_count(index + 1, len(self.search.hits))

    def next_search_hit(self) -> None:
        hit = self.search.next_hit()
        if hit is not None:
            self.goto_search_index(self.search.current)

    def previous_search_hit(self) -> None:
        hit = self.search.previous_hit()
        if hit is not None:
            self.goto_search_index(self.search.current)

    def _search_closed(self) -> None:
        self.search = SearchState()
        self.view.set_search_state(self.search)
        self.sidebar.clear_search()

    def search_selection(self) -> None:
        text = self.view.selected_text().strip().replace("\n", " ")
        if text:
            self.find_bar.open(text[:120])

    # -- selection menus and annotations --------------------------------
    def _active_selection(self) -> Any:
        selection = self.view.selection
        if selection is None or selection.empty:
            return None
        return selection

    def copy_selection(self) -> None:
        if self.is_typing() and hasattr(self.tool, "_copy_active"):
            self.tool._copy_active()
            return
        text = self.view.selected_text()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.message("Copied")
            return
        if self.selected_write_id:
            self.copy_write_op(self.selected_write_id)

    def copy_page_image(self) -> None:
        item = self.view.current_item()
        if item is not None and item.image is not None:
            QGuiApplication.clipboard().setImage(item.image)
            self.message("Page image copied")

    def add_text_mark(self, subtype: str, color: tuple[int, int, int]) -> None:
        selection = self._active_selection()
        if selection is None:
            self.message("Select text first")
            return
        quads = [[r.x(), r.y(), r.right(), r.bottom()] for r in selection.rects()]
        opacity = 0.32 if subtype == "Highlight" else 1.0
        op = annot_op(
            selection.page,
            subtype,
            quads=quads,
            color=list(color),
            opacity=opacity,
            content=selection.text()[:300],
        )
        self.push_op(op)

    def add_note_from_selection(self) -> None:
        selection = self._active_selection()
        if selection is None:
            return
        text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Note text:")
        if not ok or not text.strip():
            return
        box = selection.bbox()
        self.push_op(
            annot_op(selection.page, "Text", point=[box.x(), box.y()], content=text)
        )

    def add_note_at(self, page: int, x: float, y: float) -> None:
        text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Note text:")
        if ok and text.strip():
            self.push_op(annot_op(page, "Text", point=[x, y], content=text))

    def edit_selected_text(self) -> None:
        selection = self._active_selection()
        if selection is None:
            self.message("Select text first")
            return
        self.set_tool_name("edit")
        if hasattr(self.tool, "begin_selection"):
            self.tool.begin_selection(selection)

    def show_selection_menu(self, global_pos: Any) -> None:
        selection = self._active_selection()
        menu = QMenu(self)
        menu.addAction("Copy", self.copy_selection)
        highlight_menu = menu.addMenu("Highlight")
        for name, color in HIGHLIGHT_COLORS.items():
            highlight_menu.addAction(name, lambda c=color: self.add_text_mark("Highlight", c))
        menu.addAction("Underline", lambda: self.add_text_mark("Underline", (35, 90, 220)))
        menu.addAction("Strikeout", lambda: self.add_text_mark("StrikeOut", (220, 40, 40)))
        menu.addAction("Squiggly", lambda: self.add_text_mark("Squiggly", (220, 40, 40)))
        menu.addSeparator()
        edit_action = menu.addAction("Edit text", self.edit_selected_text)
        edit_action.setEnabled(selection is not None)
        menu.addAction("Search selection", self.search_selection)
        menu.addAction("Add note", self.add_note_from_selection)
        menu.addSeparator()
        menu.addAction("Add bookmark", self.add_bookmark)
        menu.exec(global_pos)

    def show_page_menu(self, page: int, point: Any, global_pos: Any) -> None:
        menu = QMenu(self)
        if point is not None:
            target = self.find_write_target(page, point.x(), point.y())
            if target is not None:
                op_id = str(target["id"])
                menu.addAction("Edit typed text", lambda: self.edit_write_op(op_id))
                menu.addAction("Copy typed text", lambda: self.copy_write_op(op_id))
                menu.addAction("Increase size (+2 pt)", lambda: self.resize_write_op(op_id, delta=2.0))
                menu.addAction("Decrease size (-2 pt)", lambda: self.resize_write_op(op_id, delta=-2.0))
                menu.addAction("Delete typed text", lambda: self.delete_write_op(op_id))
                menu.addSeparator()
            else:
                annot = self.annotation_at(page, point.x(), point.y())
                if annot is not None:
                    aid = str(annot["id"])
                    subtype = str(annot.get("subtype", "Annotation"))
                    if subtype in {"Text", "FreeText"}:
                        menu.addAction(f"Edit {subtype} text…", lambda: self.edit_annotation_text(aid))
                    menu.addAction(f"Recolor {subtype}…", lambda: self.recolor_annotation(aid))
                    menu.addAction(f"Delete {subtype}", lambda: self.delete_annotation(aid))
                    menu.addSeparator()
            menu.addAction("Write here", lambda: self._write_at(page, point.x(), point.y()))
            menu.addAction("Add note here", lambda: self.add_note_at(page, point.x(), point.y()))
            menu.addSeparator()
        menu.addAction("Add bookmark", self.add_bookmark)
        menu.addAction("Copy page image", self.copy_page_image)
        menu.addAction("Search page", self._search_page)
        menu.addSeparator()
        menu.addAction("Select all text", self._select_all)
        menu.addAction("Toggle debug overlay", self.main.toggle_debug)
        menu.exec(global_pos)

    def show_write_menu(self, op_id: str, global_pos: Any) -> None:
        self.select_write_op(op_id)
        menu = QMenu(self)
        menu.addAction("Edit typed text (Double-click)", lambda: self.edit_write_op(op_id))
        menu.addAction("Copy typed text (Ctrl+C)", lambda: self.copy_write_op(op_id))
        menu.addAction("Duplicate (Ctrl+D)", lambda: self.duplicate_write_op(op_id))
        menu.addSeparator()
        menu.addAction("Increase font size (+2 pt)", lambda: self.resize_write_op(op_id, delta=2.0))
        menu.addAction("Decrease font size (-2 pt)", lambda: self.resize_write_op(op_id, delta=-2.0))
        menu.addAction("Set exact font size…", lambda: self._prompt_write_size(op_id))
        menu.addAction("Change ink color…", lambda: self.recolor_annotation(op_id))
        case_menu = menu.addMenu("Change Case")
        for label, mode in (
            ("Sentence case", "sentence"),
            ("lowercase", "lower"),
            ("UPPERCASE", "upper"),
            ("Capitalize Each Word", "title"),
            ("tOGGLE cASE", "toggle"),
        ):
            case_menu.addAction(label, lambda checked=False, m=mode: self.restyle_write_op(op_id, text_case=m))
        menu.addAction("Clear Formatting", lambda: self.restyle_write_op(op_id, clear_format=True))
        menu.addSeparator()
        menu.addAction("Delete typed text (Del)", lambda: self.delete_write_op(op_id))
        menu.exec(global_pos)

    def _prompt_write_size(self, op_id: str) -> None:
        op = self.get_write_op(op_id)
        if op is None:
            return
        lines = op.data.get("lines") or []
        current_size = float(lines[0].get("size", 14.0)) if lines else 14.0
        size, ok = QInputDialog.getDouble(
            self, "Font size", "Size (pt):", current_size, 6.0, 72.0, 1
        )
        if ok:
            self.resize_write_op(op_id, new_size=size)

    def _write_at(self, page: int, x: float, y: float) -> None:
        self.main.set_tool("write")
        tool = self.tool
        if hasattr(tool, "_pending") and hasattr(tool, "_begin"):
            tool._pending = (page, x, y)
            lines = self.lines_cache.get(page)
            if lines is None:
                self.request_lines(
                    page,
                    lambda found, p=page, t=tool: t._begin(p, found) if self.tool is t else None,
                )
            else:
                tool._begin(page, lines)

    def _search_page(self) -> None:
        self.find_bar.open()

    def _select_all(self) -> None:
        if self.is_typing() and hasattr(self.tool, "_select_all_active"):
            self.tool._select_all_active()
            return
        page = self.view.current_page
        words = self.view.words.get(page, [])
        if words:
            self.view.apply_selection(page, list(range(len(words))))

    # -- page structure --------------------------------------------------
    def _recompute_op_pages(self) -> None:
        self._op_pages = current_page_map(self.undo.ops)

    def op_page(self, op: Operation) -> int | None:
        """Current page index for a content op, or None if its page is gone."""
        if op.id not in self._op_pages:
            self._recompute_op_pages()
        return self._op_pages.get(op.id)

    def commit_active_editing(self) -> None:
        """Flush an in-progress typing block before changing page structure."""
        if self.is_typing() and hasattr(self.tool, "_commit"):
            try:
                self.tool._commit()
            except Exception:
                pass

    def _remap_bookmarks_for_page_op(self, op: Operation) -> None:
        if not self.bookmarks:
            return
        before = copy.deepcopy(self.bookmarks)
        after: list[dict[str, Any]] = []
        count = int((op.data or {}).get("count", 1)) if op.kind == "page_insert" else 0
        deleted = {
            int(page)
            for page in (op.data or {}).get("pages", [])
            if 0 <= int(page) < self.page_count
        }
        if op.kind == "page_insert":
            new_count = self.page_count + count
        else:
            new_count = max(1, self.page_count - len(deleted))
        for bookmark in before:
            page = int(bookmark.get("page", 0))
            if op.kind == "page_insert":
                if page >= int(op.page):
                    page += count
            elif op.kind == "page_delete":
                page -= sum(1 for gone in deleted if gone < page)
            updated = dict(bookmark)
            updated["page"] = max(0, min(page, new_count - 1))
            after.append(updated)
        op.data["bookmarks_before"] = before
        op.data["bookmarks_after"] = after
        self.bookmarks = after
        self.sidebar.set_bookmarks(self.bookmarks)

    def _restore_page_op_bookmarks(self, op: Operation, phase: str) -> None:
        key = f"bookmarks_{phase}"
        if key in (op.data or {}):
            self.bookmarks = copy.deepcopy(op.data[key])
            self.sidebar.set_bookmarks(self.bookmarks)

    def insert_blank_pages(
        self,
        at: int,
        count: int,
        width: float,
        height: float,
        grid: dict[str, Any],
    ) -> None:
        if not self.opened_ok or self._structure_pending:
            return
        self.commit_active_editing()
        count = max(1, min(20, int(count)))
        at = max(0, min(int(at), self.page_count))
        op = page_insert_op(at, count, float(width), float(height), grid)
        self._pending_focus_page = at
        self._remap_bookmarks_for_page_op(op)
        self.push_op(op)
        noun = "page" if count == 1 else "pages"
        self.message(f"Inserted {count} blank {noun} — Ctrl+Z undoes")

    def open_insert_page_dialog(self, anchor: int | None = None,
                                position: str = "after") -> None:
        if not self.opened_ok or self._structure_pending:
            return
        from .page_dialog import InsertPageDialog

        if anchor is None:
            anchor = self.view.current_page
        anchor = max(0, min(int(anchor), self.page_count - 1))
        if self.view.page_sizes:
            width, height, _rotation = self.view.page_sizes[anchor]
            # page_sizes already stores the displayed (rotated) box.
            current_size = (width, height)
        else:
            current_size = (595.0, 842.0)
        dialog = InsertPageDialog(
            self,
            anchor=anchor,
            position=position,
            page_count=self.page_count,
            current_size=current_size,
            defaults=dict(self.settings.insert_page_defaults or {}),
        )
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        values = dialog.values()
        self.settings.insert_page_defaults = values.pop("defaults")
        self.settings.save()
        self.insert_blank_pages(**values)

    def delete_pages(self, pages: list[int], confirm: bool = True) -> None:
        if not self.opened_ok or self._structure_pending:
            return
        self.commit_active_editing()
        valid = sorted({int(page) for page in pages if 0 <= int(page) < self.page_count})
        if not valid:
            return
        if len(valid) >= self.page_count:
            self.message("A PDF must keep at least one page")
            return
        if confirm:
            label = "this page" if len(valid) == 1 else f"{len(valid)} pages"
            answer = QMessageBox.question(
                self,
                "Delete pages",
                f"Delete {label} from this document?\n\n"
                "This changes the saved PDF. You can undo it with Ctrl+Z.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        current = self.view.current_page
        below = sum(1 for page in valid if page < current)
        self._pending_focus_page = max(
            0, min(current - below, self.page_count - len(valid) - 1)
        )
        op = page_delete_op(valid)
        self._remap_bookmarks_for_page_op(op)
        self.push_op(op)
        noun = "page" if len(valid) == 1 else f"{len(valid)} pages"
        self.message(f"Deleted {noun} — Ctrl+Z undoes")

    def delete_current_page(self) -> None:
        self.delete_pages([self.view.current_page])

    def delete_selected_pages(self, pages: list[int]) -> None:
        self.delete_pages(pages)

    # -- tools -----------------------------------------------------------
    def set_tool_name(self, name: str) -> None:
        from .tools import (draw, edit_text, eraser, eyedropper, highlight, note,
                            scroll, shapes, snapshot, write)

        mapping = {
            "select": SelectTool,
            "scroll": scroll.ScrollTool,
            "highlight": lambda v, t: highlight.TextMarkTool(v, t, "Highlight"),
            "underline": lambda v, t: highlight.TextMarkTool(v, t, "Underline"),
            "strikeout": lambda v, t: highlight.TextMarkTool(v, t, "StrikeOut"),
            "squiggly": lambda v, t: highlight.TextMarkTool(v, t, "Squiggly"),
            "draw": draw.InkTool,
            "line": lambda v, t: shapes.ShapeTool(v, t, "Line"),
            "arrow": lambda v, t: shapes.ShapeTool(v, t, "Line", arrow=True),
            "rect": lambda v, t: shapes.ShapeTool(v, t, "Rect"),
            "ellipse": lambda v, t: shapes.ShapeTool(v, t, "Ellipse"),
            "note": note.NoteTool,
            "write": write.WriteTool,
            "edit": edit_text.EditTextTool,
            "eyedropper": eyedropper.EyedropperTool,
            "eraser": eraser.EraserTool,
            "snapshot": snapshot.SnapshotTool,
            "freetext": note.FreeTextTool,
            "stamp": note.StampTool,
        }
        factory = mapping.get(name)
        if factory is None:
            return
        if name != "select":
            self.select_write_op(None)
        # Deactivate the outgoing tool BEFORE overwriting self.tool/self.tool_name
        # so commit hooks still see the outgoing tool cleanly.
        if self.tool is not None and hasattr(self.tool, "deactivate"):
            self.tool.deactivate()
        new_tool = factory(self.view, self)
        self.tool = new_tool
        self.tool_name = name
        # Set view.tool without double-calling deactivate() on the already-deactivated tool.
        self.view.tool = new_tool
        if hasattr(new_tool, "activate"):
            new_tool.activate()
        self.view.setCursor(new_tool.cursor)
        self.status_changed.emit()

    # -- undo / saving ---------------------------------------------------
    def push_op(self, op: Operation) -> None:
        self.undo.push(op)
        self._recompute_op_pages()
        self.dirty = True
        if op.kind.startswith("page_"):
            self.select_write_op(None)
            self._structure_pending = True
            self.view.setEnabled(False)
            self._rebuild(structural=True)
        elif op.kind == "rewrite":
            page = self.op_page(op)
            self._rebuild(affected_pages=[page] if page is not None else None)
        else:
            self.worker.submit("apply_op", doc_id=self.doc_id, op=op.to_dict())
            if op.kind in {"annot", "modify_annot", "delete_annot", "write"}:
                self._refresh_annotations()
            if not self.answers_visible and op.kind == "write":
                page = self.op_page(op)
                self._rebuild(affected_pages=[page] if page is not None else None)
        self.status_changed.emit()

    def undo_action(self) -> None:
        if self._structure_pending:
            return
        if self.is_typing() and hasattr(self.tool, "undo_text") and self.tool.undo_text():
            return
        op = self.undo.undo()
        if op is not None:
            self.select_write_op(None)
            self.dirty = True
            self._recompute_op_pages()
            structural = op.kind.startswith("page_")
            if structural:
                self._restore_page_op_bookmarks(op, "before")
                self._structure_pending = True
                self.view.setEnabled(False)
                self._pending_focus_page = None
                self._rebuild(structural=True)
            else:
                affected = [op.page] if 0 <= op.page < self.page_count else None
                self._rebuild(structural=False, affected_pages=affected)

    def redo_action(self) -> None:
        if self._structure_pending:
            return
        if self.is_typing() and hasattr(self.tool, "redo_text") and self.tool.redo_text():
            return
        op = self.undo.redo()
        if op is not None:
            self.select_write_op(None)
            self.dirty = True
            self._recompute_op_pages()
            structural = op.kind.startswith("page_")
            if structural:
                self._restore_page_op_bookmarks(op, "after")
                self._structure_pending = True
                self.view.setEnabled(False)
                self._pending_focus_page = None
                self._rebuild(structural=True)
            else:
                page = self.op_page(op)
                affected = [page] if page is not None else None
                self._rebuild(structural=False, affected_pages=affected)

    def set_editing_write_id(
        self,
        op_id: str | None,
        rebuild: bool = True,
        page: int | None = None,
    ) -> None:
        if self._editing_write_id == op_id:
            return
        self._editing_write_id = op_id
        if rebuild:
            affected = [page] if (page is not None and 0 <= page < self.page_count) else None
            self._rebuild(affected_pages=affected)

    def _visible_ops(self) -> list[Operation]:
        ops = (
            list(self.undo.ops)
            if self.answers_visible
            else [op for op in self.undo.ops if op.kind not in {"write", "rewrite"}]
        )
        if not self._editing_write_id:
            return ops
        # Exclude the write/rewrite chain currently open for live editing so
        # the old committed text does not ghost underneath the live preview.
        excluded: set[str] = {self._editing_write_id}
        changed = True
        while changed:
            changed = False
            for op in ops:
                if op.kind == "rewrite" and op.id in excluded:
                    target = str(op.data.get("target", ""))
                    if target and target not in excluded:
                        excluded.add(target)
                        changed = True
        return [op for op in ops if op.id not in excluded]

    def active_write_ops(self) -> list[Operation]:
        current: list[Operation] = []
        for op in self.undo.ops:
            if op.kind == "write":
                current.append(op)
            elif op.kind == "rewrite":
                target = str(op.data.get("target", ""))
                current = [item for item in current if item.id != target]
                current.append(op)
        return [
            op for op in current
            if op.data.get("lines") and op.id != self._editing_write_id
            and self.op_page(op) is not None
        ]

    def get_write_op(self, op_id: str) -> Operation | None:
        for op in self.active_write_ops():
            if op.id == op_id:
                return op
        return None

    def write_op_bbox(self, op: Operation) -> tuple[float, float, float, float] | None:
        from . import fonts_ui

        cached = self._write_bbox_cache.get(op.id, KeyError)
        if cached is not KeyError:
            return cached
        lines = op.data.get("lines") or []
        if not lines:
            self._write_bbox_cache[op.id] = None
            return None
        data = op.data
        family = str(data.get("fontname") or "Caveat")
        try:
            if data.get("fontfile"):
                family = fonts_ui.register_font(str(data.get("fontfile")))
        except Exception:
            pass
        xs0: list[float] = []
        ys0: list[float] = []
        xs1: list[float] = []
        ys1: list[float] = []
        bold = bool(data.get("bold", False))
        italic = bool(data.get("italic", False))
        for line in lines:
            size = float(line.get("size", 12))
            text = str(line.get("text", ""))
            width = max(14.0, fonts_ui.text_width(family, text, size, bold=bold, italic=italic))
            x0 = float(line.get("x", 0))
            base = float(line.get("y", 0))
            xs0.append(x0 - 3.0)
            ys0.append(base - size * 0.95)
            xs1.append(x0 + width + 3.0)
            ys1.append(base + size * 0.3)
        bbox = (min(xs0), min(ys0), max(xs1), max(ys1))
        self._write_bbox_cache[op.id] = bbox
        return bbox

    def find_write_target(self, page: int, x: float, y: float) -> dict[str, Any] | None:
        from . import fonts_ui

        ops = self.active_write_ops()
        if not ops:
            return None
        for op in reversed(ops):
            if self.op_page(op) != page:
                continue
            data = op.data
            family = str(data.get("fontname") or "Caveat")
            try:
                if data.get("fontfile"):
                    family = fonts_ui.register_font(str(data.get("fontfile")))
            except Exception:
                pass
            # Cheap bbox reject first so hover doesn't shape text per op.
            bbox = self.write_op_bbox(op)
            if bbox is not None and not (
                bbox[0] - 4 <= x <= bbox[2] + 4 and bbox[1] - 4 <= y <= bbox[3] + 4
            ):
                continue
            bold = bool(data.get("bold", False))
            italic = bool(data.get("italic", False))
            for line in data.get("lines", []):
                size = float(line.get("size", 12))
                width = max(
                    14.0,
                    fonts_ui.text_width(family, str(line.get("text", "")), size, bold=bold, italic=italic),
                )
                x0 = float(line.get("x", 0))
                base = float(line.get("y", 0))
                if x0 - 6 <= x <= x0 + width + 6 and base - size * 1.1 <= y <= base + size * 0.4:
                    return {"id": op.id, "page": page, "data": data, "line": line}
            if bbox is not None:
                first_line = (data.get("lines") or [{}])[0]
                return {"id": op.id, "page": page, "data": data, "line": first_line}
        return None

    @staticmethod
    def _write_format_kwargs(data: dict[str, Any]) -> dict[str, Any]:
        return {
            "bold": bool(data.get("bold", False)),
            "italic": bool(data.get("italic", False)),
            "underline": bool(data.get("underline", False)),
            "strikeout": bool(data.get("strikeout", False)),
            "highlight": str(data.get("highlight") or ""),
            "align": str(data.get("align") or "left"),
            "line_spacing": float(data.get("line_spacing", 1.0) or 1.0),
        }

    def select_write_op(self, op_id: str | None) -> None:
        for item in self.view.pages:
            item.set_selected_write_rect(None)
        self.selected_write_id = op_id
        if not op_id:
            self.status_changed.emit()
            return
        op = self.get_write_op(op_id)
        if op is None:
            self.selected_write_id = None
            self.status_changed.emit()
            return
        bbox = self.write_op_bbox(op)
        current = self.op_page(op)
        if bbox is not None and current is not None and 0 <= current < len(self.view.pages):
            self.view.pages[current].set_selected_write_rect(bbox)
        lines = op.data.get("lines") or []
        if lines and hasattr(self.main, "sync_writing_controls"):
            size = float(lines[0].get("size", self.settings.handwriting_size or 14.0))
            fontfile = str(op.data.get("fontfile") or self.settings.handwriting_font)
            color_rgb = op.data.get("color")
            color_hex = (
                f"#{int(color_rgb[0]):02x}{int(color_rgb[1]):02x}{int(color_rgb[2]):02x}"
                if isinstance(color_rgb, (list, tuple)) and len(color_rgb) == 3
                else self.settings.handwriting_color
            )
            self.main.sync_writing_controls(
                fontfile=fontfile,
                size=size,
                color_hex=color_hex,
                **self._write_format_kwargs(op.data),
            )
        self.status_changed.emit()

    def move_write_op(self, op_id: str, dx: float, dy: float) -> None:
        op = self.get_write_op(op_id)
        if op is None:
            return
        data = op.data
        new_lines = [
            {
                "text": str(line.get("text", "")),
                "x": float(line.get("x", 0)) + dx,
                "y": float(line.get("y", 0)) + dy,
                "size": float(line.get("size", 14.0)),
            }
            for line in data.get("lines", [])
        ]
        current = self.op_page(op)
        if current is None:
            return
        new_op = rewrite_op(
            op.id,
            current,
            new_lines,
            str(data.get("fontfile") or ""),
            str(data.get("fontname") or "Caveat"),
            tuple(data.get("color") or (26, 63, 181)),
            float(data.get("opacity", 1.0)),
            int(data.get("rotation", 0)),
            bool(data.get("realism", False)),
            int(data.get("seed", 1)),
            source_text=data.get("source_text"),
            box_x0=float(data["box_x0"]) + dx if "box_x0" in data else None,
            box_x1=float(data["box_x1"]) + dx if "box_x1" in data else None,
            **self._write_format_kwargs(data),
        )
        self.push_op(new_op)
        self.select_write_op(new_op.id)
        self.message("Moved typed text")

    def duplicate_write_op(self, op_id: str, dx: float = 12.0, dy: float = 18.0) -> None:
        op = self.get_write_op(op_id)
        if op is None:
            return
        data = op.data
        current = self.op_page(op)
        if current is None:
            return
        new_lines = [
            {
                "text": str(line.get("text", "")),
                "x": float(line.get("x", 0)) + dx,
                "y": float(line.get("y", 0)) + dy,
                "size": float(line.get("size", 14.0)),
            }
            for line in data.get("lines", [])
        ]
        dup = write_op(
            current,
            new_lines,
            str(data.get("fontfile") or ""),
            str(data.get("fontname") or "Caveat"),
            tuple(data.get("color") or (26, 63, 181)),
            float(data.get("opacity", 1.0)),
            int(data.get("rotation", 0)),
            bool(data.get("realism", False)),
            int(data.get("seed", 1)) + 1,
            source_text=data.get("source_text"),
            box_x0=float(data["box_x0"]) + dx if "box_x0" in data else None,
            box_x1=float(data["box_x1"]) + dx if "box_x1" in data else None,
            **self._write_format_kwargs(data),
        )
        self.push_op(dup)
        self.select_write_op(dup.id)
        self.message("Duplicated typed text")

    def resize_write_op(self, op_id: str, new_size: float | None = None, delta: float = 0.0) -> None:
        op = self.get_write_op(op_id)
        if op is None:
            return
        data = op.data
        lines = data.get("lines") or []
        if not lines:
            return
        base_size = float(lines[0].get("size", 14.0))
        target_size = max(6.0, min(72.0, float(new_size) if new_size is not None else base_size + delta))
        ratio = target_size / max(1.0, base_size)
        base_y0 = float(lines[0].get("y", 0))
        new_lines = []
        for idx, line in enumerate(lines):
            ly = float(line.get("y", 0))
            new_y = base_y0 if idx == 0 else base_y0 + (ly - base_y0) * ratio
            new_lines.append(
                {
                    "text": str(line.get("text", "")),
                    "x": float(line.get("x", 0)),
                    "y": new_y,
                    "size": target_size,
                }
            )
        current = self.op_page(op)
        if current is None:
            return
        new_op = rewrite_op(
            op.id,
            current,
            new_lines,
            str(data.get("fontfile") or ""),
            str(data.get("fontname") or "Caveat"),
            tuple(data.get("color") or (26, 63, 181)),
            float(data.get("opacity", 1.0)),
            int(data.get("rotation", 0)),
            bool(data.get("realism", False)),
            int(data.get("seed", 1)),
            source_text=data.get("source_text"),
            box_x0=float(data["box_x0"]) if "box_x0" in data else None,
            box_x1=float(data["box_x1"]) if "box_x1" in data else None,
            **self._write_format_kwargs(data),
        )
        self.settings.handwriting_size = target_size
        self.push_op(new_op)
        self.select_write_op(new_op.id)
        self.message(f"Typed text size: {target_size:.1f} pt")

    def restyle_write_op(
        self,
        op_id: str,
        *,
        fontfile: str | None = None,
        color_hex: str | None = None,
        size: float | None = None,
        bold: bool | None = None,
        italic: bool | None = None,
        underline: bool | None = None,
        strikeout: bool | None = None,
        highlight: str | None = None,
        align: str | None = None,
        line_spacing: float | None = None,
        text_case: str | None = None,
        list_mode: str | None = None,
        clear_format: bool = False,
    ) -> bool:
        op = self.get_write_op(op_id)
        if op is None:
            return False
        if size is not None:
            self.resize_write_op(op_id, new_size=size)
            return True
        import re
        from PyQt6.QtGui import QColor

        from . import fonts_ui
        from .tools.write import apply_text_case

        data = op.data
        use_fontfile = str(fontfile if fontfile is not None else data.get("fontfile") or "")
        use_family = (
            fonts_ui.register_font(use_fontfile)
            if use_fontfile
            else str(data.get("fontname") or "Caveat")
        )
        if color_hex is not None:
            qc = QColor(color_hex)
            use_color = (qc.red(), qc.green(), qc.blue()) if qc.isValid() else tuple(data.get("color") or (26, 63, 181))
            use_opacity = 0.82 if color_hex.lower() == "#55565c" else 1.0
        else:
            use_color = tuple(data.get("color") or (26, 63, 181))
            use_opacity = float(data.get("opacity", 1.0))
        fmt = self._write_format_kwargs(data)
        if clear_format:
            fmt.update({
                "bold": False, "italic": False, "underline": False,
                "strikeout": False, "highlight": "", "align": "left", "line_spacing": 1.0,
            })
        else:
            for key, val in (
                ("bold", bold), ("italic", italic), ("underline", underline),
                ("strikeout", strikeout), ("highlight", highlight),
                ("align", align), ("line_spacing", line_spacing),
            ):
                if val is not None:
                    fmt[key] = val
        current = self.op_page(op)
        if current is None:
            return False
        lines = [dict(item) for item in (data.get("lines") or [])]
        if text_case is not None:
            for item in lines:
                item["text"] = apply_text_case(str(item.get("text", "")), text_case)
        if list_mode == "bullet":
            all_b = all(str(item.get("text", "")).startswith("• ") for item in lines)
            for item in lines:
                clean = re.sub(r"^(• |- |\d+\. )", "", str(item.get("text", "")))
                item["text"] = clean if all_b else f"• {clean}"
        elif list_mode == "number":
            all_n = all(bool(re.match(r"^\d+\. ", str(item.get("text", "")))) for item in lines)
            for idx, item in enumerate(lines, start=1):
                clean = re.sub(r"^(• |- |\d+\. )", "", str(item.get("text", "")))
                item["text"] = clean if all_n else f"{idx}. {clean}"
        if align is not None and lines:
            page_w = float(self.view.pages[current].page_width) if 0 <= current < len(self.view.pages) else 595.0
            box_x0 = 24.0
            box_x1 = max(box_x0 + 40.0, page_w - 24.0)
            for item in lines:
                sz = float(item.get("size", 14.0))
                w = fonts_ui.text_width(use_family, str(item.get("text", "")), sz,
                                        bold=fmt["bold"], italic=fmt["italic"])
                if align == "center":
                    item["x"] = box_x0 + max(0.0, (box_x1 - box_x0 - w) / 2.0)
                elif align == "right":
                    item["x"] = max(box_x0, box_x1 - w)
                else:
                    item["x"] = box_x0
        if line_spacing is not None and len(lines) > 1:
            base_y = float(lines[0].get("y", 0))
            base_pitch = max(float(lines[0].get("size", 14.0)) * 1.4,
                             (float(lines[1].get("y", base_y)) - base_y) / max(0.5, float(data.get("line_spacing", 1.0) or 1.0)))
            for idx, item in enumerate(lines):
                item["y"] = base_y + idx * base_pitch * float(fmt["line_spacing"])
        new_op = rewrite_op(
            op.id,
            current,
            lines,
            use_fontfile,
            use_family,
            use_color,
            use_opacity,
            int(data.get("rotation", 0)),
            bool(data.get("realism", False)),
            int(data.get("seed", 1)),
            **fmt,
        )
        self.push_op(new_op)
        self.select_write_op(new_op.id)
        self.message(f"Updated typed text style ({use_family})")
        return True

    def delete_write_op(self, op_id: str) -> None:
        op = self.get_write_op(op_id)
        if op is None:
            return
        data = op.data
        self.select_write_op(None)
        current = self.op_page(op)
        if current is None:
            return
        del_op = rewrite_op(
            op.id,
            current,
            [],
            str(data.get("fontfile") or ""),
            str(data.get("fontname") or "Caveat"),
            tuple(data.get("color") or (26, 63, 181)),
            float(data.get("opacity", 1.0)),
            int(data.get("rotation", 0)),
            bool(data.get("realism", False)),
            int(data.get("seed", 1)),
        )
        self.push_op(del_op)
        self.message("Deleted typed text (Ctrl+Z to undo)")

    def copy_write_op(self, op_id: str) -> None:
        op = self.get_write_op(op_id)
        if op is None:
            return
        text = "\n".join(str(line.get("text", "")) for line in op.data.get("lines", []))
        if text:
            QGuiApplication.clipboard().setText(text)
            self.message("Copied typed text")

    def edit_write_op(self, op_id: str) -> None:
        op = self.get_write_op(op_id)
        if op is None:
            return
        self.select_write_op(None)
        self.main.set_tool("write")
        current = self.op_page(op)
        if current is None:
            return
        target = {
            "id": op.id,
            "page": current,
            "data": op.data,
            "line": (op.data.get("lines") or [{}])[0],
        }
        lines = self.lines_cache.get(current)
        tool = self.tool
        if hasattr(tool, "_begin_rewrite"):
            if lines is None:
                self.request_lines(
                    current,
                    lambda found, p=current, t=target, w=tool: w._begin_rewrite(p, found, t) if self.tool is w else None,
                )
            else:
                tool._begin_rewrite(current, lines, target)

    def _rebuild(self, structural: bool = False, affected_pages: list[int] | None = None) -> None:
        self.worker.submit(
            "rebuild",
            doc_id=self.doc_id,
            ops=[op.to_dict() for op in self._visible_ops()],
            structural=structural,
            affected_pages=affected_pages,
        )
        self.status_changed.emit()

    def _on_annotation_activated(self, op_id: str) -> None:
        write = self.get_write_op(op_id)
        if write is not None:
            page = self.op_page(write)
            bbox = self.write_op_bbox(write)
            if page is not None and bbox is not None:
                self.view.scroll_to_rect(page, QRectF(bbox[0], bbox[1], bbox[2] - bbox[0], bbox[3] - bbox[1]))
            if self.tool_name == "select":
                self.select_write_op(op_id)
            return
        entry = self._active_annotation_map().get(op_id)
        if entry is None:
            if op_id.startswith("native:"):
                for page_idx, items in self.native_annots.items():
                    for item in items:
                        if f"native:{page_idx}:{item.get('xref')}" == op_id:
                            rect_vals = item.get("rect")
                            if rect_vals and len(rect_vals) >= 4:
                                self.view.scroll_to_rect(
                                    page_idx,
                                    QRectF(
                                        float(rect_vals[0]),
                                        float(rect_vals[1]),
                                        max(1.0, float(rect_vals[2]) - float(rect_vals[0])),
                                        max(1.0, float(rect_vals[3]) - float(rect_vals[1])),
                                    ),
                                )
                            else:
                                self.jump_to_page(page_idx)
                            content = str(item.get("content") or "").strip()
                            author = str(item.get("title") or "").strip()
                            if content:
                                prefix = f"{author}: " if author else "PDF note: "
                                self.message(f"{prefix}{content}")
                            return
            return
        page = int(entry["page"])
        data = entry["data"]
        rect: QRectF | None = None
        if "rect" in data and len(data["rect"]) >= 4:
            r = data["rect"]
            rect = QRectF(float(r[0]), float(r[1]), float(r[2]) - float(r[0]), float(r[3]) - float(r[1]))
        elif "quads" in data and data["quads"]:
            q = data["quads"][0]
            rect = QRectF(float(q[0]), float(q[1]), float(q[2]) - float(q[0]), float(q[3]) - float(q[1]))
        elif "point" in data and len(data["point"]) >= 2:
            pt = data["point"]
            rect = QRectF(float(pt[0]), float(pt[1]), 16.0, 16.0)
        elif "p1" in data and "p2" in data:
            p1, p2 = data["p1"], data["p2"]
            rect = QRectF(min(p1[0], p2[0]), min(p1[1], p2[1]), abs(p2[0] - p1[0]), abs(p2[1] - p1[1]))
        if rect is not None:
            self.view.scroll_to_rect(page, rect)

    def set_answers_visible(self, visible: bool) -> None:
        if visible == self.answers_visible:
            return
        self.answers_visible = visible
        self.settings.show_answers = visible
        self._rebuild()
        self.message("Answers shown" if visible else "Answers hidden — practice on a clean paper")

    def clear_answers(self) -> None:
        if not any(op.kind in {"write", "rewrite"} for op in self.undo.ops):
            self.message("There are no written answers to clear")
            return
        answer = QMessageBox.question(
            self, "Clear my answers",
            "Remove all handwritten answers from this session? Annotations are kept.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.select_write_op(None)
        self.undo.ops = [op for op in self.undo.ops if op.kind not in {"write", "rewrite"}]
        self.undo.redo_ops.clear()
        self.dirty = True
        self._rebuild()
        self.message("Answers cleared — the original PDF is untouched")

    def _refresh_annotations(self) -> None:
        entries: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        for op in self.undo.ops:
            if op.kind == "annot":
                page = self.op_page(op)
                if page is None:
                    continue
                entry = {
                    "id": op.id,
                    "page": page,
                    "subtype": op.data.get("subtype", "Note"),
                    "text": op.data.get("content", ""),
                }
                entries.append(entry)
                by_id[op.id] = entry
            elif op.kind == "delete_annot":
                target = str(op.data.get("target", ""))
                if target in by_id:
                    entries.remove(by_id.pop(target))
            elif op.kind == "modify_annot":
                target = str(op.data.get("target", ""))
                entry = by_id.get(target)
                if entry is not None:
                    entry["subtype"] = op.data.get("subtype", entry["subtype"])
                    entry["text"] = op.data.get("content", entry["text"])
        for op in self.active_write_ops():
            text = " ".join(str(line.get("text", "")) for line in op.data.get("lines", [])).strip()
            if text:
                page = self.op_page(op)
                entries.append(
                    {
                        "id": op.id,
                        "page": page if page is not None else 0,
                        "subtype": "Writing",
                        "text": text,
                    }
                )
        for page_idx in sorted(self.native_annots):
            for item in self.native_annots[page_idx]:
                kind = str(item.get("type") or "")
                content = str(item.get("content") or "").strip()
                if not content and kind not in {"Text", "FreeText"}:
                    continue
                entries.append(
                    {
                        "id": f"native:{page_idx}:{item.get('xref')}",
                        "page": page_idx,
                        "subtype": f"{kind} (PDF)" if kind else "PDF note",
                        "text": content,
                    }
                )
        self.sidebar.set_annotations(entries)

    def native_annotation_at(self, page: int, x: float, y: float) -> dict[str, Any] | None:
        for item in reversed(self.native_annots.get(page, [])):
            rect = item.get("rect")
            if not rect or len(rect) < 4:
                continue
            pad = 6.0 if item.get("type") == "Text" else 3.0
            if rect[0] - pad <= x <= rect[2] + pad and rect[1] - pad <= y <= rect[3] + pad:
                return item
        return None

    def delete_annotation(self, op_id: str) -> None:
        if self.get_write_op(op_id) is not None:
            self.delete_write_op(op_id)
            return
        for op in self.undo.ops:
            if op.id == op_id and op.kind == "annot":
                page = self.op_page(op)
                if page is None:
                    return
                self.push_op(annot_delete_op(page, op_id))
                return

    def _active_annotation_map(self) -> dict[str, dict[str, Any]]:
        current: dict[str, dict[str, Any]] = {}
        for op in self.undo.ops:
            if op.kind == "annot":
                page = self.op_page(op)
                if page is None:
                    continue
                current[op.id] = {"id": op.id, "page": page,
                                  "subtype": op.data.get("subtype", "Note"),
                                  "data": dict(op.data)}
            elif op.kind == "delete_annot":
                current.pop(str(op.data.get("target", "")), None)
            elif op.kind == "modify_annot":
                target = str(op.data.get("target", ""))
                if target in current:
                    merged = dict(current[target]["data"])
                    merged.update({k: v for k, v in op.data.items() if k != "target"})
                    current[target]["data"] = merged
                    current[target]["subtype"] = merged.get("subtype",
                                                             current[target]["subtype"])
        return current

    def annotation_at(self, page: int, x: float, y: float) -> dict[str, Any] | None:
        for entry in reversed(list(self._active_annotation_map().values())):
            if entry["page"] != page:
                continue
            data = entry["data"]
            subtype = entry["subtype"]
            hit = False
            if subtype in {"Highlight", "Underline", "StrikeOut", "Squiggly"}:
                for quad in data.get("quads", []):
                    if quad[0] - 3 <= x <= quad[2] + 3 and quad[1] - 3 <= y <= quad[3] + 3:
                        hit = True
                        break
            elif subtype == "Ink":
                for stroke in data.get("strokes", []):
                    if len(stroke) == 1:
                        px, py = float(stroke[0][0]), float(stroke[0][1])
                        if ((x - px) ** 2 + (y - py) ** 2) ** 0.5 < 7:
                            hit = True
                            break
                    for i in range(len(stroke) - 1):
                        x1, y1 = float(stroke[i][0]), float(stroke[i][1])
                        x2, y2 = float(stroke[i + 1][0]), float(stroke[i + 1][1])
                        dx, dy = x2 - x1, y2 - y1
                        len_sq = dx * dx + dy * dy
                        if len_sq < 1e-6:
                            dist = ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
                        else:
                            t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / len_sq))
                            dist = ((x - (x1 + t * dx)) ** 2 + (y - (y1 + t * dy)) ** 2) ** 0.5
                        if dist < 7:
                            hit = True
                            break
                    if hit:
                        break
            elif subtype == "Line":
                p1 = data.get("p1", [0, 0])
                p2 = data.get("p2", [0, 0])
                dx, dy = float(p2[0]) - float(p1[0]), float(p2[1]) - float(p1[1])
                len_sq = dx * dx + dy * dy
                if len_sq < 1e-6:
                    distance = ((x - float(p1[0])) ** 2 + (y - float(p1[1])) ** 2) ** 0.5
                else:
                    # Clamp projection onto the finite segment [p1, p2].
                    t = max(0.0, min(1.0, ((x - float(p1[0])) * dx + (y - float(p1[1])) * dy) / len_sq))
                    proj_x = float(p1[0]) + t * dx
                    proj_y = float(p1[1]) + t * dy
                    distance = ((x - proj_x) ** 2 + (y - proj_y) ** 2) ** 0.5
                if distance < 7:
                    hit = True
            elif subtype == "Text":
                point = data.get("point", [0, 0])
                if abs(point[0] - x) < 16 and abs(point[1] - y) < 16:
                    hit = True
            elif subtype in {"Rect", "Ellipse"} and not data.get("fill"):
                rect = data.get("rect")
                if rect and rect[0] - 8 <= x <= rect[2] + 8 and rect[1] - 8 <= y <= rect[3] + 8:
                    if subtype == "Rect":
                        near_v = min(abs(x - rect[0]), abs(x - rect[2])) <= 8
                        near_h = min(abs(y - rect[1]), abs(y - rect[3])) <= 8
                        hit = near_v or near_h
                    else:
                        cx = (rect[0] + rect[2]) * 0.5
                        cy = (rect[1] + rect[3]) * 0.5
                        rx = max(1.0, (rect[2] - rect[0]) * 0.5)
                        ry = max(1.0, (rect[3] - rect[1]) * 0.5)
                        norm = (((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2) ** 0.5
                        tol = 8.0 / max(1.0, min(rx, ry))
                        hit = abs(norm - 1.0) <= tol
            else:
                rect = data.get("rect")
                if rect and rect[0] - 3 <= x <= rect[2] + 3 and rect[1] - 3 <= y <= rect[3] + 3:
                    hit = True
            if hit:
                return entry
        return None

    def move_annotation(self, entry: dict[str, Any], dx: float, dy: float) -> None:
        data = dict(entry["data"])
        for key in ("p1", "p2", "point"):
            if key in data:
                data[key] = [data[key][0] + dx, data[key][1] + dy]
        if "rect" in data:
            data["rect"] = [data["rect"][0] + dx, data["rect"][1] + dy,
                            data["rect"][2] + dx, data["rect"][3] + dy]
        if "quads" in data:
            data["quads"] = [[q[0] + dx, q[1] + dy, q[2] + dx, q[3] + dy]
                             for q in data["quads"]]
        if "strokes" in data:
            data["strokes"] = [[[px + dx, py + dy] for px, py in stroke]
                               for stroke in data["strokes"]]
        subtype = entry["subtype"]
        payload = {k: v for k, v in data.items() if k != "subtype"}
        self.push_op(annot_modify_op(entry["page"], entry["id"], subtype=subtype, **payload))
        self.message("Annotation moved")

    def edit_annotation_text(self, op_id: str) -> None:
        entry = self._active_annotation_map().get(op_id)
        if entry is None:
            return
        data = dict(entry["data"])
        old_text = str(data.get("content", ""))
        text, ok = QInputDialog.getMultiLineText(self, "Edit note", "Text:", old_text)
        if not ok or text == old_text:
            return
        data["content"] = text
        payload = {k: v for k, v in data.items() if k != "subtype"}
        self.push_op(annot_modify_op(entry["page"], op_id, subtype=entry["subtype"], **payload))
        self.message("Note updated")

    def recolor_annotation(self, op_id: str) -> None:
        from PyQt6.QtWidgets import QColorDialog

        if self.get_write_op(op_id) is not None:
            color = QColorDialog.getColor(parent=self)
            if color.isValid():
                self.restyle_write_op(op_id, color_hex=color.name())
            return
        entry = self._active_annotation_map().get(op_id)
        if entry is None:
            return
        color = QColorDialog.getColor(parent=self)
        if not color.isValid():
            return
        data = dict(entry["data"])
        data["color"] = [color.red(), color.green(), color.blue()]
        payload = {k: v for k, v in data.items() if k != "subtype"}
        self.push_op(annot_modify_op(entry["page"], op_id, subtype=entry["subtype"], **payload))
        self.message("Annotation recolored")

    def session_data(self) -> SessionData:
        return SessionData(
            ops=list(self.undo.ops),
            bookmarks=list(self.bookmarks),
            marks=dict(self.marks),
            source_sha256=self.sha,
        )

    def save_session(self) -> None:
        try:
            store.save_sidecar(self.path, self.session_data())
        except OSError as exc:
            self.message(f"Could not save sidecar: {exc}")

    def _autosave(self) -> None:
        if not self.dirty or not self.opened_ok:
            return
        try:
            store.save_recovery(self.sha, self.session_data())
        except OSError:
            pass

    def save_document(self) -> None:
        if not self.opened_ok:
            return
        if self.is_typing() and hasattr(self.tool, "_commit"):
            self.tool._commit()
        self.save_session()
        self.worker.submit(
            "save", doc_id=self.doc_id, path=str(self.path),
            ops=[op.to_dict() for op in self.undo.ops], flatten=True,
        )
        self.settings.save()

    def save_copy(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save a copy", str(self.path.with_stem(self.path.stem + "-copy")), "PDF (*.pdf)")
        if path:
            if self.is_typing() and hasattr(self.tool, "_commit"):
                self.tool._commit()
            self.worker.submit(
                "save", doc_id=self.doc_id, path=path,
                ops=[op.to_dict() for op in self.undo.ops], flatten=True, is_copy=True,
            )

    def print_document(self) -> None:
        if not self.opened_ok or self.page_count <= 0:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setFromTo(1, self.page_count)
        dialog = QPrintDialog(printer, self)
        dialog.setMinMax(1, self.page_count)
        dialog.setWindowTitle("Print document")
        if dialog.exec() != QPrintDialog.DialogCode.Accepted:
            return
        self.print_to_printer(printer)

    def print_to_printer(self, printer: QPrinter) -> None:
        self._print_printer = printer
        self._print_painter = QPainter(printer)
        self._print_started = False
        first, last = 0, max(0, self.page_count - 1)
        if printer.printRange() == QPrinter.PrintRange.PageRange:
            first = max(0, printer.fromPage() - 1)
            last = min(self.page_count - 1, printer.toPage() - 1)
        elif printer.printRange() == QPrinter.PrintRange.CurrentPage:
            first = last = max(0, min(self.view.current_page, self.page_count - 1))
        dpi = max(150, min(300, int(printer.resolution() or 240)))
        self.worker.submit(
            "print_pages",
            doc_id=self.doc_id,
            dpi=dpi,
            from_page=first,
            to_page=last,
        )

    def export_png(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Export pages as PNG")
        if directory:
            self.worker.submit("export_png", doc_id=self.doc_id, directory=directory, stem=self.path.stem)

    def export_answers(self) -> None:
        if self.is_typing() and hasattr(self.tool, "_commit"):
            self.tool._commit()
        path, _ = QFileDialog.getSaveFileName(self, "Export answers only", str(self.path.with_stem(self.path.stem + "-answers")), "PDF (*.pdf)")
        if path:
            self.worker.submit("export_answers", doc_id=self.doc_id, path=path,
                               ops=[op.to_dict() for op in self.undo.ops])

    # -- bookmarks -------------------------------------------------------
    def add_bookmark(self) -> None:
        if not self.opened_ok:
            return
        page = self.view.current_page
        title, ok = QInputDialog.getText(self, "Add bookmark", "Title:",
                                         text=f"Page {page + 1}")
        if ok and title.strip():
            self.bookmarks.append({"page": page, "title": title.strip()})
            self.bookmarks.sort(key=lambda b: int(b.get("page", 0)))
            self.sidebar.set_bookmarks(self.bookmarks)
            self.dirty = True

    def remove_bookmark(self, row: int) -> None:
        if 0 <= row < len(self.bookmarks):
            self.bookmarks.pop(row)
            self.sidebar.set_bookmarks(self.bookmarks)
            self.dirty = True

    # -- misc actions ----------------------------------------------------
    def _link_clicked(self, target: str) -> None:
        if target.startswith(("http://", "https://", "mailto:", "ftp://")):
            QDesktopServices.openUrl(QUrl(target))
            return
        if target.startswith("named:"):
            self.message(f"Named destination: {target[6:]}")
            return
        candidate = Path(target)
        if not candidate.is_absolute():
            candidate = self.path.parent / candidate
        if candidate.exists():
            mime, _ = mimetypes.guess_type(str(candidate))
            if mime == "application/pdf":
                self.main.open_path(candidate)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(candidate)))

    def message(self, text: str) -> None:
        self.main.flash(text)

    def is_typing(self) -> bool:
        return bool(
            self.tool is not None
            and self.tool_name in {"write", "edit"}
            and getattr(self.tool, "active", False)
        )

    def status_text(self) -> str:
        page = self.view.current_page + 1 if self.page_count else 0
        zoom = int(round(self.view.zoom * 100))
        font = Path(self.settings.handwriting_font).stem if self.settings.handwriting_font else "Caveat"
        return f"Page {page}/{self.page_count}   {zoom}%   {self.view.mode}   {self.tool_name}   {font}"

    def live_word_count_text(self) -> str:
        if self.is_typing() and hasattr(self.tool, "word_char_counts"):
            words, chars = self.tool.word_char_counts()
            return f"{words} w · {chars} ch"
        if self.selected_write_id:
            op = self.get_write_op(self.selected_write_id)
            if op is not None:
                text = " ".join(str(ln.get("text", "")) for ln in (op.data.get("lines") or []))
                return f"{len(text.split())} w · {len(text)} ch"
        sel = self.view.selected_text()
        if sel:
            return f"Sel: {len(sel.split())} w · {len(sel)} ch"
        return ""

    def word_count_summary(self) -> dict[str, int]:
        written_ops = self.active_write_ops()
        written_text = " ".join(
            str(ln.get("text", ""))
            for op in written_ops
            for ln in (op.data.get("lines") or [])
        )
        if self.is_typing() and hasattr(self.tool, "text") and self.tool.text:
            written_text = f"{written_text} {self.tool.text}".strip()
        pdf_words = sum(len(words) for words in self.view.words.values())
        return {
            "pages": self.page_count,
            "written_blocks": len(written_ops) + (1 if self.is_typing() and getattr(self.tool, "text", "") else 0),
            "written_words": len(written_text.split()),
            "written_chars": len(written_text),
            "cached_pdf_words": pdf_words,
        }

    def toggle_timer(self) -> None:
        if self.timer_overlay is None:
            from .timer_overlay import TimerOverlay

            self.timer_overlay = TimerOverlay(self.settings.timer_minutes, self.view.viewport())
            self.timer_overlay.minutes_changed.connect(self._timer_minutes)
            self.timer_overlay.finished.connect(lambda: self.message("Exam timer finished"))
            self.timer_overlay.start()
        self.timer_overlay.setVisible(not self.timer_overlay.isVisible())
        if self.timer_overlay.isVisible():
            self._place_timer()
            self.timer_overlay.raise_()

    def _timer_minutes(self, minutes: int) -> None:
        self.settings.timer_minutes = int(minutes)
        self.settings.save()

    def set_chrome_insets(self, top: int, bottom: int) -> None:
        top = max(0, int(top))
        bottom = max(0, int(bottom))
        self._chrome_top = top
        self._chrome_bottom = bottom
        if self.sidebar.layout() is not None:
            self.sidebar.layout().setContentsMargins(0, top, 0, bottom)
        self.view.set_chrome_insets(top, bottom)
        self._place_find_bar()
        self._place_timer()

    def _on_splitter_moved(self) -> None:
        self._place_find_bar()
        self.view.view_changed.emit()

    def _place_find_bar(self) -> None:
        if not self.find_bar.isVisible():
            return
        left = self.view.mapTo(self, QPoint(0, 0)).x() + 14 if self.view.isVisible() else 14
        avail_w = max(240, min(460, self.width() - left - 24))
        hint_h = max(38, self.find_bar.sizeHint().height())
        self.find_bar.setGeometry(left, self._chrome_top + 10, avail_w, hint_h)
        self.find_bar.raise_()

    def _place_timer(self) -> None:
        if self.timer_overlay is None:
            return
        parent = self.view.viewport()
        self.timer_overlay.move(
            max(8, parent.width() - self.timer_overlay.width() - 18),
            max(14, self._chrome_top + 12),
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_find_bar()
        self._place_timer()

    def toggle_sidebar(self) -> None:
        self.sidebar.setVisible(not self.sidebar.isVisible())
        self.settings.sidebar_visible = self.sidebar.isVisible()
        self._place_find_bar()
        self.view.view_changed.emit()

    def retry_password(self, password: str) -> None:
        self.begin_open(password)

    def shutdown(self) -> None:
        if self.is_typing() and hasattr(self.tool, "_commit"):
            self.tool._commit()
        if self._print_painter is not None:
            try:
                self._print_painter.end()
            except Exception:
                pass
            self._print_painter = None
            self._print_printer = None
        self._thumb_timer.stop()
        self._autosave_timer.stop()
        if self.opened_ok:
            self.settings.remember_position(str(self.path), self.view.current_page,
                                            self.view.zoom, self.view.mode)
        if self.dirty:
            self.save_session()
        self.worker.submit("close_document", doc_id=self.doc_id)
