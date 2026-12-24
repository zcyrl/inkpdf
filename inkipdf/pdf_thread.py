"""The one and only owner of PyMuPDF documents.

A single QThread consumes jobs from a queue.  The GUI never opens a
``pymupdf.Document``; it sends jobs and receives plain data or QImages through
the ``result`` signal.
"""

from __future__ import annotations

import itertools
import queue
import re
import shutil
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pymupdf
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

from . import pdf_ops

# Rendering above this many pixels wastes memory; pages are cached and scaled.
MAX_PIXELS = 28_000_000


@dataclass
class PageGeom:
    width: float
    height: float
    rotation: int


@dataclass
class DocState:
    doc_id: str
    path: Path
    base_path: Path
    base_bytes: bytes
    password: str
    doc: pymupdf.Document
    pages: list[PageGeom]
    annot_map: dict[str, list[int]] = field(default_factory=dict)
    toc: list[list[Any]] = field(default_factory=list)
    encrypted: bool = False
    base_page_count: int = 0
    grid_pages: dict[int, str] = field(default_factory=dict)
    # Answer lines are detected on a pristine copy of the base PDF, so the
    # user's own writing can never hide (or fake) a line, and results can be
    # cached forever.  Only valid while no page was inserted/deleted/rotated.
    structural: bool = False
    analysis_doc: pymupdf.Document | None = None
    line_cache: dict[int, tuple[list[Any], list[Any]]] = field(default_factory=dict)

    def page(self, index: int) -> pymupdf.Page:
        return self.doc[index]

    def analysis_page(self, index: int) -> pymupdf.Page | None:
        if self.structural:
            return None
        if self.analysis_doc is None:
            try:
                doc = pymupdf.open(stream=self.base_bytes, filetype="pdf")
                if doc.needs_pass and self.password:
                    doc.authenticate(self.password)
            except Exception:
                return None
            if doc.page_count != self.doc.page_count:
                doc.close()
                return None
            self.analysis_doc = doc
        return self.analysis_doc[index]

    def note_ops(self, ops: list[dict[str, Any]]) -> None:
        self.structural = any(str(op.get("kind", "")).startswith("page_") for op in ops)

    def close(self) -> None:
        for document in (self.doc, self.analysis_doc):
            if document is None:
                continue
            try:
                document.close()
            except Exception:
                pass


def _normalized_rect(page: pymupdf.Page, rect: pymupdf.Rect) -> tuple[float, float, float, float]:
    if page.rotation:
        rect = (rect * page.rotation_matrix).normalize()
    return (rect.x0, rect.y0, rect.x1, rect.y1)


def _normalized_point(page: pymupdf.Page, point: pymupdf.Point) -> tuple[float, float]:
    if page.rotation:
        point = point * page.rotation_matrix
    return (point.x, point.y)


def _effective_ops(ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    replaced = {
        str(op.get("data", {}).get("target", ""))
        for op in ops
        if op.get("kind") == "rewrite"
    }
    return [op for op in ops if str(op.get("id", "")) not in replaced]


def _qimage(pix: pymupdf.Pixmap, color_mode: str) -> QImage:
    """Convert a pixmap straight into the raster engine's native RGB32.

    RGB888 images are converted again on *every* paint, which made scrolling
    and caret blinking expensive at high zoom.  Converting once here, on the
    worker thread, keeps the GUI thread's repaints cheap.
    """
    width, height, stride = pix.width, pix.height, pix.stride
    if color_mode == "sepia" and stride >= width * 3:
        raw = np.frombuffer(pix.samples_mv, dtype=np.uint8)
        rgb = raw.reshape(height, stride)[:, : width * 3].reshape(height, width, 3)
        sepia = np.array(
            [[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]],
            dtype=np.float32,
        )
        out = np.ascontiguousarray(np.clip(rgb.astype(np.float32) @ sepia.T, 0, 255).astype(np.uint8))
        image = QImage(out.data, width, height, width * 3, QImage.Format.Format_RGB888)
        return image.convertToFormat(QImage.Format.Format_RGB32)
    image = QImage(pix.samples_mv, width, height, stride, QImage.Format.Format_RGB888)
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    if color_mode == "invert":
        image.invertPixels()
    return image


class PdfWorker(QThread):
    result = pyqtSignal(str, object)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._queue: queue.PriorityQueue[tuple[int, int, str, dict[str, Any]]] = queue.PriorityQueue()
        self._seq = itertools.count()
        self._stop = False
        self._docs: dict[str, DocState] = {}
        self._gen: dict[str, int] = {}
        self._search_token: dict[str, int] = {}
        # Pages each document needs right now (visible +- prefetch).  The GUI
        # swaps the whole frozenset atomically; renders for pages that have
        # scrolled away are dropped instead of blocking the queue.
        self._wanted: dict[str, frozenset[int]] = {}
        self._question_token: dict[str, int] = {}
        self._outline_token: dict[str, int] = {}
        self._handlers: dict[str, Callable[[dict[str, Any]], None]] = {
            "open_document": self._open_document,
            "close_document": self._close_document,
            "render": self._render,
            "thumbnail": self._thumbnail,
            "words": self._words,
            "links": self._links,
            "annots": self._annots,
            "search": self._search,
            "detect_lines": self._detect_lines,
            "detect_questions": self._detect_questions,
            "detect_outline": self._detect_outline,
            "text_lines": self._text_lines,
            "background": self._background,
            "pick_style": self._pick_style,
            "sample_pixel": self._sample_pixel,
            "snapshot": self._snapshot,
            "apply_op": self._apply_op,
            "rebuild": self._rebuild,
            "save": self._save,
            "export_png": self._export_png,
            "print_pages": self._print_pages,
            "export_answers": self._export_answers,
            "ocr_page": self._ocr_page,
            "form_fields": self._form_fields,
            "set_form": self._set_form,
        }

    # -- public API (called from the GUI thread) -------------------------
    def submit(self, kind: str, **payload: Any) -> int:
        token = int(payload.get("token", time.monotonic_ns() & 0x7FFFFFFF))
        payload["token"] = token
        doc_id = str(payload.get("doc_id", ""))
        if kind == "render" and doc_id:
            self._gen[doc_id] = max(self._gen.get(doc_id, 0), int(payload.get("gen", 0)))
        if kind == "search" and doc_id and "start_page" not in payload:
            self._search_token[doc_id] = token
        if kind == "detect_questions" and doc_id and "start_page" not in payload:
            self._question_token[doc_id] = token
        if kind == "detect_outline" and doc_id and "start_page" not in payload:
            self._outline_token[doc_id] = token
        prio = payload.get("priority_hint")
        priority = int(prio) if prio is not None else self._priority(kind)
        self._queue.put((priority, next(self._seq), kind, payload))
        return token

    def set_wanted(self, doc_id: str, pages: set[int]) -> None:
        self._wanted[doc_id] = frozenset(pages)

    @staticmethod
    def _priority(kind: str) -> int:
        # Lower is more urgent.  Interactive results must never wait behind
        # a backlog of thumbnail or study-scan jobs.
        if kind == "quit":
            return -1
        if kind in {"words", "links", "open_document", "close_document",
                    "apply_op", "rebuild", "save", "ocr_page", "pick_style",
                    "background", "sample_pixel", "form_fields", "set_form"}:
            return 0
        if kind in {"render", "snapshot", "export_answers"}:
            return 1
        if kind in {"detect_lines", "text_lines"}:
            return 2
        if kind in {"search", "export_png", "print_pages"}:
            return 4
        if kind == "thumbnail":
            return 8
        if kind == "detect_outline":
            return 6
        if kind == "detect_questions":
            return 9
        return 3

    def stop(self) -> None:
        self._stop = True
        self._queue.put((-1, next(self._seq), "quit", {}))

    def run(self) -> None:
        while not self._stop:
            try:
                _priority, _seq, kind, payload = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == "quit":
                break
            handler = self._handlers.get(kind)
            if handler is None:
                continue
            try:
                handler(payload)
            except Exception as exc:  # keep the worker alive, report the job
                self.result.emit(
                    "job_error",
                    {
                        "doc_id": payload.get("doc_id", ""),
                        "job": kind,
                        "structural": bool(payload.get("structural")),
                        "message": str(exc),
                        "traceback": traceback.format_exc(),
                    },
                )
        for state in self._docs.values():
            try:
                state.doc.close()
            except Exception:
                pass
        self._docs.clear()

    # -- helpers ---------------------------------------------------------
    def _state(self, payload: dict[str, Any]) -> DocState:
        doc_id = str(payload["doc_id"])
        state = self._docs.get(doc_id)
        if state is None:
            raise KeyError(f"document {doc_id} is not open")
        return state

    def _render_image(
        self,
        page: pymupdf.Page,
        scale: float,
        dpr: float,
        color_mode: str,
        clip: tuple[float, float, float, float] | None = None,
    ) -> QImage:
        total = max(0.15, scale * max(0.25, dpr))
        clip_rect = (pymupdf.Rect(clip) & page.rect) if clip else None
        if clip_rect is not None and (clip_rect.is_empty or clip_rect.width < 1.0 or clip_rect.height < 1.0):
            clip_rect = None
        area_rect = clip_rect if clip_rect is not None else page.rect
        area = max(1.0, area_rect.width * area_rect.height)
        if area * total * total > MAX_PIXELS:
            total = max(0.15, (MAX_PIXELS / area) ** 0.5)
        matrix = pymupdf.Matrix(total, total)
        pix = page.get_pixmap(matrix=matrix, clip=clip_rect, alpha=False, colorspace=pymupdf.csRGB)
        return _qimage(pix, color_mode)

    def _open_document(self, payload: dict[str, Any]) -> None:
        doc_id = str(payload["doc_id"])
        path = Path(payload["base_path"])
        password = str(payload.get("password", "") or "")
        started = time.perf_counter()
        try:
            base_bytes = path.read_bytes()
            doc = pymupdf.open(stream=base_bytes, filetype="pdf")
        except Exception as exc:
            self.result.emit(
                "open_error",
                {"doc_id": doc_id, "needs_password": False,
                 "message": f"Not a readable PDF: {exc}"},
            )
            return
        was_encrypted = bool(doc.is_encrypted)
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                doc.close()
                self.result.emit(
                    "open_error",
                    {
                        "doc_id": doc_id,
                        "needs_password": True,
                        "message": "This PDF is password protected.",
                    },
                )
                return
        from .analysis import outline

        base_page_count = doc.page_count
        pages = [
            PageGeom(page.rect.width, page.rect.height, page.rotation)
            for page in doc
        ]
        state = DocState(doc_id, Path(payload.get("path", path)), path, base_bytes,
                         password, doc, pages, encrypted=was_encrypted)
        state.base_page_count = base_page_count
        self._docs[doc_id] = state
        warnings: list[str] = []
        ops = _effective_ops(list(payload.get("ops", [])))
        for raw in ops:
            try:
                pdf_ops.apply_operation(doc, raw, state.annot_map)
            except Exception as exc:
                warnings.append(f"Could not restore edit: {exc}")
        # Page operations change geometry, so pages are measured after replay.
        if any(str(op.get("kind", "")).startswith("page_") for op in ops):
            pdf_ops.sanitize_toc(doc)
        state.pages = [
            PageGeom(page.rect.width, page.rect.height, page.rotation)
            for page in doc
        ]
        state.toc = outline.extract_embedded_toc(doc)
        state.grid_pages = pdf_ops.grid_page_map(ops, base_page_count)
        state.note_ops(ops)
        pages = state.pages
        toc = state.toc
        self.result.emit(
            "open_done",
            {
                "doc_id": doc_id,
                "pages": [{"width": p.width, "height": p.height, "rotation": p.rotation} for p in pages],
                "page_count": len(pages),
                "meta": dict(doc.metadata or {}),
                "toc": toc,
                "encrypted": bool(doc.is_encrypted),
                "warnings": warnings,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            },
        )

    def _close_document(self, payload: dict[str, Any]) -> None:
        doc_id = str(payload["doc_id"])
        state = self._docs.pop(doc_id, None)
        self._wanted.pop(doc_id, None)
        self._outline_token.pop(doc_id, None)
        self._question_token.pop(doc_id, None)
        if state is not None:
            state.close()

    def _render(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        quality = str(payload.get("quality", "sharp"))
        if int(payload.get("gen", 0)) < self._gen.get(state.doc_id, 0):
            return
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            return
        wanted = self._wanted.get(state.doc_id)
        if wanted is not None and page_index not in wanted:
            self.result.emit("render_dropped", {
                "doc_id": state.doc_id, "page": page_index,
                "quality": "tile" if payload.get("clip") else quality,
                "scale": float(payload.get("scale", 1.0))})
            return
        page = state.page(page_index)
        dpr = float(payload.get("dpr", 1.0))
        clip = payload.get("clip")
        clip_tuple = tuple(float(v) for v in clip) if clip else None
        image = self._render_image(
            page,
            float(payload.get("scale", 1.0)),
            dpr,
            str(payload.get("color_mode", "normal")),
            clip_tuple,
        )
        # Re-check generation after rendering so we don't emit already-stale bitmaps.
        if int(payload.get("gen", 0)) < self._gen.get(state.doc_id, 0):
            return
        self.result.emit(
            "rendered",
            {
                "doc_id": state.doc_id,
                "page": page_index,
                "image": image,
                "scale": float(payload.get("scale", 1.0)),
                "dpr": dpr,
                "quality": quality,
                "token": int(payload["token"]),
                "gen": int(payload.get("gen", 0)),
                "clip": list(clip_tuple) if clip_tuple else None,
                "color_mode": str(payload.get("color_mode", "normal")),
            },
        )

    def _thumbnail(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            return
        page = state.page(page_index)
        width = float(payload.get("width", 160))
        dpr = max(1.0, min(2.0, float(payload.get("dpr", 1.0))))
        scale = width / max(1.0, page.rect.width)
        image = self._render_image(page, scale, dpr, "normal")
        self.result.emit(
            "thumbnail",
            {
                "doc_id": state.doc_id,
                "page": page_index,
                "image": image,
                "token": int(payload["token"]),
            },
        )

    def _words(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            return
        page = state.page(page_index)
        words = []
        for item in page.get_text("words"):
            x0, y0, x1, y1 = _normalized_rect(page, pymupdf.Rect(item[:4]))
            words.append(
                {
                    "x0": x0,
                    "y0": y0,
                    "x1": x1,
                    "y1": y1,
                    "text": item[4],
                    "block": item[5],
                    "line": item[6],
                    "word": item[7],
                }
            )
        self.result.emit(
            "words",
            {
                "doc_id": state.doc_id,
                "page": page_index,
                "words": words,
                "token": int(payload["token"]),
            },
        )

    def _links(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            return
        page = state.page(page_index)
        links: list[dict[str, Any]] = []
        for link in page.get_links():
            rect = None
            raw_from = link.get("from")
            if raw_from is not None:
                # PyMuPDF page.get_links() already returns rects in display space.
                r = pymupdf.Rect(raw_from).normalize()
                rect = (float(r.x0), float(r.y0), float(r.x1), float(r.y1))
            target_page = link.get("page")
            target_to = None
            if target_page is None and link.get("name"):
                try:
                    resolved = state.doc.resolve_link(link)
                    if resolved and resolved.get("page", -1) >= 0:
                        target_page = int(resolved["page"])
                        if resolved.get("to") is not None:
                            pt = pymupdf.Point(resolved["to"])
                            target_to = (float(pt.x), float(pt.y))
                except Exception:
                    pass
            elif link.get("to") is not None:
                try:
                    pt = pymupdf.Point(link["to"])
                    target_to = (float(pt.x), float(pt.y))
                except Exception:
                    pass
            links.append(
                {
                    "kind": int(link.get("kind", 0)),
                    "rect": rect,
                    "page": target_page,
                    "to": target_to,
                    "uri": link.get("uri"),
                    "file": link.get("file"),
                    "name": link.get("name"),
                }
            )
        self.result.emit(
            "links",
            {"doc_id": state.doc_id, "page": page_index, "links": links},
        )

    def _annots(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            return
        page = state.page(page_index)
        owned_xrefs = {
            xref for xrefs in state.annot_map.values() for xref in xrefs
        }
        items: list[dict[str, Any]] = []
        for annot in page.annots() or []:
            if annot.xref in owned_xrefs:
                continue
            rect = _normalized_rect(page, annot.rect)
            info = annot.info or {}
            items.append(
                {
                    "xref": annot.xref,
                    "type": annot.type[1] if annot.type else "Unknown",
                    "rect": list(rect),
                    "content": str(info.get("content") or ""),
                    "title": str(info.get("title") or ""),
                    "color": list(annot.colors.get("stroke") or (1, 0.8, 0)),
                }
            )
        self.result.emit(
            "annots",
            {"doc_id": state.doc_id, "page": page_index, "annots": items},
        )

    def _search(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        token = int(payload["token"])
        if self._search_token.get(state.doc_id) != token:
            return
        query = str(payload.get("query", ""))
        if not query:
            self.result.emit("search_done", {"doc_id": state.doc_id, "token": token, "count": 0})
            return
        flags = 0 if payload.get("case_sensitive") else re.IGNORECASE
        pattern = re.escape(query)
        if payload.get("whole_word"):
            pattern = rf"(?<!\w){pattern}(?!\w)"
        regex = re.compile(pattern, flags)
        start_page = int(payload.get("start_page", 0))
        total = int(payload.get("total", 0))
        batch_end = min(state.doc.page_count, start_page + 8)
        for index in range(start_page, batch_end):
            if self._search_token.get(state.doc_id) != token:
                return
            page = state.page(index)
            hits: list[dict[str, Any]] = []
            try:
                words = page.get_text("words")
            except Exception:
                words = []
            lines: dict[tuple[int, int], list[Any]] = {}
            for word in words:
                lines.setdefault((word[5], word[6]), []).append(word)
            for words_in_line in lines.values():
                text = " ".join(str(w[4]) for w in words_in_line)
                starts: list[int] = []
                cursor = 0
                for w in words_in_line:
                    starts.append(cursor)
                    cursor += len(str(w[4])) + 1
                for match in regex.finditer(text):
                    boxes = []
                    for pos, word in zip(starts, words_in_line):
                        end = pos + len(str(word[4]))
                        if pos < match.end() and end > match.start():
                            boxes.append(pymupdf.Rect(word[:4]))
                    if not boxes:
                        continue
                    union = boxes[0]
                    for box in boxes[1:]:
                        union |= box
                    rect = _normalized_rect(page, union)
                    hits.append(
                        {
                            "page": index,
                            "rect": list(rect),
                            "snippet": text[max(0, match.start() - 40) : match.end() + 40],
                        }
                    )
            total += len(hits)
            if hits:
                self.result.emit(
                    "search_page",
                    {
                        "doc_id": state.doc_id,
                        "token": token,
                        "page": index,
                        "hits": hits,
                        "count": total,
                    },
                )
        if batch_end < state.doc.page_count:
            if self._search_token.get(state.doc_id) != token:
                return
            self._queue.put((
                self._priority("search"),
                next(self._seq),
                "search",
                {
                    **payload,
                    "start_page": batch_end,
                    "total": total,
                },
            ))
            return
        self.result.emit(
            "search_done",
            {"doc_id": state.doc_id, "token": token, "count": total},
        )

    def _analyze_blocks(self, state: DocState, index: int) -> tuple[list[Any], list[Any]]:
        """Detect (lines, blocks), on the pristine base page whenever possible."""
        from .analysis import lines as lines_module

        pristine = state.analysis_page(index)
        if pristine is not None and index in state.line_cache:
            return state.line_cache[index]
        page = pristine if pristine is not None else state.page(index)
        try:
            result = lines_module.detect_answer_blocks(page, index)
        except Exception:
            result = ([], [])
        if pristine is not None:
            state.line_cache[index] = result
        return result

    def _analyze_lines(self, state: DocState, index: int) -> list[Any]:
        page = state.page(index)
        lines = self._analyze_blocks(state, index)[0]
        if page.rotation:
            converted = []
            for line in lines:
                p1 = pymupdf.Point(line.x0, line.y) * page.rotation_matrix
                p2 = pymupdf.Point(line.x1, line.y) * page.rotation_matrix
                converted.append(
                    type(line)(
                        line.page,
                        min(p1.x, p2.x),
                        max(p1.x, p2.x),
                        (p1.y + p2.y) / 2,
                        line.block_id,
                        line.pitch,
                    )
                )
            return converted
        return lines

    def _detect_lines(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        index = int(payload["page"])
        if not (0 <= index < state.doc.page_count):
            return
        # Dense generated stationery (squared/dotted/graph/staff) is not a set
        # of answer lines; writing on those pages stays free-form.  Lined grid
        # pages deliberately keep their rules so handwriting snaps to them.
        pattern = state.grid_pages.get(index)
        lines = [] if pattern in {"squared", "dotted", "graph", "staff"} else self._analyze_lines(state, index)
        self.result.emit(
            "lines",
            {
                "doc_id": state.doc_id,
                "page": index,
                "lines": [
                    {
                        "page": line.page,
                        "x0": line.x0,
                        "x1": line.x1,
                        "y": line.y,
                        "block_id": line.block_id,
                        "pitch": line.pitch,
                    }
                    for line in lines
                ],
                "token": int(payload["token"]),
            },
        )

    def _detect_questions(self, payload: dict[str, Any]) -> None:
        from .analysis import lines as lines_module

        state = self._state(payload)
        token = int(payload["token"])
        if self._question_token.get(state.doc_id) != token:
            return
        entries: list[dict[str, Any]] = list(payload.get("entries") or [])
        counter = int(payload.get("counter", 0))
        start_page = int(payload.get("start_page", 0))
        batch_end = min(state.doc.page_count, start_page + 4)
        for index in range(start_page, batch_end):
            if self._question_token.get(state.doc_id) != token:
                return
            if index in state.grid_pages:
                continue
            _lines, blocks = self._analyze_blocks(state, index)
            for block in sorted(blocks, key=lambda item: min(line.y for line in item.lines)):
                counter += 1
                entries.append(
                    {
                        "label": f"Q{counter}  ·  page {index + 1}  ·  {len(block.lines)} lines",
                        "page": index,
                        "block_id": block.block_id,
                        "pitch": block.pitch,
                    }
                )
        if batch_end < state.doc.page_count:
            if self._question_token.get(state.doc_id) != token:
                return
            self._queue.put((
                self._priority("detect_questions"),
                next(self._seq),
                "detect_questions",
                {
                    **payload,
                    "start_page": batch_end,
                    "entries": entries,
                    "counter": counter,
                },
            ))
            return
        self.result.emit(
            "questions",
            {"doc_id": state.doc_id, "entries": entries, "token": token},
        )

    def _detect_outline(self, payload: dict[str, Any]) -> None:
        from .analysis import outline

        doc_id = str(payload.get("doc_id", ""))
        state = self._docs.get(doc_id)
        if state is None:
            return
        token = int(payload["token"])
        if self._outline_token.get(doc_id) != token:
            return
        if state.doc.page_count <= 0:
            self.result.emit(
                "outline",
                {"doc_id": state.doc_id, "toc": [], "source": "none", "token": token},
            )
            return

        start_page = int(payload.get("start_page", 0))
        scan_state = payload.get("scan_state")
        if start_page == 0 and scan_state is None:
            link_toc = outline.extract_link_toc(state.doc)
            if link_toc:
                state.toc = link_toc
                self.result.emit(
                    "outline",
                    {"doc_id": state.doc_id, "toc": link_toc, "source": "links", "token": token},
                )
                return
            scan_state = outline.HeadingScanState(page_count=state.doc.page_count)

        batch_end = min(state.doc.page_count, start_page + 20)
        for index in range(start_page, batch_end):
            if self._outline_token.get(doc_id) != token:
                return
            outline.scan_headings_page(state.page(index), index, scan_state)

        if batch_end < state.doc.page_count:
            if self._outline_token.get(doc_id) != token:
                return
            prio = payload.get("priority_hint")
            priority = int(prio) if prio is not None else self._priority("detect_outline")
            self._queue.put((
                priority,
                next(self._seq),
                "detect_outline",
                {
                    **payload,
                    "start_page": batch_end,
                    "scan_state": scan_state,
                },
            ))
            return

        toc = outline.finalize_heading_toc(scan_state)
        state.toc = toc
        self.result.emit(
            "outline",
            {
                "doc_id": state.doc_id,
                "toc": toc,
                "source": "headings" if toc else "none",
                "token": token,
            },
        )

    def _text_lines(self, payload: dict[str, Any]) -> None:
        from .analysis import text_style

        state = self._state(payload)
        index = int(payload["page"])
        if not (0 <= index < state.doc.page_count):
            return
        page = state.page(index)
        lines = text_style.extract_text_lines(page)
        result = []
        for line in lines:
            result.append(
                {
                    "text": line.text,
                    "bbox": list(line.bbox),
                    "block_no": line.block_no,
                    "line_no": line.line_no,
                    "direction": list(line.direction),
                    "spans": [
                        {
                            "text": span.text,
                            "font": span.font,
                            "size": span.size,
                            "color": list(span.color),
                            "flags": span.flags,
                            "origin": list(span.origin),
                            "bbox": list(span.bbox),
                            "ascender": span.ascender,
                            "descender": span.descender,
                            "char_spacing": span.char_spacing,
                            "italic": span.italic,
                            "bold": span.bold,
                            "mono": span.mono,
                            "serif": span.serif,
                        }
                        for span in line.spans
                    ],
                }
            )
        self.result.emit(
            "text_lines",
            {"doc_id": state.doc_id, "page": index, "lines": result, "token": int(payload["token"])},
        )

    def _background(self, payload: dict[str, Any]) -> None:
        from .analysis import background

        state = self._state(payload)
        index = int(payload["page"])
        if not (0 <= index < state.doc.page_count):
            return
        page = state.page(index)
        color = background.background_color(page, tuple(payload["bbox"]))
        self.result.emit(
            "background",
            {"doc_id": state.doc_id, "page": index, "color": list(color),
             "token": int(payload["token"])},
        )

    def _pick_style(self, payload: dict[str, Any]) -> None:
        from dataclasses import asdict

        from .analysis import background, fonts, text_style

        state = self._state(payload)
        index = int(payload["page"])
        if not (0 <= index < state.doc.page_count):
            return
        page = state.page(index)
        lines = text_style.extract_text_lines(page)
        style = text_style.style_at(lines, float(payload["x"]), float(payload["y"]))
        if style is None:
            self.result.emit("picked_style", {"doc_id": state.doc_id, "found": False,
                                              "token": int(payload["token"])})
            return
        line = text_style.line_at(lines, float(payload["x"]), float(payload["y"]))
        resolved = fonts.resolve_style_font(state.doc, page, style)
        bg = background.background_color(page, style.bbox)
        data = {
            "doc_id": state.doc_id,
            "found": True,
            "token": int(payload["token"]),
            "style": {key: value for key, value in asdict(style).items()},
            "font": asdict(resolved),
            "background": list(bg),
            "line": None,
        }
        if line is not None:
            data["line"] = {
                "text": line.text,
                "bbox": list(line.bbox),
                "spans": [asdict(span) for span in line.spans],
                "block_no": line.block_no,
                "line_no": line.line_no,
            }
        self.result.emit("picked_style", data)

    def _sample_pixel(self, payload: dict[str, Any]) -> None:
        from .analysis import background

        state = self._state(payload)
        index = int(payload["page"])
        if not (0 <= index < state.doc.page_count):
            return
        page = state.page(index)
        color = background.sample_pixel(page, float(payload["x"]), float(payload["y"]))
        self.result.emit(
            "sampled_pixel",
            {"doc_id": state.doc_id, "color": list(color), "token": int(payload["token"])},
        )

    def _snapshot(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        index = int(payload["page"])
        if not (0 <= index < state.doc.page_count):
            return
        page = state.page(index)
        scale = float(payload.get("scale", 2.0))
        x0, y0, x1, y1 = [float(v) for v in payload["rect"]]
        image = self._render_image(page, scale, 1.0, "normal", clip=(x0, y0, x1, y1))
        self.result.emit(
            "snapshot_ready",
            {"doc_id": state.doc_id, "image": image, "token": int(payload["token"])},
        )

    def _apply_op(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        op = payload["op"]
        pdf_ops.apply_operation(state.doc, op, state.annot_map)
        if str(op.get("kind", "")).startswith("page_"):
            state.structural = True
        self.result.emit(
            "op_applied",
            {"doc_id": state.doc_id, "op_id": op["id"], "page": int(op["page"]),
             "kind": op.get("kind")},
        )

    def _rebuild(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        doc = pymupdf.open(stream=state.base_bytes, filetype="pdf")
        if doc.needs_pass and state.password:
            doc.authenticate(state.password)
        state.annot_map.clear()
        warnings: list[str] = []
        ops = _effective_ops(list(payload.get("ops", [])))
        from .analysis import outline

        for raw in ops:
            try:
                pdf_ops.apply_operation(doc, raw, state.annot_map)
            except Exception as exc:
                warnings.append(str(exc))
        if any(str(op.get("kind", "")).startswith("page_") for op in ops):
            pdf_ops.sanitize_toc(doc)
        state.pages = [
            PageGeom(page.rect.width, page.rect.height, page.rotation)
            for page in doc
        ]
        self._outline_token.pop(state.doc_id, None)
        state.toc = outline.extract_embedded_toc(doc)
        state.grid_pages = pdf_ops.grid_page_map(ops, state.base_page_count)
        state.note_ops(ops)
        old = state.doc
        state.doc = doc
        try:
            old.close()
        except Exception:
            pass
        self.result.emit(
            "rebuilt",
            {
                "doc_id": state.doc_id,
                "ops": len(payload.get("ops", [])),
                "warnings": warnings,
                "pages": [
                    {"width": p.width, "height": p.height, "rotation": p.rotation}
                    for p in state.pages
                ],
                "page_count": len(state.pages),
                "toc": state.toc,
                "structural": bool(payload.get("structural")),
                "affected_pages": payload.get("affected_pages"),
            },
        )

    def _save(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        target = Path(payload["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            backup = target.with_suffix(target.suffix + ".bak")
            if not backup.exists():
                shutil.copyfile(target, backup)
        ops = payload.get("ops")
        doc = state.doc
        temporary_doc = None
        if ops is not None:
            if state.encrypted and state.base_path.exists():
                temporary_doc = pymupdf.open(state.base_path)
                if temporary_doc.needs_pass and state.password:
                    temporary_doc.authenticate(state.password)
            else:
                temporary_doc = pymupdf.open(stream=state.base_bytes, filetype="pdf")
                if temporary_doc.needs_pass and state.password:
                    temporary_doc.authenticate(state.password)
            annot_map: dict[str, list[int]] = {}
            for raw in _effective_ops(list(ops)):
                try:
                    pdf_ops.apply_operation(temporary_doc, raw, annot_map)
                except Exception:
                    pass
            pdf_ops.sanitize_toc(temporary_doc)
            if payload.get("flatten"):
                # "Export flattened PDF" must not depend on the viewer showing
                # annotation layers: bake ink, notes and shapes into the page.
                try:
                    temporary_doc.bake(annots=True, widgets=False)
                except Exception:
                    pass
            doc = temporary_doc
        tmp = target.with_name(target.name + ".inkpdf-tmp")
        kwargs: dict[str, Any] = {"garbage": 3, "deflate": True}
        if state.encrypted:
            kwargs["encryption"] = pymupdf.PDF_ENCRYPT_KEEP
        try:
            doc.save(tmp, **kwargs)
            tmp.replace(target)
        finally:
            if temporary_doc is not None:
                temporary_doc.close()
        self.result.emit(
            "saved",
            {
                "doc_id": state.doc_id,
                "path": str(target),
                "is_copy": bool(payload.get("is_copy", False)),
            },
        )

    def _print_pages(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        dpi = float(payload.get("dpi", 240))
        first = max(0, int(payload.get("from_page", 0)))
        last = min(state.doc.page_count - 1, int(payload.get("to_page", state.doc.page_count - 1)))
        if last < first:
            self.result.emit("print_done", {"doc_id": state.doc_id})
            return
        for index in range(first, last + 1):
            page = state.page(index)
            image = self._render_image(page, dpi / 72.0, 1.0, "normal")
            self.result.emit(
                "print_page",
                {
                    "doc_id": state.doc_id,
                    "index": index,
                    "last": index == last,
                    "image": image,
                },
            )
        self.result.emit("print_done", {"doc_id": state.doc_id})

    def _export_png(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        out_dir = Path(payload["directory"])
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(payload.get("stem", "page")).stem
        for index in range(state.doc.page_count):
            page = state.page(index)
            image = self._render_image(page, float(payload.get("dpr", 2.0)), 1.0, "normal")
            image.save(str(out_dir / f"{stem}-{index + 1:04d}.png"), "PNG")
        self.result.emit("export_done", {"doc_id": state.doc_id, "directory": str(out_dir)})

    def _export_answers(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        out = pymupdf.open()
        for page in state.doc:
            out.new_page(width=page.rect.width, height=page.rect.height)
        all_ops = _effective_ops(list(payload.get("ops", [])))
        exported = pdf_ops.export_answers_to(out, all_ops)
        target = Path(payload["path"])
        if exported <= 0:
            out.close()
            self.result.emit(
                "export_done",
                {"doc_id": state.doc_id, "path": str(target), "empty": True},
            )
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        # Flatten ink/notes into the page so the answer copy looks the same in
        # viewers that hide annotations and when printed.
        try:
            out.bake(annots=True, widgets=False)
        except Exception:
            pass
        out.save(target, garbage=3, deflate=True)
        out.close()
        self.result.emit("export_done", {"doc_id": state.doc_id, "path": str(target)})

    def _ocr_page(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            return
        page = state.page(page_index)
        try:
            from PIL import Image
            import pytesseract
        except ImportError as exc:
            self.result.emit(
                "ocr_error",
                {"doc_id": state.doc_id, "message": f"OCR needs pytesseract/Pillow: {exc}"},
            )
            return
        pix = page.get_pixmap(dpi=300, alpha=False)
        pdf_ops._ensure_wrapped(page)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        try:
            data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        except Exception as exc:
            self.result.emit(
                "ocr_error",
                {"doc_id": state.doc_id, "message": f"OCR failed: {exc}"},
            )
            return
        scale = 72.0 / 300.0
        items: list[dict[str, Any]] = []
        for i, text in enumerate(data.get("text", [])):
            if not text.strip():
                continue
            x = data["left"][i] * scale
            y = data["top"][i] * scale
            w = data["width"][i] * scale
            h = data["height"][i] * scale
            fontsize = max(4.0, h * 0.8)
            try:
                page.insert_text(
                    (x, y + h * 0.8),
                    text,
                    fontsize=fontsize,
                    fontname="helv",
                    render_mode=3,
                )
                items.append({"text": text, "x": x, "y": y + h * 0.8, "size": fontsize})
            except Exception:
                pass
        self.result.emit(
            "ocr_done",
            {"doc_id": state.doc_id, "page": page_index,
             "words": len(items), "items": items},
        )

    def _form_fields(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            self.result.emit(
                "form_fields",
                {"doc_id": state.doc_id, "page": page_index, "fields": [],
                 "token": int(payload["token"])},
            )
            return
        page = state.page(page_index)
        fields = []
        for widget in page.widgets() or []:
            fields.append(
                {
                    "name": widget.field_name,
                    "type": widget.field_type_string,
                    "value": widget.field_value,
                    "rect": list(_normalized_rect(page, widget.rect)),
                    "choices": list(widget.choice_values or []),
                }
            )
        self.result.emit(
            "form_fields",
            {"doc_id": state.doc_id, "page": page_index, "fields": fields,
             "token": int(payload["token"])},
        )

    def _set_form(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page_index = int(payload["page"])
        if not (0 <= page_index < state.doc.page_count):
            return
        page = state.page(page_index)
        changes: dict[str, Any] = payload.get("values", {})
        changed = 0
        for widget in page.widgets() or []:
            if widget.field_name in changes:
                widget.field_value = changes[widget.field_name]
                try:
                    widget.update()
                    changed += 1
                except Exception:
                    pass
        self.result.emit(
            "form_set",
            {"doc_id": state.doc_id, "page": page_index, "changed": changed},
        )
