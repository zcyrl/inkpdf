"""One open PDF: viewer, sidebar, session, tools and editing actions."""

from __future__ import annotations

import mimetypes
from collections import deque
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QRectF, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QImage, QPainter
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (QFileDialog, QInputDialog, QMenu, QMessageBox,
                             QSplitter, QVBoxLayout, QWidget)

from . import pdf_thread
from .find_bar import FindBar
from .session import store
from .session.ops import (Operation, annot_delete_op, annot_modify_op,
                          annot_op, edit_op, form_op, rewrite_op, write_op)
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
        self._print_painter: QPainter | None = None
        self._print_printer: QPrinter | None = None
        self._print_started = False
        self.answers_visible = bool(settings.show_answers)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.find_bar = FindBar(self)
        layout.addWidget(self.find_bar)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.sidebar = Sidebar(self.splitter)
        self.sidebar.setMinimumWidth(180)
        self.sidebar.setMaximumWidth(360)
        self.view = PdfView(settings, TileCache(settings.cache_mb * 1024 * 1024), self.splitter)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.view)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([240, 1100])
        layout.addWidget(self.splitter, 1)
        self.sidebar.setVisible(settings.sidebar_visible)

        self.tool = SelectTool(self.view, self)
        self.view.set_tool(self.tool)
        self.tool_name = "select"
        self._connect()

    # -- wiring ----------------------------------------------------------
    def _connect(self) -> None:
        self.view.render_requested.connect(self._request_render)
        self.view.page_changed.connect(self._page_changed)
        self.view.zoom_changed.connect(self._zoom_changed)
        self.view.link_clicked.connect(self._link_clicked)
        self.sidebar.page_requested.connect(self.jump_to_page)
        self.sidebar.thumbnail_needed.connect(self._queue_thumbnail)
        self.sidebar.bookmark_add_requested.connect(self.add_bookmark)
        self.sidebar.bookmark_remove_requested.connect(self.remove_bookmark)
        self.sidebar.search_hit_activated.connect(self.goto_search_index)
        self.sidebar.annotation_delete_requested.connect(self.delete_annotation)
        self.sidebar.annotation_recolor_requested.connect(self.recolor_annotation)
        self.sidebar.question_activated.connect(self.jump_to_page)
        self.sidebar.currentChanged.connect(self._sidebar_tab_changed)
        self.find_bar.search_requested.connect(self.start_search)
        self.find_bar.next_requested.connect(self.next_search_hit)
        self.find_bar.previous_requested.connect(self.previous_search_hit)
        self.find_bar.closed.connect(self._search_closed)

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

            def initial_view() -> None:
                if self.settings.default_zoom == "fit-page":
                    self.view.fit_page()
                elif self.settings.default_zoom == "actual":
                    self.view.set_zoom(1.0)
                else:
                    self.view.fit_width()
                self.view.go_to_page(0)

                def settle_fit() -> None:
                    if self.view.fit_mode == "width":
                        self.view.fit_width()
                    elif self.view.fit_mode == "page":
                        self.view.fit_page()

                QTimer.singleShot(650, settle_fit)

            QTimer.singleShot(180, initial_view)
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

    def _on_rendered(self, payload: dict[str, Any]) -> None:
        self.view.on_render(
            int(payload["page"]),
            payload["image"],
            float(payload["scale"]),
            str(payload.get("quality", "sharp")),
            int(payload.get("token", 0)),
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
        entries = list(payload.get("entries") or [])
        self.questions_loaded = True
        self.sidebar.set_questions(entries)
        self.message(f"Found {len(entries)} answer blocks")

    def scan_questions(self) -> None:
        if not self.opened_ok or self.questions_loaded:
            return
        self.message("Scanning answer blocks…")
        self.worker.submit("detect_questions", doc_id=self.doc_id)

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
        self._refresh_annotations()
        self.view.invalidate_page(page)
        self.ensure_page_data(page, force=True)
        self.status_changed.emit()

    def _on_rebuilt(self, payload: dict[str, Any]) -> None:
        self.view.invalidate_all()
        self._words_requested.clear()
        self.lines_cache.clear()
        self.text_lines_cache.clear()
        for page in self.view.visible_page_indices():
            self.ensure_page_data(page)
        self._refresh_annotations()
        self.status_changed.emit()

    def _on_saved(self, payload: dict[str, Any]) -> None:
        store.clear_recovery(self.sha)
        self.dirty = False
        self.saved.emit(self)
        self.message(f"Saved {Path(payload['path']).name}")

    def _on_export_done(self, payload: dict[str, Any]) -> None:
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
        if self.is_typing() and hasattr(self.tool, "_commit"):
            self.tool._commit()
        self.sidebar.select_thumb(page)
        for index in (page - 1, page, page + 1):
            if 0 <= index < self.page_count:
                self.ensure_page_data(index)
                self._queue_thumbnail(index)
        self._queue_thumbnail(page)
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
        if page not in self._words_requested:
            self._words_requested.add(page)
            self.worker.submit("words", doc_id=self.doc_id, page=page)
        if page not in self._links_requested:
            self._links_requested.add(page)
            self.worker.submit("links", doc_id=self.doc_id, page=page)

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
        token = self._next_token()

        def got(fields: list[dict[str, Any]]) -> None:
            from .forms import FormFillerDialog

            dialog = FormFillerDialog(fields, self)
            if dialog.exec() == dialog.DialogCode.Accepted and fields:
                self.push_op(form_op(self.view.current_page, dialog.values()))
                self.message("Form fields updated")

        self._form_callbacks[token] = got
        self.worker.submit(
            "form_fields", doc_id=self.doc_id, page=self.view.current_page, token=token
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
        for _ in range(6):
            if not self._thumb_queue:
                self._thumb_timer.stop()
                return
            page = self._thumb_queue.popleft()
            self.worker.submit("thumbnail", doc_id=self.doc_id, page=page, width=150)

    # -- search ----------------------------------------------------------
    def start_search(self, query: str, case_sensitive: bool, whole_word: bool) -> None:
        self._search_token += 1
        token = self._search_token
        self.search = SearchState(query=query, case_sensitive=case_sensitive, whole_word=whole_word)
        self.sidebar.clear_search()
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
        self.jump_to_page(hit.page)
        self.ensure_page_data(hit.page)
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
        text = self.view.selected_text()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.message("Copied")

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
        menu.addAction("Add bookmark", self.add_bookmark)
        menu.addAction("Copy page image", self.copy_page_image)
        menu.addAction("Search page", self._search_page)
        menu.addSeparator()
        if point is not None:
            menu.addAction("Add note here", lambda: self.add_note_at(page, point.x(), point.y()))
        menu.addAction("Select all text", self._select_all)
        menu.addAction("Toggle debug overlay", self.main.toggle_debug)
        menu.exec(global_pos)

    def _search_page(self) -> None:
        page = self.view.current_page
        item = self.view.pages[page] if self.view.pages else None
        if item is not None:
            self.find_bar.open(str(page + 1))

    def _select_all(self) -> None:
        page = self.view.current_page
        words = self.view.words.get(page, [])
        if words:
            self.view.apply_selection(page, list(range(len(words))))

    # -- tools -----------------------------------------------------------
    def set_tool_name(self, name: str) -> None:
        from .tools import (draw, edit_text, eyedropper, highlight, note, shapes,
                            snapshot, write)

        mapping = {
            "select": SelectTool,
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
            "snapshot": snapshot.SnapshotTool,
            "freetext": note.FreeTextTool,
            "stamp": note.StampTool,
        }
        factory = mapping.get(name)
        if factory is None:
            return
        self.tool = factory(self.view, self)
        self.view.set_tool(self.tool)
        self.tool_name = name
        self.status_changed.emit()

    # -- undo / saving ---------------------------------------------------
    def push_op(self, op: Operation) -> None:
        self.undo.push(op)
        self.dirty = True
        if op.kind == "rewrite":
            self._rebuild()
        else:
            self.worker.submit("apply_op", doc_id=self.doc_id, op=op.to_dict())
            self._refresh_annotations()
            if not self.answers_visible and op.kind == "write":
                self._rebuild()
        self.status_changed.emit()

    def undo_action(self) -> None:
        if self.undo.undo() is not None:
            self.dirty = True
            self._rebuild()

    def redo_action(self) -> None:
        if self.undo.redo() is not None:
            self.dirty = True
            self._rebuild()

    def _visible_ops(self) -> list[Operation]:
        if self.answers_visible:
            return list(self.undo.ops)
        return [op for op in self.undo.ops if op.kind not in {"write", "rewrite"}]

    def find_write_target(self, page: int, x: float, y: float) -> dict[str, Any] | None:
        from PyQt6.QtGui import QFont, QFontMetricsF

        from . import fonts_ui

        current: list[Operation] = []
        for op in self.undo.ops:
            if op.kind == "write":
                current.append(op)
            elif op.kind == "rewrite":
                target = str(op.data.get("target", ""))
                current = [item for item in current if item.id != target]
                current.append(op)
        for op in reversed(current):
            if op.page != page:
                continue
            data = op.data
            family = str(data.get("fontname") or "Caveat")
            try:
                family = fonts_ui.register_font(str(data.get("fontfile")))
            except Exception:
                pass
            font = QFont(family)
            font.setPixelSize(100)
            metrics = QFontMetricsF(font)
            for line in data.get("lines", []):
                size = float(line.get("size", 12))
                width = metrics.horizontalAdvance(str(line.get("text", ""))) * size / 100.0
                x0 = float(line.get("x", 0))
                base = float(line.get("y", 0))
                if x0 - 4 <= x <= x0 + width + 4 and base - size * 1.05 <= y <= base + size * 0.35:
                    return {"id": op.id, "page": op.page, "data": data, "line": line}
        return None

    def _rebuild(self) -> None:
        self.worker.submit(
            "rebuild",
            doc_id=self.doc_id,
            ops=[op.to_dict() for op in self._visible_ops()],
        )
        self.status_changed.emit()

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
                entry = {
                    "id": op.id,
                    "page": op.page,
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
        self.sidebar.set_annotations(entries)

    def delete_annotation(self, op_id: str) -> None:
        for op in self.undo.ops:
            if op.id == op_id and op.kind == "annot":
                self.push_op(annot_delete_op(op.page, op_id))
                return

    def _active_annotation_map(self) -> dict[str, dict[str, Any]]:
        current: dict[str, dict[str, Any]] = {}
        for op in self.undo.ops:
            if op.kind == "annot":
                current[op.id] = {"id": op.id, "page": op.page,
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
                    for px, py in stroke:
                        if abs(px - x) < 6 and abs(py - y) < 6:
                            hit = True
                            break
                    if hit:
                        break
            elif subtype == "Line":
                p1 = data.get("p1", [0, 0])
                p2 = data.get("p2", [0, 0])
                dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                length = max(1.0, (dx * dx + dy * dy) ** 0.5)
                distance = abs(dy * (x - p1[0]) - dx * (y - p1[1])) / length
                if distance < 7:
                    hit = True
            elif subtype == "Text":
                point = data.get("point", [0, 0])
                if abs(point[0] - x) < 16 and abs(point[1] - y) < 16:
                    hit = True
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

    def recolor_annotation(self, op_id: str) -> None:
        entry = self._active_annotation_map().get(op_id)
        if entry is None:
            return
        from PyQt6.QtWidgets import QColorDialog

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
            ops=[op.to_dict() for op in self.undo.ops],
        )
        self.settings.save()

    def save_copy(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save a copy", str(self.path.with_stem(self.path.stem + "-copy")), "PDF (*.pdf)")
        if path:
            if self.is_typing() and hasattr(self.tool, "_commit"):
                self.tool._commit()
            self.save_session()
            self.worker.submit(
                "save", doc_id=self.doc_id, path=path,
                ops=[op.to_dict() for op in self.undo.ops],
            )

    def print_document(self) -> None:
        if not self.opened_ok:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle("Print document")
        if dialog.exec() != QPrintDialog.DialogCode.Accepted:
            return
        self.print_to_printer(printer)

    def print_to_printer(self, printer: QPrinter) -> None:
        self._print_printer = printer
        self._print_painter = QPainter(printer)
        self._print_started = False
        self.worker.submit("print_pages", doc_id=self.doc_id, dpi=150)

    def export_png(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Export pages as PNG")
        if directory:
            self.worker.submit("export_png", doc_id=self.doc_id, directory=directory, stem=self.path.stem)

    def export_answers(self) -> None:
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

    def _place_timer(self) -> None:
        if self.timer_overlay is None:
            return
        parent = self.view.viewport()
        self.timer_overlay.move(max(8, parent.width() - self.timer_overlay.width() - 18), 14)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_timer()

    def toggle_sidebar(self) -> None:
        self.sidebar.setVisible(not self.sidebar.isVisible())
        self.settings.sidebar_visible = self.sidebar.isVisible()

    def retry_password(self, password: str) -> None:
        self.begin_open(password)

    def shutdown(self) -> None:
        if self.is_typing() and hasattr(self.tool, "_commit"):
            self.tool._commit()
        self._thumb_timer.stop()
        self._autosave_timer.stop()
        if self.opened_ok:
            self.settings.remember_position(str(self.path), self.view.current_page,
                                            self.view.zoom, self.view.mode)
        if self.dirty:
            self.save_session()
        self.worker.submit("close_document", doc_id=self.doc_id)
