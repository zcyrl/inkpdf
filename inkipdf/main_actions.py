"""What the menus and the format bar do, whatever they look like.

``MainWindow`` (desktop) and ``MobileMain`` (Android) both inherit these, so a
command behaves the same in both apps.  The host class provides ``settings``,
``current_tab``, ``set_tool``, ``flash``, ``sync_writing_controls``,
``show_align`` and ``_focus_active_view``.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication, QColorDialog, QMessageBox

from .font_list import local_font
from .session import store
from .session.store import SessionData

TOOL_ACTIONS = [
    ("scroll", "Scroll", "C"),
    ("select", "Select", "S"),
    ("highlight", "Highlight", "H"),
    ("underline", "Underline", "U"),
    ("strikeout", "Strikeout", "X"),
    ("draw", "Draw", "D"),
    ("note", "Note", "N"),
    ("write", "Write", "W"),
    ("edit", "Edit text", "E"),
    ("eyedropper", "Eyedropper", "I"),
    ("eraser", "Eraser", "G"),
]

TOOL_ICONS = {
    "scroll": "scroll",
    "select": "select",
    "highlight": "highlight",
    "underline": "highlight",
    "strikeout": "highlight",
    "squiggly": "highlight",
    "draw": "draw",
    "note": "note",
    "write": "write",
    "edit": "edit",
    "eyedropper": "eyedropper",
    "eraser": "eraser",
    "line": "shapes",
    "arrow": "shapes",
    "rect": "shapes",
    "ellipse": "shapes",
    "freetext": "write",
    "stamp": "marks",
}


class MainActions:
    def _prepare_document(self, target: Path) -> tuple[str, Path, SessionData | None] | None:
        try:
            current_sha = store.sha256_file(target)
            sidecar = store.load_sidecar(target)
            session: SessionData | None = None
            sha = current_sha
            base_path = target
            if sidecar is not None:
                candidate_sha = sidecar.source_sha256 or current_sha
                cached_base = store.base_cache_path(candidate_sha)
                if cached_base.exists():
                    sha = candidate_sha
                    session = sidecar
                    base_path = cached_base
                    recovery = store.load_recovery(sha)
                    if recovery is not None:
                        rec_ids = [op.id for op in recovery.ops]
                        side_ids = [op.id for op in sidecar.ops]
                        newer = (
                            recovery.saved_at > sidecar.saved_at
                            if (recovery.saved_at and sidecar.saved_at)
                            else len(recovery.ops) > len(sidecar.ops)
                        )
                        if rec_ids != side_ids and newer:
                            answer = QMessageBox.question(
                                self, "Recover edits",
                                "Unsaved edits from a previous session were found. Recover them?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                            )
                            if answer == QMessageBox.StandardButton.Yes:
                                session = recovery
                            else:
                                store.clear_recovery(candidate_sha)
                else:
                    sidecar = None
            if sidecar is None:
                recovery = store.load_recovery(current_sha)
                cached_base = store.base_cache_path(current_sha)
                if recovery is not None and recovery.ops and cached_base.exists():
                    answer = QMessageBox.question(
                        self, "Recover edits",
                        "Unsaved edits from a previous session were found. Recover them?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    )
                    if answer == QMessageBox.StandardButton.Yes:
                        session = recovery
                        sha = current_sha
                        base_path = cached_base
                    else:
                        store.clear_recovery(current_sha)
            if session is not None:
                # The answers may have been written on another device.
                for op in session.ops:
                    if op.data.get("fontfile"):
                        op.data["fontfile"] = local_font(str(op.data["fontfile"]))
            if session is None:
                store.ensure_base_copy(target, current_sha)
                sha = current_sha
                base_path = target
            return sha, base_path, session
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Open PDF", f"Could not open:\n{exc}")
            return None

    def save_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.save_document()

    def save_copy_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.save_copy()

    def print_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.print_document()

    def export_png_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.export_png()

    def export_answers_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.export_answers()

    def undo_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.undo_action()

    def redo_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.redo_action()

    def copy_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.copy_selection()

    def select_all_current(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab._select_all()

    def copy_current_page_image(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.copy_page_image()

    def snapshot_region(self) -> None:
        self.set_tool("snapshot")

    def insert_blank_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.open_insert_page_dialog()

    def delete_current_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.delete_current_page()

    def history_back(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.history_back()

    def history_forward(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.history_forward()

    def _insert_symbol(self, text: str) -> None:
        tab = self.current_tab()
        if tab is not None and tab.is_typing() and hasattr(tab.tool, "insert_text_at_caret"):
            tab.tool.insert_text_at_caret(text)
            tab.view.setFocus()
            return
        QApplication.clipboard().setText(text)
        self.flash(f"Copied '{text}' to clipboard (click a line in Write mode to insert directly)")

    def _toggle_write_format(self, key: str, checked: bool) -> None:
        settings_map = {
            "bold": "handwriting_bold",
            "italic": "handwriting_italic",
            "underline": "handwriting_underline",
            "strikeout": "handwriting_strikeout",
        }
        setattr(self.settings, settings_map[key], bool(checked))
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style(key)
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, **{key: bool(checked)})
            tab.view.setFocus()
        self.settings.save()

    def _pick_custom_ink_color(self) -> None:
        color = QColorDialog.getColor(QColor(self.settings.handwriting_color), self, "Ink color")
        if color.isValid():
            self._ink_color(color.name())
            self._focus_active_view()

    def _set_text_highlight(self, color_hex: str) -> None:
        self.settings.handwriting_highlight = color_hex
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style("highlight")
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, highlight=color_hex)
            tab.view.setFocus()
        self.settings.save()
        self.flash("Text background cleared" if not color_hex else f"Text shading: {color_hex}")

    def _pick_text_highlight_color(self) -> None:
        initial = QColor(self.settings.handwriting_highlight or "#fff3a3")
        color = QColorDialog.getColor(initial, self, "Text background shading")
        if color.isValid():
            self._set_text_highlight(color.name())

    def _set_write_align(self, mode: str) -> None:
        self.settings.handwriting_align = mode
        self.show_align(mode)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style("align")
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, align=mode)
            tab.view.setFocus()
        self.settings.save()

    def _set_line_spacing(self, mult: float) -> None:
        self.settings.handwriting_line_spacing = float(mult)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style("line_spacing")
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, line_spacing=float(mult))
            tab.view.setFocus()
        self.settings.save()
        self.flash(f"Line spacing: {mult:.2g}×")

    def _apply_list_mode(self, mode: str) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        if tab.is_typing():
            if mode == "bullet" and hasattr(tab.tool, "toggle_bullet_list"):
                tab.tool.toggle_bullet_list()
            elif mode == "number" and hasattr(tab.tool, "toggle_numbered_list"):
                tab.tool.toggle_numbered_list()
            tab.view.setFocus()
            return
        if getattr(tab, "selected_write_id", None):
            tab.restyle_write_op(tab.selected_write_id, list_mode=mode)
            tab.view.setFocus()
            return
        self.flash("Click a line in Write mode or select a written block first")

    def _apply_case(self, mode: str) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        if tab.is_typing() and hasattr(tab.tool, "transform_case"):
            tab.tool.transform_case(mode)
            tab.view.setFocus()
            return
        if getattr(tab, "selected_write_id", None):
            tab.restyle_write_op(tab.selected_write_id, text_case=mode)
            tab.view.setFocus()
            return
        self.flash("Click a line in Write mode or select a written block first")

    def _clear_writing_formatting(self) -> None:
        self.settings.handwriting_bold = False
        self.settings.handwriting_italic = False
        self.settings.handwriting_underline = False
        self.settings.handwriting_strikeout = False
        self.settings.handwriting_highlight = ""
        self.settings.handwriting_align = "left"
        self.settings.handwriting_line_spacing = 1.0
        self.sync_writing_controls(
            bold=False, italic=False, underline=False, strikeout=False,
            highlight="", align="left", line_spacing=1.0,
        )
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style(
                "bold", "italic", "underline", "strikeout", "highlight", "align", "line_spacing")
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, clear_format=True)
            tab.view.setFocus()
        self.settings.save()
        self.flash("Formatting cleared")

    def _set_pen_color(self, color_hex: str) -> None:
        self.settings.pen_color = color_hex
        self.settings.save()
        self.set_tool("draw")

    def _pick_pen_color(self) -> None:
        color = QColorDialog.getColor(QColor(getattr(self.settings, "pen_color", "#141418")), self, "Pen & shape color")
        if color.isValid():
            self._set_pen_color(color.name())

    def _set_pen_width(self, width: float) -> None:
        self.settings.pen_width = float(width)
        self.settings.save()
        self.flash(f"Pen width: {width:.1f} pt")

    def _set_highlight_color(self, color_hex: str) -> None:
        self.settings.highlight_color = color_hex
        self.settings.save()
        self.set_tool("highlight")

    def _select_stamp(self, code: int) -> None:
        self.settings.stamp_kind = int(code)
        self.settings.save()
        self.set_tool("stamp")

    def show_word_count(self) -> None:
        tab = self.current_tab()
        if tab is None:
            self.flash("Open a document first")
            return
        stats = tab.word_count_summary()
        QMessageBox.information(
            self,
            "Word Count",
            f"Pages: {stats['pages']}\n"
            f"Written answer blocks: {stats['written_blocks']}\n"
            f"Written words: {stats['written_words']}\n"
            f"Written characters: {stats['written_chars']}\n"
            f"Loaded PDF words: {stats['cached_pdf_words']}",
        )

    def _step_ink_size(self, delta: float) -> None:
        base = self.size_spin.value() if hasattr(self, "size_spin") else (self.settings.handwriting_size or 14.0)
        new_size = max(6.0, min(72.0, base + delta))
        self._ink_size(new_size)
        tab = self.current_tab()
        if tab is not None:
            tab.view.setFocus()

    def _ink_font(self, path: str) -> None:
        self.settings.handwriting_font = path
        self.sync_writing_controls(fontfile=path)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style("fontfile")
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, fontfile=path)
        self.settings.save()

    def _ink_color(self, color: str) -> None:
        self.settings.handwriting_color = color
        self.sync_writing_controls(color_hex=color)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style("color")
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, color_hex=color)
        self.settings.save()

    def _ink_size(self, size: float) -> None:
        size = max(6.0, min(72.0, float(size)))
        self.settings.handwriting_size = size
        self.settings.handwriting_persist_size = True
        self.sync_writing_controls(size=size)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style("size")
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, size=size)
        self.settings.save()

    def _ink_realism(self, enabled: bool) -> None:
        self.settings.handwriting_realism = bool(enabled)
        self.settings.save()

    def clear_answers(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.clear_answers()

    def fill_forms(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.fill_forms()

    def ocr_current_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.ocr_current_page()

    def scan_questions(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.scan_questions()
