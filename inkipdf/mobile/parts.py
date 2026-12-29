"""The phone's page view, side panel, find bar and forms.

Each class offers what ``DocumentTab`` and the tools call on the desktop
widget of the same name, and turns it into events for the screen.  Kotlin owns
scrolling, zooming and painting; it reports back through ``MobileView.moved``.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QRectF, pyqtSignal
from PyQt6.QtWidgets import QWidget

from ..viewer.search import SearchState
from ..viewer.selection import Selection, build_words, words_in_rect
from . import fonts
from .loop import LOOP


class TileCache:
    """Kotlin keeps the rendered pages; there is nothing to cache here."""

    def __init__(self, max_bytes: int = 0) -> None:
        pass

    def invalidate_doc(self, doc_id: str) -> None:
        pass


def _boxes(rects: list[QRectF]) -> list[list[float]]:
    return [rect.box() for rect in rects]


class MobilePage:
    """What is drawn on top of one page.  Changes are sent once per task."""

    def __init__(self, view: "MobileView", index: int, width: float, height: float,
                 rotation: int) -> None:
        self.view = view
        self.index = index
        self.page_width, self.page_height, self.rotation = width, height, rotation
        self.image = None
        self.changes: dict[str, Any] = {}

    def _change(self, **values: Any) -> None:
        self.changes.update(values)
        self.view.changed_pages.add(self.index)

    @staticmethod
    def _drawable(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**line, "xs": fonts.edges(line["font_family"], line["text"], line["size"])}
                for line in lines]

    def set_preview(self, lines: Any = None, caret: Any = ..., strokes: Any = None,
                    shapes: Any = None, selections: Any = None) -> None:
        if lines is not None:
            self._change(lines=self._drawable(lines))
            if not lines and selections is None:
                selections = []
        if caret is not ...:
            self._change(caret=caret)
        if strokes is not None:
            self._change(strokes=[dict(stroke, points=list(stroke["points"])) for stroke in strokes])
        if shapes is not None:
            self._change(shapes=shapes)
        if selections is not None:
            self._change(selections=[[x, y, x + w, y + h] for x, y, w, h in selections])

    def set_caret(self, caret: Any) -> None:
        self._change(caret=caret)

    def set_commit_overlay(self, lines: list[dict[str, Any]]) -> None:
        self._change(committed=self._drawable(lines))

    def set_selection(self, rects: list[QRectF]) -> None:
        self._change(selected=_boxes(rects))

    def set_search(self, rects: list[QRectF], active: QRectF | None) -> None:
        self._change(hits=_boxes(rects), active_hit=active.box() if active is not None else None)

    def set_selected_write_rect(self, rect: Any) -> None:
        self._change(write_box=rect)


class MobileView(QWidget):
    page_changed = pyqtSignal(int)
    zoom_changed = pyqtSignal(float)
    render_requested = pyqtSignal()
    tile_render_requested = pyqtSignal()
    link_clicked = pyqtSignal(str)
    selection_changed = pyqtSignal()
    view_changed = pyqtSignal()
    wanted_changed = pyqtSignal(object)

    def __init__(self, settings: Any, cache: TileCache, parent: Any = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.cache = cache
        self.doc_id = ""
        self.tool: Any = None
        self.pages: list[MobilePage] = []
        self.page_sizes: list[tuple[float, float, int]] = []
        self.changed_pages: set[int] = set()
        self.words: dict[int, Any] = {}
        self.links: dict[int, Any] = {}
        self.detected_lines: dict[int, Any] = {}
        self.selection: Selection | None = None
        self.search = SearchState()
        self.mode = "continuous"
        self.zoom = 1.0
        self.fit_mode: str | None = "width"
        self.color_mode = ("invert" if settings.invert_colors
                           else "sepia" if settings.sepia else "normal")
        self.current_page = 0
        self._announce = False
        self.view_rotation = 0
        self.debug_overlay = False
        self.generation = 0
        self._visible: list[int] = []
        self._pending: dict[Any, Any] = {}
        self._tile_pending: dict[Any, Any] = {}

    def _do(self, action: str, **fields: Any) -> None:
        LOOP.send({"type": "view", "doc": self.doc_id, "do": action, **fields}, None)

    # -- pages -----------------------------------------------------------
    def _load(self, pages: list[dict[str, Any]]) -> None:
        self.page_sizes = [(float(p["width"]), float(p["height"]), int(p.get("rotation", 0)))
                           for p in pages]
        self.pages = [MobilePage(self, index, *size) for index, size in enumerate(self.page_sizes)]
        for cache in (self.words, self.links, self.detected_lines, self.changed_pages):
            cache.clear()
        self.selection = None
        self.search = SearchState()

    def set_document(self, doc_id: str, pages: list[dict[str, Any]]) -> None:
        self.doc_id = doc_id
        self._load(pages)
        self._announce = True
        self._do("pages", sizes=[size[:2] for size in self.page_sizes], keep=0)

    def replace_pages(self, pages: list[dict[str, Any]], keep_page: int | None = None) -> None:
        keep = self.current_page if keep_page is None else keep_page
        self._load(pages)
        self.current_page = max(0, min(keep, len(self.pages) - 1))
        self._do("pages", sizes=[size[:2] for size in self.page_sizes], keep=self.current_page)

    def flush(self) -> None:
        """Send every page overlay that changed during the last task."""
        for index in sorted(self.changed_pages):
            if index < len(self.pages):
                page = self.pages[index]
                changes, page.changes = page.changes, {}
                if changes:
                    LOOP.send({"type": "page", "doc": self.doc_id, "page": index, **changes}, None)
        self.changed_pages.clear()

    def invalidate_page(self, page: int) -> None:
        self.invalidate_pages([page])

    def invalidate_pages(self, pages: list[int]) -> None:
        self._do("invalidate", pages=list(pages))

    def invalidate_all(self) -> None:
        self._do("invalidate", pages=None)

    def _dpr(self) -> float:
        return 2.0      # phones have dense screens; used for thumbnails only

    def current_item(self) -> MobilePage | None:
        return self.pages[self.current_page] if self.current_page < len(self.pages) else None

    def visible_page_indices(self) -> list[int]:
        return [i for i in self._visible if i < len(self.pages)] or (
            [self.current_page] if self.pages else [])

    def moved(self, page: int, zoom: float, fit: str | None, visible: list[int]) -> None:
        """Kotlin scrolled or zoomed."""
        self._visible = visible
        near = {i + d for i in visible for d in (-1, 0, 1)}
        self.wanted_changed.emit({i for i in near if 0 <= i < len(self.pages)})
        self.fit_mode = fit
        if abs(zoom - self.zoom) > 1e-4:
            self.zoom = zoom
            self.zoom_changed.emit(zoom)
        if page != self.current_page and 0 <= page < len(self.pages):
            self.current_page = page
            self.page_changed.emit(page)

    # -- movement asked for by the logic ---------------------------------
    def set_mode(self, mode: str) -> None:
        if mode in {"continuous", "single", "two", "book"}:
            self.mode = mode
            self._do("mode", mode=mode)

    def set_zoom(self, zoom: float) -> None:
        self.zoom, self.fit_mode = max(0.25, min(8.0, float(zoom))), None
        self._do("zoom", zoom=self.zoom)
        self.zoom_changed.emit(self.zoom)

    def fit_width(self) -> None:
        self.fit_mode = "width"
        self._do("fit", mode="width")

    def fit_page(self) -> None:
        self.fit_mode = "page"
        self._do("fit", mode="page")

    def rotate_view(self, delta: int = 90) -> None:
        self.view_rotation = (self.view_rotation + delta) % 360
        self._do("rotate", degrees=self.view_rotation)

    def reset_view_rotation(self) -> None:
        self.rotate_view(-self.view_rotation)

    def set_color_mode(self, mode: str) -> None:
        self.color_mode = mode if mode in {"normal", "invert", "sepia"} else "normal"
        self._do("color", mode=self.color_mode)

    def go_to_page(self, index: int) -> None:
        if not self.pages:
            return
        index = max(0, min(int(index), len(self.pages) - 1))
        # The first page counts as a change: that is what loads its words.
        changed = index != self.current_page or self._announce
        self._announce = False
        self.current_page = index
        self._do("go", page=index)
        if changed:
            self.page_changed.emit(index)

    def scroll_to_rect(self, page: int, rect: QRectF) -> None:
        if 0 <= page < len(self.pages):
            self._do("show", page=page, rect=rect.box())

    def ensure_visible(self, page: int, rect: QRectF, margin: float = 28.0) -> None:
        if 0 <= page < len(self.pages):
            self._do("follow", page=page, rect=rect.box())

    def set_text_input(self, enabled: bool) -> None:
        self._do("keyboard", shown=bool(enabled))

    def text_input_moved(self) -> None:
        pass

    def setCursor(self, cursor: Any) -> None:
        pass

    # -- page data -------------------------------------------------------
    def set_words(self, page: int, raw: list[dict[str, Any]]) -> None:
        self.words[page] = build_words(page, raw)

    def set_links(self, page: int, links: list[dict[str, Any]]) -> None:
        self.links[page] = links

    def set_text_lines(self, page: int, lines: list[dict[str, Any]]) -> None:
        pass

    def set_detected_lines(self, page: int, lines: list[dict[str, Any]]) -> None:
        self.detected_lines[page] = lines
        if self.debug_overlay:
            self._debug(page)

    def set_debug_overlay(self, enabled: bool) -> None:
        self.debug_overlay = enabled
        for page in self.detected_lines:
            self._debug(page)

    def _debug(self, page: int) -> None:
        lines = self.detected_lines.get(page, []) if self.debug_overlay else []
        if page < len(self.pages):
            self.pages[page]._change(debug=[[ln["x0"], ln["x1"], ln["y"]] for ln in lines])

    def link_at(self, page: int, x: float, y: float) -> dict[str, Any] | None:
        for link in self.links.get(page, []):
            rect = link.get("rect")
            if rect and rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
                return link
        return None

    def activate_link(self, link: dict[str, Any]) -> None:
        if link.get("uri") or link.get("file"):
            self.link_clicked.emit(str(link.get("uri") or link.get("file")))
        elif link.get("page") is not None:
            page, to = int(link["page"]), link.get("to")
            if to and len(to) >= 2 and 0 <= page < len(self.pages):
                self.scroll_to_rect(page, QRectF(float(to[0]), float(to[1]), 1.0, 1.0))
            else:
                self.go_to_page(page)
        elif link.get("name"):
            self.link_clicked.emit(f"named:{link['name']}")

    # -- selection and search --------------------------------------------
    def clear_selection(self) -> None:
        if self.selection is not None:
            page = self.selection.page
            self.selection = None
            if page < len(self.pages):
                self.pages[page].set_selection([])
            self.selection_changed.emit()

    def apply_selection(self, page: int, indices: list[int]) -> None:
        words = self.words.get(page, [])
        indices = sorted(i for i in indices if 0 <= i < len(words))
        if not indices:
            self.clear_selection()
            return
        if self.selection is not None and self.selection.page != page:
            self.pages[self.selection.page].set_selection([])
        self.selection = Selection(page, words, indices)
        self.pages[page].set_selection(self.selection.rects())
        self.selection_changed.emit()

    def select_words_in_rect(self, page: int, rect: QRectF) -> None:
        self.apply_selection(page, words_in_rect(self.words.get(page, []), rect))

    def selected_text(self) -> str:
        return self.selection.text(self.settings.dehyphenate_copy) if self.selection else ""

    def set_search_state(self, state: SearchState) -> None:
        old = self.search.by_page()
        self.search = state
        new, active = state.by_page(), state.active_hit()
        for index in set(old) | set(new):
            if index < len(self.pages):
                here = active is not None and active.page == index
                self.pages[index].set_search(new.get(index, []), active.rect if here else None)

    def set_tool(self, tool: Any) -> None:
        if self.tool is not None:
            self.tool.deactivate()
        self.tool = tool
        tool.activate()


class _List:
    """One section of the side panel."""

    def __init__(self) -> None:
        self.size = 0

    def count(self) -> int:
        return self.size

    def clear(self) -> None:
        self.size = 0

    def setCurrentRow(self, row: int) -> None:
        LOOP.send({"type": "panel", "what": "search_row", "row": row}, None)


class _Stack:
    index = 0

    def currentIndex(self) -> int:
        return self.index


class Sidebar(QWidget):
    page_requested = pyqtSignal(int)
    page_insert_requested = pyqtSignal(int, str)
    pages_delete_requested = pyqtSignal(object)
    thumbnail_needed = pyqtSignal(int)
    bookmark_add_requested = pyqtSignal()
    bookmark_remove_requested = pyqtSignal(int)
    search_hit_activated = pyqtSignal(int)
    annotation_activated = pyqtSignal(str)
    annotation_delete_requested = pyqtSignal(str)
    annotation_recolor_requested = pyqtSignal(str)
    question_activated = pyqtSignal(int)
    currentChanged = pyqtSignal(int)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.thumb_list, self.outline, self.bookmark_list = _List(), _List(), _List()
        self.annot_list, self.search_list, self.question_list = _List(), _List(), _List()
        self._sections = [self.thumb_list, self.outline, self.bookmark_list,
                          self.annot_list, self.search_list, self.question_list]
        self._stack = _Stack()

    def _send(self, what: str, **fields: Any) -> None:
        LOOP.send({"type": "panel", "what": what, **fields}, None)

    def layout(self) -> None:
        return None

    def indexOf(self, section: _List) -> int:  # noqa: N802 (Qt naming)
        return self._sections.index(section)

    def pick(self, index: int) -> None:
        self._stack.index = index
        self.currentChanged.emit(index)

    def setCurrentWidget(self, section: _List) -> None:  # noqa: N802 (Qt naming)
        self._stack.index = self.indexOf(section)
        self._send("section", index=self._stack.index)

    def populate_thumbnails(self, count: int) -> None:
        self._send("pages", count=count)

    def set_thumbnail(self, page: int, image: Any) -> None:
        LOOP.send({"type": "thumbnail", "page": page, "width": image.w, "height": image.h},
                  image.pixels)

    def select_thumb(self, page: int) -> None:
        pass     # the status event already carries the current page

    def set_outline_loading(self, loading: bool) -> None:
        self._send("outline_loading", loading=bool(loading))

    def set_outline(self, toc: list[list[Any]], *, source: str = "embedded") -> None:
        rows = [{"level": int(item[0]), "title": str(item[1]), "page": int(item[2]) - 1}
                for item in toc if len(item) >= 3]
        self._send("outline", rows=rows, source=source)

    def set_bookmarks(self, bookmarks: list[dict[str, Any]]) -> None:
        self._send("bookmarks", rows=bookmarks)

    def set_annotations(self, entries: list[dict[str, Any]]) -> None:
        self._send("annotations", rows=entries)

    def clear_search(self) -> None:
        self.search_list.clear()
        self._send("search_clear")

    def add_search_hit(self, page: int, snippet: str, number: int) -> None:
        self.search_list.size = number
        self._send("search_hit", page=page, snippet=snippet, number=number)

    def set_questions(self, entries: list[dict[str, Any]]) -> None:
        self._send("questions", rows=entries)


class FindBar(QWidget):
    search_requested = pyqtSignal(str, bool, bool)
    next_requested = pyqtSignal()
    previous_requested = pyqtSignal()
    opened = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._visible = False

    def open(self, text: str = "") -> None:
        self._visible = True
        LOOP.send({"type": "find", "open": True, "text": text}, None)
        if text:
            self.search_requested.emit(text, False, False)

    def close(self) -> None:
        self._visible = False
        LOOP.send({"type": "find", "open": False}, None)
        self.closed.emit()

    def set_count(self, current: int, total: int) -> None:
        LOOP.send({"type": "find_count", "current": current, "total": total}, None)


class _Dialog:
    class DialogCode:
        Rejected, Accepted = 0, 1

    result: Any = None

    def exec(self) -> int:
        return self.DialogCode.Rejected if self.result is None else self.DialogCode.Accepted

    def values(self) -> dict[str, Any]:
        return self.result


class FormFillerDialog(_Dialog):
    def __init__(self, fields: list[dict[str, Any]], parent: Any = None) -> None:
        self.result = LOOP.ask("form", fields=fields)


class InsertPageDialog(_Dialog):
    """Kotlin returns the choices in points plus a grid, like the desktop dialog."""

    def __init__(self, parent: Any = None, **fields: Any) -> None:
        self.result = LOOP.ask("insert_page", **fields)
