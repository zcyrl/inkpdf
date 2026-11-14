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

    def page(self, index: int) -> pymupdf.Page:
        return self.doc[index]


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
    width, height, stride = pix.width, pix.height, pix.stride
    raw = np.frombuffer(pix.samples, dtype=np.uint8)
    if stride < width * 3:
        return QImage(pix.samples, width, height, stride, QImage.Format.Format_RGB888).copy()
    rgb = raw.reshape(height, stride)[:, : width * 3].reshape(height, width, 3)
    if color_mode == "invert":
        rgb = 255 - rgb
    elif color_mode == "sepia":
        sepia = np.array(
            [[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]],
            dtype=np.float32,
        )
        rgb = np.clip(rgb.astype(np.float32) @ sepia.T, 0, 255).astype(np.uint8)
    return QImage(rgb.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888).copy()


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
        if kind == "search" and doc_id:
            self._search_token[doc_id] = token
        self._queue.put((self._priority(kind), next(self._seq), kind, payload))
        return token

    @staticmethod
    def _priority(kind: str) -> int:
        # Lower is more urgent.  Interactive results must never wait behind
        # a backlog of thumbnail or study-scan jobs.
        if kind in {"words", "links", "open_document", "close_document",
                    "apply_op", "rebuild", "save", "ocr_page", "pick_style",
                    "background", "sample_pixel", "form_fields", "set_form"}:
            return 0
        if kind in {"render", "snapshot", "export_answers"}:
            return 1
        if kind in {"search", "export_png", "print_pages"}:
            return 2
        if kind == "thumbnail":
            return 8
        if kind == "detect_questions":
            return 9
        return 3

    def stop(self) -> None:
        self._stop = True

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
        total = max(1.0, scale * max(0.25, dpr))
        if page.rect.width * page.rect.height * total * total > MAX_PIXELS:
            total = max(0.25, (MAX_PIXELS / (page.rect.width * page.rect.height)) ** 0.5)
        matrix = pymupdf.Matrix(total, total)
        clip_rect = pymupdf.Rect(clip) if clip else None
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
        pages = [
            PageGeom(page.rect.width, page.rect.height, page.rotation)
            for page in doc
        ]
        toc = doc.get_toc(simple=True) or []
        state = DocState(doc_id, Path(payload.get("path", path)), path, base_bytes,
                         password, doc, pages, toc=toc, encrypted=was_encrypted)
        self._docs[doc_id] = state
        warnings: list[str] = []
        for raw in _effective_ops(list(payload.get("ops", []))):
            try:
                pdf_ops.apply_operation(doc, raw, state.annot_map)
            except Exception as exc:
                warnings.append(f"Could not restore edit: {exc}")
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
        state = self._docs.pop(str(payload["doc_id"]), None)
        if state is not None:
            try:
                state.doc.close()
            except Exception:
                pass

    def _render(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        quality = str(payload.get("quality", "sharp"))
        if quality != "low" and int(payload.get("gen", 0)) < self._gen.get(state.doc_id, 0):
            return
        page = state.page(int(payload["page"]))
        image = self._render_image(
            page,
            float(payload.get("scale", 1.0)),
            float(payload.get("dpr", 1.0)),
            str(payload.get("color_mode", "normal")),
            payload.get("clip"),
        )
        self.result.emit(
            "rendered",
            {
                "doc_id": state.doc_id,
                "page": int(payload["page"]),
                "image": image,
                "scale": float(payload.get("scale", 1.0)),
                "quality": quality,
                "token": int(payload["token"]),
                "gen": int(payload.get("gen", 0)),
                "clip": payload.get("clip"),
                "color_mode": str(payload.get("color_mode", "normal")),
            },
        )

    def _thumbnail(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
        width = float(payload.get("width", 160))
        scale = width / max(1.0, page.rect.width)
        image = self._render_image(page, scale, 1.0, "normal")
        self.result.emit(
            "thumbnail",
            {
                "doc_id": state.doc_id,
                "page": int(payload["page"]),
                "image": image,
                "token": int(payload["token"]),
            },
        )

    def _words(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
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
                "page": int(payload["page"]),
                "words": words,
                "token": int(payload["token"]),
            },
        )

    def _links(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
        links: list[dict[str, Any]] = []
        for link in page.get_links():
            item = dict(link)
            if "from" in link and link["from"] is not None:
                item["rect"] = _normalized_rect(page, pymupdf.Rect(link["from"]))
            link["from"] = None
            item.pop("from", None)
            links.append(
                {
                    "kind": int(link.get("kind", 0)),
                    "rect": item.get("rect"),
                    "page": link.get("page"),
                    "uri": link.get("uri"),
                    "file": link.get("file"),
                    "name": link.get("name"),
                }
            )
        self.result.emit(
            "links",
            {"doc_id": state.doc_id, "page": int(payload["page"]), "links": links},
        )

    def _annots(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
        items: list[dict[str, Any]] = []
        for annot in page.annots() or []:
            rect = _normalized_rect(page, annot.rect)
            items.append(
                {
                    "xref": annot.xref,
                    "type": annot.type[1] if annot.type else "Unknown",
                    "rect": list(rect),
                    "content": annot.info.get("content", ""),
                    "color": list(annot.colors.get("stroke") or (1, 0.8, 0)),
                }
            )
        self.result.emit(
            "annots",
            {"doc_id": state.doc_id, "page": int(payload["page"]), "annots": items},
        )

    def _search(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        token = int(payload["token"])
        query = str(payload.get("query", ""))
        if not query:
            self.result.emit("search_done", {"doc_id": state.doc_id, "token": token, "count": 0})
            return
        flags = 0 if payload.get("case_sensitive") else re.IGNORECASE
        pattern = re.escape(query)
        if payload.get("whole_word"):
            pattern = rf"(?<!\w){pattern}(?!\w)"
        regex = re.compile(pattern, flags)
        total = 0
        for index in range(state.doc.page_count):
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
        self.result.emit(
            "search_done",
            {"doc_id": state.doc_id, "token": token, "count": total},
        )

    def _analyze_lines(self, state: DocState, index: int) -> list[Any]:
        from .analysis import lines as lines_module

        page = state.page(index)
        lines = lines_module.detect_answer_lines(page, index)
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
        lines = self._analyze_lines(state, index)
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
        entries: list[dict[str, Any]] = []
        counter = 0
        for index in range(state.doc.page_count):
            try:
                _lines, blocks = lines_module.detect_answer_blocks(state.page(index), index)
            except Exception:
                blocks = []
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
        self.result.emit(
            "questions",
            {"doc_id": state.doc_id, "entries": entries, "token": int(payload["token"])},
        )

    def _text_lines(self, payload: dict[str, Any]) -> None:
        from .analysis import text_style

        state = self._state(payload)
        index = int(payload["page"])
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
        page = state.page(int(payload["page"]))
        color = background.background_color(page, tuple(payload["bbox"]))
        self.result.emit(
            "background",
            {"doc_id": state.doc_id, "page": int(payload["page"]), "color": list(color),
             "token": int(payload["token"])},
        )

    def _pick_style(self, payload: dict[str, Any]) -> None:
        from dataclasses import asdict

        from .analysis import background, fonts, text_style

        state = self._state(payload)
        page = state.page(int(payload["page"]))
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
        page = state.page(int(payload["page"]))
        color = background.sample_pixel(page, float(payload["x"]), float(payload["y"]))
        self.result.emit(
            "sampled_pixel",
            {"doc_id": state.doc_id, "color": list(color), "token": int(payload["token"])},
        )

    def _snapshot(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
        scale = float(payload.get("scale", 2.0))
        image = self._render_image(page, scale, 1.0, "normal")
        x0, y0, x1, y1 = [float(v) for v in payload["rect"]]
        left = max(0, int(x0 * scale))
        top = max(0, int(y0 * scale))
        right = min(image.width(), int(x1 * scale))
        bottom = min(image.height(), int(y1 * scale))
        if right > left and bottom > top:
            image = image.copy(left, top, right - left, bottom - top)
        self.result.emit(
            "snapshot_ready",
            {"doc_id": state.doc_id, "image": image, "token": int(payload["token"])},
        )

    def _apply_op(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        op = payload["op"]
        pdf_ops.apply_operation(state.doc, op, state.annot_map)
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
        for raw in _effective_ops(list(payload.get("ops", []))):
            try:
                pdf_ops.apply_operation(doc, raw, state.annot_map)
            except Exception as exc:
                warnings.append(str(exc))
        old = state.doc
        state.doc = doc
        try:
            old.close()
        except Exception:
            pass
        self.result.emit(
            "rebuilt",
            {"doc_id": state.doc_id, "ops": len(payload.get("ops", [])), "warnings": warnings},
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
        self.result.emit("saved", {"doc_id": state.doc_id, "path": str(target)})

    def _print_pages(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        dpi = float(payload.get("dpi", 150))
        for index in range(state.doc.page_count):
            page = state.page(index)
            image = self._render_image(page, dpi / 72.0, 1.0, "normal")
            self.result.emit(
                "print_page",
                {
                    "doc_id": state.doc_id,
                    "index": index,
                    "last": index == state.doc.page_count - 1,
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
        write_ops = [op for op in _effective_ops(list(payload.get("ops", [])))
                     if op.get("kind") in {"write", "rewrite"}]
        pdf_ops.write_answer_text(out, write_ops)
        target = Path(payload["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        out.save(target, garbage=3, deflate=True)
        out.close()
        self.result.emit("export_done", {"doc_id": state.doc_id, "path": str(target)})

    def _ocr_page(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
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
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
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
            {"doc_id": state.doc_id, "page": int(payload["page"]),
             "words": len(items), "items": items},
        )

    def _form_fields(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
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
            {"doc_id": state.doc_id, "page": int(payload["page"]), "fields": fields,
             "token": int(payload["token"])},
        )

    def _set_form(self, payload: dict[str, Any]) -> None:
        state = self._state(payload)
        page = state.page(int(payload["page"]))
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
            {"doc_id": state.doc_id, "page": int(payload["page"]), "changed": changed},
        )
