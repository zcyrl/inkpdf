"""The phone's main window and document tab, without any drawing.

``MobileMain`` inherits the desktop's commands (``MainActions``) and
``MobileTab`` the desktop's whole ``DocumentTab``.  What is written here is only
what differs on a phone: where events come from and where results go.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QInputDialog, QMessageBox

from .. import fonts_ui
from ..document_tab import HIGHLIGHT_COLORS, DocumentTab
from ..main_actions import TOOL_ACTIONS, TOOL_ICONS, MainActions
from ..pdf_jobs import PdfJobs
from ..settings import Settings
from ..tools.note import STAMP_KINDS
from ..tools.write import INK_PRESETS
from ..ui_theme import THEMES
from .loop import LOOP
from .qt import CLIPBOARD, KeyEvent, PointerEvent

_FORMAT = ("bold", "italic", "underline", "strikeout", "highlight", "align", "line_spacing")
_SEPIA = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]],
                  dtype=np.float32)


_TEXT_MARKS = {"Highlight", "Underline", "StrikeOut", "Squiggly"}
# The shared hints talk about a mouse and keys.
_PHONE_WORDS = (
    ("Select: click typed text to select/move/resize · Double-click typed text to edit · "
     "Drag PDF text to select", "Select: tap your writing to move or change it, double-tap to edit · "
     "Hold PDF text to select it"),
    ("drag to move, double-click to edit, Del to delete, or use toolbar to change font/size/color",
     "drag to move, double-tap to edit"),
    ("Scroll: drag to pan · two fingers or wheel also scroll", "Scroll: pinch or double-tap to zoom"),
    ("drag with the mouse, Esc to stop", "drag with a finger or pen"),
    ("; Esc to stop", ""),
    ("Esc finishes the answer (Esc again to leave Write)", "Back finishes the answer"),
    ("Esc saves it", "Back saves it"),
    ("Enter commits, Esc cancels.", "Enter saves it, Back cancels."),
    ("Ctrl+Z undoes", "Undo brings it back"),
    ("(Ctrl+Z to undo)", "(Undo brings it back)"),
    ("double-click", "double-tap"), ("click", "tap"), ("Click", "Tap"),
)


def _json(value: Any) -> Any:
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"cannot send {type(value).__name__}")


def _units(text: str, index: int) -> int:
    """A Python position as Android counts it: emoji take two units there."""
    return index + sum(1 for char in text[:index] if ord(char) > 0xFFFF)


def _index(text: str, units: int) -> int:
    """The Python position for an Android one."""
    seen = 0
    for index, char in enumerate(text):
        if seen >= units:
            return index
        seen += 2 if ord(char) > 0xFFFF else 1
    return len(text)


class MobileJobs(PdfJobs):
    """The shared PDF jobs, producing Android bitmaps."""

    def __init__(self, main: "MobileMain") -> None:
        super().__init__()
        self.main = main

    def emit(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "rendered":
            image = payload["image"]
            LOOP.send({"type": "rendered", "doc": payload["doc_id"], "page": payload["page"],
                       "token": payload["token"], "clip": payload["clip"],
                       "width": image.w, "height": image.h}, image.pixels)
        elif kind == "render_dropped":
            LOOP.send({"type": "render_dropped", "doc": payload["doc_id"],
                       "page": payload["page"]}, None)
        else:
            LOOP.post(lambda: self.main.route(kind, payload))

    def make_image(self, pix: pymupdf.Pixmap, color_mode: str) -> QImage:
        width, height = pix.width, pix.height
        rgb = np.frombuffer(pix.samples_mv, dtype=np.uint8).reshape(height, pix.stride)
        rgb = rgb[:, : width * 3].reshape(height, width, 3)
        if color_mode == "sepia":
            rgb = np.clip(rgb.astype(np.float32) @ _SEPIA.T, 0, 255).astype(np.uint8)
        elif color_mode == "invert":
            rgb = 255 - rgb
        rgba = np.full((height, width, 4), 255, dtype=np.uint8)
        rgba[:, :, :3] = rgb
        return QImage(width, height, rgba.tobytes())

    def save_png(self, image: QImage, path: Path) -> None:
        pymupdf.Pixmap(pymupdf.csRGB, image.w, image.h, image.pixels, True).save(str(path))


class MobileTab(DocumentTab):
    def _on_saved(self, payload: dict[str, Any]) -> None:
        if payload["path"] == str(self.main.print_path):
            LOOP.send({"type": "print", "path": payload["path"], "name": self.path.name}, None)
            return
        super()._on_saved(payload)
        # The app works on a private copy; Kotlin writes it back to the real file.
        LOOP.send({"type": "saved", "doc": self.doc_id, "path": payload["path"],
                   "copy": bool(payload.get("is_copy"))}, None)

    def _on_export_done(self, payload: dict[str, Any]) -> None:
        super()._on_export_done(payload)
        if not payload.get("empty"):
            LOOP.send({"type": "saved", "doc": self.doc_id, "copy": True,
                       "path": payload.get("path") or payload.get("directory")}, None)

    def print_document(self) -> None:
        if not self.opened_ok or self.page_count <= 0:
            return
        self.commit_active_editing()
        # Android prints PDF files, so hand it a flattened one.
        self.worker.submit("save", doc_id=self.doc_id, path=str(self.main.print_path),
                           ops=[op.to_dict() for op in self.undo.ops], flatten=True, is_copy=True)

    def ocr_current_page(self) -> None:
        self.message("OCR works only in the desktop app")

    def copy_page_image(self) -> None:
        page = self.view.current_page
        width, height, _rotation = self.view.page_sizes[page]

        def copied(image: QImage) -> None:
            CLIPBOARD.setImage(image)
            self.message("Page image copied")

        self.request_snapshot(page, (0.0, 0.0, width, height), copied)

    def toggle_timer(self) -> None:
        LOOP.send({"type": "timer", "minutes": self.settings.timer_minutes}, None)

    def toggle_sidebar(self) -> None:
        self.sidebar.setVisible(not self.sidebar.isVisible())
        LOOP.send({"type": "panel", "what": "toggle"}, None)


class MobileMain(MainActions):
    def __init__(self, listener: Any, cache: Path) -> None:
        self.listener = listener
        self.print_path = cache / "print.pdf"
        self.settings = Settings.load()
        self.tabs: list[MobileTab] = []
        self.current: MobileTab | None = None
        self.format: dict[str, Any] = {}
        self._last: dict[str, str] = {}
        self._edits = 0      # number of the last keyboard edit that was handled
        self.worker = MobileJobs(self)
        LOOP.send = self._send
        LOOP.after_task = self.flush

    # -- to the screen ---------------------------------------------------
    def _send(self, event: dict[str, Any], blob: bytes | None = None) -> None:
        self.listener.onEvent(json.dumps(event, default=_json), blob)

    def _send_changed(self, event: dict[str, Any]) -> None:
        """Send a state event only when it differs from the last one."""
        text = json.dumps(event, default=_json, sort_keys=True)
        if self._last.get(event["type"]) != text:
            self._last[event["type"]] = text
            self.listener.onEvent(text, None)

    def hello(self) -> None:
        themes = {}
        for theme_id, theme in THEMES.items():
            themes[theme_id] = {f.name: getattr(theme, f.name) for f in fields(theme)}
        self._send({
            "type": "hello", "themes": themes,
            "tools": [[name, label, key, TOOL_ICONS.get(name, "")]
                      for name, label, key in TOOL_ACTIONS],
            "inks": [[name, color] for name, color, _alpha in INK_PRESETS],
            "highlights": {name: "#%02x%02x%02x" % c for name, c in HIGHLIGHT_COLORS.items()},
            "stamps": [[label, code] for label, code, _color in STAMP_KINDS],
            "fonts": [[fonts_ui.register_font(path), path]
                      for _name, path in fonts_ui.discover_handwriting_fonts()],
        })
        self.sync_writing_controls()

    def resend(self) -> None:
        self._last.clear()
        self.hello()
        self._refresh_status()
        if self.current is not None:
            self._show(self.current)

    def flush(self) -> None:
        for tab in self.tabs:
            tab.view.flush()
        self._send_changed({"type": "settings", "values": self._settings_values()})
        self._send_changed({"type": "tabs", "rows": [
            {"id": tab.doc_id, "title": tab.meta.get("title") or tab.path.name,
             "path": str(tab.path), "dirty": tab.dirty, "ready": tab.opened_ok}
            for tab in self.tabs], "current": self.current.doc_id if self.current else None})
        self._send_changed(self._typing_state())

    def _settings_values(self) -> dict[str, Any]:
        values = asdict(self.settings)
        values.pop("positions")
        return values

    def _typing_state(self) -> dict[str, Any]:
        """The open text, so the keyboard can suggest and correct words."""
        tab = self.current
        if tab is None or not tab.is_typing():
            return {"type": "typing", "active": False, "seq": self._edits}
        tool = tab.tool
        lo, hi = tool.buffer.selection()
        return {"type": "typing", "active": True, "text": tool.text, "seq": self._edits,
                "multiline": tool.multiline,
                "from": _units(tool.text, lo), "to": _units(tool.text, hi)}

    def _refresh_status(self) -> None:
        tab = self.current
        if tab is None:
            self._send_changed({"type": "status", "open": False})
            return
        self._send_changed({
            "type": "status", "open": True, "doc": tab.doc_id, "tool": tab.tool_name,
            "page": tab.view.current_page, "pages": tab.page_count, "text": tab.status_text(),
            "counts": tab.live_word_count_text(), "typing": tab.is_typing(),
            "answers": tab.answers_visible, "selected_write": tab.selected_write_id,
            "selection": bool(tab.view.selected_text()), "mode": tab.view.mode,
            "fit": tab.view.fit_mode, "colors": tab.view.color_mode,
            "undo": tab.undo.can_undo() or tab.is_typing(), "redo": tab.tool.buffer.can_redo() if tab.is_typing() else tab.undo.can_redo(),
            "back": tab.history_pos > 0, "forward": tab.history_pos < len(tab.history) - 1,
        })

    # -- what the shared code expects from a main window -----------------
    def flash(self, text: str) -> None:
        for desktop, phone in _PHONE_WORDS:
            text = text.replace(desktop, phone)
        self._send({"type": "flash", "text": text})

    def current_tab(self) -> MobileTab | None:
        return self.current

    def set_tool(self, name: str) -> None:
        if self.current is not None:
            self.current.set_tool_name(name)
            self._refresh_status()

    def show_align(self, mode: str) -> None:
        self.sync_writing_controls(align=mode)

    def _focus_active_view(self) -> None:
        pass

    def toggle_debug(self) -> None:
        if self.current is not None:
            view = self.current.view
            view.set_debug_overlay(not view.debug_overlay)
            for page in view.visible_page_indices():
                self.current.request_lines(page)

    def sync_writing_controls(self, fontfile: str | None = None, size: float | None = None,
                              color_hex: str | None = None, **look: Any) -> None:
        settings = self.settings
        path = fontfile if fontfile is not None else settings.handwriting_font
        if not path:
            path = next((p for _n, p in fonts_ui.discover_handwriting_fonts()), "")
        shown = {
            "font": path, "size": settings.handwriting_size if size is None else size,
            "color": color_hex or settings.handwriting_color,
        }
        for name in _FORMAT:
            value = look.get(name)
            shown[name] = getattr(settings, f"handwriting_{name}") if value is None else value
        self.format = shown
        self._send_changed({"type": "format", **shown})

    # -- documents -------------------------------------------------------
    def open_path(self, path: str | Path, page: int | None = None) -> None:
        target = Path(path).resolve()
        for tab in self.tabs:
            if tab.path == target:
                self._show(tab)
                return
        if not target.exists():
            QMessageBox.warning(self, "Open PDF", f"File not found:\n{target.name}")
            return
        prepared = self._prepare_document(target)
        if prepared is None:
            return
        sha, base_path, session = prepared
        tab = MobileTab(self, self.worker, self.settings, target, uuid.uuid4().hex, sha,
                        base_path, session)
        tab.status_changed.connect(self._refresh_status)
        tab.password_required.connect(self._ask_password)
        tab.close_requested.connect(self.close_tab)
        tab.saved.connect(lambda _tab: self.settings.save())
        if page:
            tab.opened.connect(lambda: tab.jump_to_page(page - 1))
        self._leave_current()
        self.tabs.append(tab)
        self.current = tab
        tab.begin_open()
        self.settings.remember_file(str(target))
        self.settings.save()

    def _ask_password(self, tab: MobileTab) -> None:
        password, ok = QInputDialog.getText(
            self, "Password required", f"{tab.path.name} is encrypted.\nPassword:",
            echo=QInputDialog.EchoMode.Password)
        if ok and password:
            tab.retry_password(password)
        else:
            self.close_tab(tab)

    def _leave_current(self) -> None:
        if self.current is not None:
            self.current.commit_active_editing()

    def _show(self, tab: MobileTab) -> None:
        """Bring a tab to the front and draw it from scratch."""
        if tab is not self.current:
            self._leave_current()
        self.current = tab
        if tab.opened_ok:
            view, sidebar = tab.view, tab.sidebar
            page, zoom, fit, mode = view.current_page, view.zoom, view.fit_mode, view.mode
            view._do("pages", sizes=[size[:2] for size in view.page_sizes], keep=page)
            view.set_color_mode(view.color_mode)
            view.set_mode(mode)
            if fit == "page":
                view.fit_page()
            elif fit == "width":
                view.fit_width()
            else:
                view.set_zoom(zoom)
            sidebar.populate_thumbnails(tab.page_count)
            tab._thumb_requested.clear()
            sidebar.set_bookmarks(tab.bookmarks)
            tab._refresh_annotations()
            tab.outline_loaded = tab.questions_loaded = False
            tab.scan_outline(urgent=True)
        self._refresh_status()

    def close_tab(self, tab: MobileTab) -> None:
        if tab not in self.tabs:
            return
        index = self.tabs.index(tab)
        tab.shutdown()
        if tab.dirty:
            tab._autosave()      # nothing typed is lost if it was not saved
        for timer in (tab._thumb_timer, tab._autosave_timer, tab._typing_timer):
            timer.stop()
        self.worker.submit("close_document", doc_id=tab.doc_id)
        self.tabs.remove(tab)
        if tab is self.current:
            self.current = None
            if self.tabs:
                self._show(self.tabs[min(index, len(self.tabs) - 1)])
        self._refresh_status()

    def route(self, kind: str, payload: dict[str, Any]) -> None:
        for tab in self.tabs:
            if tab.doc_id == payload.get("doc_id"):
                tab.handle_result(kind, payload)

    def render(self, data: dict[str, Any]) -> None:
        tab = next((tab for tab in self.tabs if tab.doc_id == data["doc"]), None)
        if tab is not None:
            self.worker.submit("render", doc_id=tab.doc_id, page=int(data["page"]),
                               scale=float(data["scale"]), dpr=1.0, clip=data.get("clip"),
                               color_mode=tab.view.color_mode, token=int(data["token"]),
                               priority_hint=1 if data.get("visible", True) else 2)

    # -- from the screen -------------------------------------------------
    def receive(self, kind: str, data: dict[str, Any]) -> None:
        handler = getattr(self, f"_get_{kind}", None)
        if handler is None:
            raise ValueError(f"unknown message {kind!r}")
        handler(**data)

    def _get_open(self, path: str, page: int | None = None) -> None:
        self.open_path(path, page)

    def _get_tab(self, id: str, close: bool = False) -> None:
        for tab in list(self.tabs):
            if tab.doc_id == id:
                self.close_tab(tab) if close else self._show(tab)

    def _get_moved(self, doc: str, page: int, zoom: float, fit: str | None,
                   visible: list[int]) -> None:
        if self.current is not None and self.current.doc_id == doc:
            self.current.view.moved(page, zoom, fit, visible)

    def _get_pointer(self, phase: str, page: int | None = None, x: float = 0.0,
                     y: float = 0.0, tap: bool = False, modifiers: int = 0,
                     held: bool = False) -> None:
        tab = self.current
        if tab is None or not tab.opened_ok or not tab.view._enabled:
            return
        point = QPointF(x, y) if page is not None else None
        tool = tab.tool
        if tool.name == "scroll" and phase in {"down", "move", "double"}:
            return      # the screen scrolls by itself; only links matter here
        if phase == "cancel":
            self._cancel_mark(tool)
        elif phase == "down":
            mark = tab.annotation_at(page, x, y) if held and page is not None else None
            if mark is not None and mark["subtype"] not in _TEXT_MARKS:
                modifiers |= 4      # holding a drawing moves it, like Alt on the desktop
            tool.mouse_press(page, point, PointerEvent(True, modifiers))
        elif phase == "move":
            tool.mouse_move(page, point, PointerEvent(True, modifiers))
        elif phase == "double":
            tool.mouse_double_click(page, point, PointerEvent(True, modifiers))
        elif phase == "menu":
            tool.context_menu(page, point, (x, y))
        else:
            tool.mouse_release(page, point, PointerEvent(False, modifiers))
            if tap and page is not None and tool.name in {"select", "scroll"}:
                link = tab.view.link_at(page, x, y)
                if link is not None:
                    tab.view.activate_link(link)

    def _cancel_mark(self, tool: Any) -> None:
        """The finger that drew was the first one of a pinch: forget its mark."""
        if tool.name == "eraser":
            tool.mouse_release(None, None, PointerEvent(False, 0))    # may have hit something
            return
        tool.deactivate()
        tool.page = None
        self.current.view.clear_selection()

    def _get_key(self, key: str = "", text: str = "", modifiers: int = 0,
                 clipboard: str | None = None) -> None:
        if clipboard is not None:
            CLIPBOARD.incoming = clipboard
        tab = self.current
        if tab is None:
            return
        if tab.tool.key_press(KeyEvent(key, text, modifiers)) or key != "Escape":
            return
        if tab.tool_name not in {"select", "edit", "write"}:
            self.set_tool("select")
        else:
            tab.view.clear_selection()

    def _get_edit(self, seq: int, start: int, end: int, text: str = "") -> None:
        """The keyboard replaced ``start``..``end`` of the open text with ``text``.

        The ``typing`` event that follows carries ``seq``, so the screen knows
        which of its edits the reported text already contains.
        """
        self._edits = seq
        tab = self.current
        if tab is None or not tab.is_typing():
            return
        tool, buffer = tab.tool, tab.tool.buffer
        lo, hi = _index(tool.text, start), _index(tool.text, end)
        if not text and lo < hi == buffer.caret and not buffer.has_selection \
                and lo == buffer.left_of(hi):
            tool._delete_before()      # plain Backspace: undone together
            return
        if (lo, hi) != buffer.selection():
            buffer.select(lo, hi)
        if not text:
            tool._delete_before()
        for number, part in enumerate(text.split("\n")):
            if number:
                tool._enter()
            if part:
                tool._type(part)

    def _get_caret(self, seq: int, start: int, end: int) -> None:
        """The keyboard moved the caret or selected text."""
        self._edits = seq
        tab = self.current
        if tab is not None and tab.is_typing():
            tool = tab.tool
            tool.buffer.select(_index(tool.text, start), _index(tool.text, end))
            if start == end:
                tool.buffer.anchor = None
            tool._changed()

    def _get_symbol(self, text: str) -> None:
        self._insert_symbol(text)

    def _get_find(self, query: str | None = None, case: bool = False, word: bool = False,
                  step: int = 0, close: bool = False) -> None:
        tab = self.current
        if tab is None:
            return
        if close:
            tab.find_bar.close()
        elif step:
            tab.next_search_hit() if step > 0 else tab.previous_search_hit()
        elif query is not None:
            tab.start_search(query, case, word)

    def _get_panel(self, what: str, value: Any = None, position: str = "after") -> None:
        tab = self.current
        if tab is None:
            return
        side = tab.sidebar
        if what == "section":
            side.pick(int(value))
        elif what == "insert":
            side.page_insert_requested.emit(int(value), position)
        elif what == "bookmark_add":
            side.bookmark_add_requested.emit()
        else:
            if what == "thumbnail" and value not in tab._thumb_queue:
                tab._thumb_requested.discard(value)     # the screen let go of it
            {"page": side.page_requested, "delete_pages": side.pages_delete_requested,
             "thumbnail": side.thumbnail_needed, "bookmark_remove": side.bookmark_remove_requested,
             "search": side.search_hit_activated, "annotation": side.annotation_activated,
             "annotation_delete": side.annotation_delete_requested,
             "annotation_recolor": side.annotation_recolor_requested,
             "question": side.question_activated}[what].emit(value)

    def _get_setting(self, name: str, value: Any) -> None:
        if name not in {f.name for f in fields(Settings)}:
            raise ValueError(f"unknown setting {name!r}")
        setattr(self.settings, name, value)
        self.settings.save()

    def _get_pause(self) -> None:
        """Android may kill the app from here on, so keep everything."""
        for tab in self.tabs:
            tab._autosave()
        self.settings.save()

    def _get_command(self, name: str, value: Any = None) -> None:
        tab = self.current
        with_value = {
            "tool": self.set_tool, "colors": self.set_color_mode, "font": self._ink_font,
            "ink": self._ink_color, "size": self._ink_size, "size_step": self._step_ink_size,
            "shading": self._set_text_highlight, "align": self._set_write_align,
            "spacing": self._set_line_spacing, "list": self._apply_list_mode,
            "case": self._apply_case, "pen_color": self._set_pen_color,
            "pen_width": self._set_pen_width, "highlight_color": self._set_highlight_color,
            "stamp": self._select_stamp, "realism": self._ink_realism,
        }
        plain = {
            "save": self.save_current, "save_copy": self.save_copy_current,
            "print": self.print_current, "export_png": self.export_png_current,
            "export_answers": self.export_answers_current, "undo": self.undo_current,
            "redo": self.redo_current, "copy": self.copy_current,
            "select_all": self.select_all_current, "copy_page": self.copy_current_page_image,
            "snapshot": self.snapshot_region, "insert_page": self.insert_blank_page,
            "delete_page": self.delete_current_page, "back": self.history_back,
            "forward": self.history_forward, "pick_ink": self._pick_custom_ink_color,
            "pick_shading": self._pick_text_highlight_color, "pick_pen": self._pick_pen_color,
            "clear_format": self._clear_writing_formatting, "word_count": self.show_word_count,
            "clear_answers": self.clear_answers, "fill_forms": self.fill_forms,
            "ocr": self.ocr_current_page, "debug": self.toggle_debug,
            "scan_questions": self.scan_questions,
        }
        if name in with_value:
            with_value[name](value)
        elif name in plain:
            plain[name]()
        elif name in {"bold", "italic", "underline", "strikeout"}:
            on = not self.format.get(name)
            self._toggle_write_format(name, on)
            self.sync_writing_controls(**{**{k: self.format[k] for k in _FORMAT}, name: on})
        elif tab is None:
            self.flash("Open a document first")
        elif name == "answers":
            tab.set_answers_visible(not tab.answers_visible)
        elif name == "find":
            tab.find_bar.open()
        elif name == "goto":
            tab.jump_to_page(int(value))
        elif name == "mode":
            self.settings.page_mode = value
            tab.view.set_mode(value)
        elif name == "zoom":
            tab.view.set_zoom(float(value))
        elif name == "fit":
            tab.view.fit_page() if value == "page" else tab.view.fit_width()
        elif name == "rotate":
            tab.view.rotate_view(90) if value is None else tab.view.reset_view_rotation()
        elif name == "timer":
            tab.toggle_timer()
        elif name == "sidebar":
            tab.toggle_sidebar()
        elif name == "properties":
            self._send({"type": "properties", "path": str(tab.path), "pages": tab.page_count,
                        "meta": tab.meta, "size": tab.path.stat().st_size,
                        "encrypted": getattr(tab, "encrypted", False)})
        else:
            raise ValueError(f"unknown command {name!r}")
        self._refresh_status()

    def _all_document_tabs(self) -> list[MobileTab]:
        return list(self.tabs)

    def set_color_mode(self, mode: str) -> None:
        self.settings.invert_colors = mode == "invert"
        self.settings.sepia = mode == "sepia"
        for tab in self.tabs:
            tab.view.set_color_mode(mode)
        self.settings.save()
