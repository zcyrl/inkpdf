"""Main window: tabs, menus, toolbar, status bar and document lifecycle."""

from __future__ import annotations

import traceback
import uuid
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QDesktopServices, QIcon, QKeySequence
from PyQt6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QLabel,
                             QLineEdit, QMainWindow, QMessageBox, QTabWidget,
                             QTextEdit, QToolBar, QToolButton, QWidget)

from .document_tab import DocumentTab
from .ink_menu import InkMenu
from .pdf_thread import PdfWorker
from .session import store
from .session.store import SessionData
from .settings import Settings
from .settings_dialog import SettingsDialog
from .split_window import SideWindow
from .ui_theme import apply_dark

TOOL_ACTIONS = [
    ("select", "Select", "S"),
    ("highlight", "Highlight", "H"),
    ("underline", "Underline", "U"),
    ("strikeout", "Strikeout", "X"),
    ("draw", "Draw", "D"),
    ("note", "Note", "N"),
    ("write", "Write", "W"),
    ("edit", "Edit text", "E"),
    ("eyedropper", "Eyedropper", "I"),
]


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, worker: PdfWorker) -> None:
        super().__init__()
        self.settings = settings
        self.worker = worker
        self.setWindowTitle("InkPDF")
        icon = QApplication.windowIcon()
        if icon.isNull():
            bundled = Path(__file__).resolve().parent / "assets" / "icons" / "inkpdf.png"
            icon = QIcon(str(bundled)) if bundled.exists() else QIcon.fromTheme("inkpdf")
            QApplication.setWindowIcon(icon)
        self.setWindowIcon(icon)
        self.resize(1500, 950)
        self.setAcceptDrops(True)
        self.presentation = False
        self.fullscreen = False
        self._presentation_state: dict[str, Any] = {}
        self._form_callbacks: dict[tuple[str, int], Callable[[list[dict]], None]] = {}
        self._next_form_token = 1
        self.side_windows: list[SideWindow] = []
        self._sync_guard = False
        self._build_tabs()
        self.ink_menu = InkMenu(settings, self)
        self.ink_menu.font_selected.connect(self._ink_font)
        self.ink_menu.color_selected.connect(self._ink_color)
        self.ink_menu.size_changed.connect(self._ink_size)
        self.ink_menu.realism_changed.connect(self._ink_realism)
        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_statusbar()
        self._recent_menu_update()
        self.worker.result.connect(self._route_result)
        QApplication.instance().focusChanged.connect(self._focus_changed)
        QTimer.singleShot(200, self._refresh_status)

    # -- construction ----------------------------------------------------
    def _build_tabs(self) -> None:
        self.tabs = QTabWidget(self)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(self.tabs)

    def _action(self, text: str, shortcut: str | QKeySequence | None = None,
                slot: Callable | None = None, checkable: bool = False) -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(shortcut if isinstance(shortcut, QKeySequence) else QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        if slot is not None:
            action.triggered.connect(lambda checked=False: slot())
        action.setCheckable(checkable)
        return action

    def _build_actions(self) -> None:
        self.open_action = self._action("Open…", "Ctrl+O", self.open_dialog)
        self.save_action = self._action("Save", "Ctrl+S", self.save_current)
        self.save_copy_action = self._action("Save a copy…", "Ctrl+Shift+S", self.save_copy_current)
        self.print_action = self._action("Print…", "Ctrl+P", self.print_current)
        self.export_action = self._action("Export flattened PDF…", "Ctrl+E", self.save_copy_current)
        self.export_png_action = self._action("Export pages as PNG…", None, self.export_png_current)
        self.export_answers_action = self._action("Export answers only…", None, self.export_answers_current)
        self.close_tab_action = self._action("Close tab", "Ctrl+W", self.close_current_tab)
        self.next_tab_action = self._action("Next tab", "Ctrl+Tab", self.next_tab)
        self.quit_action = self._action("Quit", "Ctrl+Q", self.close)
        self.properties_action = self._action("Document properties…", None, self.show_properties)

        self.undo_action = self._action("Undo", "Ctrl+Z", self.undo_current)
        self.redo_action = self._action("Redo", "Ctrl+Shift+Z", self.redo_current)
        self.copy_action = self._action("Copy", "Ctrl+C", self.copy_current)
        self.select_all_action = self._action("Select all text", "Ctrl+A", self.select_all_current)
        self.find_action = self._action("Find…", "Ctrl+F", self.show_find)
        self.goto_action = self._action("Go to page…", "Ctrl+G", self.goto_page_dialog)
        self.next_page_action = self._action("Next page", "Ctrl+Down", self.next_page)
        self.previous_page_action = self._action("Previous page", "Ctrl+Up", self.previous_page)
        self.back_action = self._action("Back", "Alt+Left", self.history_back)
        self.forward_action = self._action("Forward", "Alt+Right", self.history_forward)

        self.zoom_in_action = self._action("Zoom in", "Ctrl++", self.zoom_in)
        self.zoom_out_action = self._action("Zoom out", "Ctrl+-", self.zoom_out)
        self.zoom_reset_action = self._action("Actual size", "Ctrl+0", self.zoom_reset)
        self.rotate_action = self._action("Rotate view clockwise", "Ctrl+Shift+R", self.rotate_view)
        self.reset_rotation_action = self._action("Reset view rotation", None, self.reset_view_rotation)
        self.fit_width_action = self._action("Fit width", "Ctrl+1", self.fit_width)
        self.fit_page_action = self._action("Fit page", "Ctrl+2", self.fit_page)
        self.fit_width_action.setCheckable(True)
        self.fit_page_action.setCheckable(True)

        self.mode_continuous = self._action("Continuous", None, lambda: self.set_page_mode("continuous"), True)
        self.mode_single = self._action("Single page", None, lambda: self.set_page_mode("single"), True)
        self.mode_two = self._action("Two pages", None, lambda: self.set_page_mode("two"), True)
        self.mode_book = self._action("Book view", None, lambda: self.set_page_mode("book"), True)
        self.mode_group = QActionGroup(self)
        self.mode_group.setExclusive(True)
        for action in (self.mode_continuous, self.mode_single, self.mode_two, self.mode_book):
            self.mode_group.addAction(action)
        self.mode_continuous.setChecked(True)

        self.normal_colors = self._action("Normal colors", None, lambda: self.set_color_mode("normal"), True)
        self.invert_colors = self._action("Invert page colors", "Ctrl+Shift+I", lambda: self.set_color_mode("invert"), True)
        self.sepia_colors = self._action("Sepia / paper", None, lambda: self.set_color_mode("sepia"), True)
        self.color_group = QActionGroup(self)
        self.color_group.setExclusive(True)
        for action in (self.normal_colors, self.invert_colors, self.sepia_colors):
            self.color_group.addAction(action)
        (self.invert_colors if self.settings.invert_colors else
         self.sepia_colors if self.settings.sepia else self.normal_colors).setChecked(True)

        self.sidebar_action = self._action("Sidebar", "F9", self.toggle_sidebar, True)
        self.sidebar_action.setChecked(self.settings.sidebar_visible)
        self.debug_action = self._action("Debug overlay", "F12", self.toggle_debug, True)
        self.fullscreen_action = self._action("Fullscreen", "F11", self.toggle_fullscreen, True)
        self.presentation_action = self._action("Presentation", "F5", self.toggle_presentation, True)
        self.exit_presentation_action = self._action("Exit presentation", "Escape", self.toggle_presentation)
        self.exit_presentation_action.setEnabled(False)
        self.settings_action = self._action("Settings…", None, self.show_settings)
        self.ruler_action = self._action("Reading ruler", None, self.toggle_ruler, True)
        self.ruler_action.setChecked(self.settings.reading_ruler)
        self.shortcuts_action = self._action("Keyboard shortcuts", None, self.show_shortcuts)
        self.about_action = self._action("About InkPDF", None, self.show_about)

        self.tool_actions: dict[str, QAction] = {}
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        for name, label, key in TOOL_ACTIONS:
            action = self._action(label, key, lambda n=name: self.set_tool(n), True)
            action.setToolTip(f"{label} ({key})")
            self.tool_group.addAction(action)
            self.tool_actions[name] = action
        self.tool_actions["select"].setChecked(True)
        self.shapes_menu_action = self._action("Shape", None, lambda: self.set_tool("rect"))

        self.ink_action = self._action("Handwriting style…", None, self.show_ink_menu)
        self.form_action = self._action("Fill form fields…", None, self.fill_forms)
        self.ocr_action = self._action("OCR current page…", None, self.ocr_current_page)
        self.answers_action = self._action("Show written answers", None, self.toggle_answers, True)
        self.answers_action.setChecked(self.settings.show_answers)
        self.clear_answers_action = self._action("Clear my answers…", None, self.clear_answers)
        self.timer_action = self._action("Exam timer…", "T", self.show_timer)
        self.snapshot_action = self._action("Snapshot region to clipboard", None, self.snapshot_region)

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.open_action)
        self.recent_menu = file_menu.addMenu("Open recent")
        file_menu.addSeparator()
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_copy_action)
        file_menu.addAction(self.export_action)
        file_menu.addAction(self.export_png_action)
        file_menu.addAction(self.export_answers_action)
        file_menu.addAction(self.print_action)
        file_menu.addSeparator()
        file_menu.addAction(self.properties_action)
        file_menu.addSeparator()
        file_menu.addAction(self.close_tab_action)
        file_menu.addAction(self.quit_action)

        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.copy_action)
        edit_menu.addAction(self.select_all_action)
        edit_menu.addAction(self.find_action)

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.mode_continuous)
        view_menu.addAction(self.mode_single)
        view_menu.addAction(self.mode_two)
        view_menu.addAction(self.mode_book)
        view_menu.addSeparator()
        view_menu.addAction(self.zoom_in_action)
        view_menu.addAction(self.zoom_out_action)
        view_menu.addAction(self.zoom_reset_action)
        view_menu.addAction(self.fit_width_action)
        view_menu.addAction(self.fit_page_action)
        view_menu.addAction(self.rotate_action)
        view_menu.addAction(self.reset_rotation_action)
        view_menu.addSeparator()
        view_menu.addAction(self.normal_colors)
        view_menu.addAction(self.invert_colors)
        view_menu.addAction(self.sepia_colors)
        view_menu.addSeparator()
        view_menu.addAction(self.sidebar_action)
        view_menu.addAction(self.fullscreen_action)
        view_menu.addAction(self.presentation_action)
        view_menu.addAction(self.ruler_action)
        view_menu.addAction(self.debug_action)

        tools_menu = self.menuBar().addMenu("&Tools")
        for name, label, key in TOOL_ACTIONS:
            tools_menu.addAction(self.tool_actions[name])
        shape_menu = tools_menu.addMenu("Shapes")
        shape_menu.addAction(self._action("Line", None, lambda: self.set_tool("line")))
        shape_menu.addAction(self._action("Arrow", None, lambda: self.set_tool("arrow")))
        shape_menu.addAction(self._action("Rectangle", None, lambda: self.set_tool("rect")))
        shape_menu.addAction(self._action("Ellipse", None, lambda: self.set_tool("ellipse")))
        tools_menu.addSeparator()
        tools_menu.addAction(self._action("Free text…", None, lambda: self.set_tool("freetext")))
        tools_menu.addAction(self._action("Approved stamp", None, lambda: self.set_tool("stamp")))
        tools_menu.addSeparator()
        tools_menu.addAction(self.ink_action)
        tools_menu.addAction(self.form_action)
        tools_menu.addAction(self.ocr_action)
        tools_menu.addAction(self.answers_action)
        tools_menu.addAction(self.clear_answers_action)
        self.scan_questions_action = self._action("Scan answer blocks", None, self.scan_questions)
        self.split_action = self._action("Open mark scheme side by side…", "Ctrl+Shift+M", self.open_side)
        tools_menu.addAction(self.scan_questions_action)
        tools_menu.addAction(self.timer_action)
        tools_menu.addAction(self.split_action)
        tools_menu.addAction(self.snapshot_action)

        go_menu = self.menuBar().addMenu("&Go")
        go_menu.addAction(self.back_action)
        go_menu.addAction(self.forward_action)
        go_menu.addSeparator()
        go_menu.addAction(self.previous_page_action)
        go_menu.addAction(self.next_page_action)
        go_menu.addAction(self.goto_action)

        help_menu = self.menuBar().addMenu("&Help")
        help_menu.addAction(self.settings_action)
        help_menu.addAction(self.shortcuts_action)
        help_menu.addAction(self.about_action)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Main", self)
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(18, 18))
        self.addToolBar(toolbar)
        self.toolbar = toolbar
        toolbar.addAction(self.open_action)
        toolbar.addAction(self.save_action)
        toolbar.addSeparator()
        for name in ("select", "highlight", "draw", "note", "write", "edit", "eyedropper"):
            toolbar.addAction(self.tool_actions[name])
        self.ink_button = QToolButton(self)
        self.ink_button.setText("Ink")
        self.ink_button.setToolTip("Handwriting font, ink and size")
        self.ink_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.ink_button.setMenu(self.ink_menu)
        toolbar.addWidget(self.ink_button)
        toolbar.addSeparator()
        toolbar.addAction(self.previous_page_action)
        self.page_label = QLabel("– / –", self)
        self.page_label.setMinimumWidth(74)
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        toolbar.addWidget(self.page_label)
        toolbar.addAction(self.next_page_action)
        toolbar.addSeparator()
        toolbar.addAction(self.zoom_out_action)
        self.zoom_label = QLabel("100%", self)
        self.zoom_label.setMinimumWidth(48)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        toolbar.addWidget(self.zoom_label)
        toolbar.addAction(self.zoom_in_action)
        toolbar.addAction(self.fit_width_action)
        toolbar.addAction(self.fit_page_action)
        toolbar.addSeparator()
        toolbar.addAction(self.find_action)
        toolbar.addAction(self.sidebar_action)
        toolbar.addAction(self.debug_action)

    def _build_statusbar(self) -> None:
        self.status_label = QLabel("No document", self)
        self.statusBar().addWidget(self.status_label, 1)
        self.mode_label = QLabel("", self)
        self.statusBar().addPermanentWidget(self.mode_label)

    # -- documents -------------------------------------------------------
    def current_tab(self) -> DocumentTab | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, DocumentTab) else None

    def open_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open PDF", str(Path.home()), "PDF (*.pdf)")
        for path in paths:
            self.open_path(path)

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
                    if recovery is not None and len(recovery.ops) > len(sidecar.ops):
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
            if session is None:
                store.ensure_base_copy(target, current_sha)
                sha = current_sha
                base_path = target
            return sha, base_path, session
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Open PDF", f"Could not open:\n{exc}")
            return None

    def open_path(self, path: str | Path, password: str = "", page: int | None = None) -> None:
        target = Path(path).expanduser().resolve()
        if not target.exists():
            QMessageBox.warning(self, "Open PDF", f"File not found:\n{target}")
            return
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if isinstance(tab, DocumentTab) and tab.path == target:
                self.tabs.setCurrentIndex(index)
                if page:
                    tab.jump_to_page(page - 1)
                return
        prepared = self._prepare_document(target)
        if prepared is None:
            return
        sha, base_path, session = prepared
        doc_id = uuid.uuid4().hex
        tab = DocumentTab(self, self.worker, self.settings, target, doc_id, sha,
                          base_path, session)
        tab.title_changed.connect(lambda t=tab: self._update_tab_title(t))
        tab.status_changed.connect(self._refresh_status)
        tab.password_required.connect(self._ask_password)
        tab.close_requested.connect(lambda t=tab: self._close_tab_object(t))
        tab.saved.connect(lambda t=tab: self._tab_saved(t))
        index = self.tabs.addTab(tab, target.name)
        self.tabs.setCurrentIndex(index)
        if page:
            tab.opened.connect(lambda p=page, t=tab: t.jump_to_page(p - 1))
        tab.begin_open(password)
        self.settings.remember_file(str(target))
        self.settings.save()
        self._recent_menu_update()

    def open_side(self) -> None:
        paper = self.current_tab()
        if paper is None:
            self.flash("Open a paper first")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open mark scheme", str(paper.path.parent), "PDF (*.pdf)")
        if not path:
            return
        target = Path(path).expanduser().resolve()
        prepared = self._prepare_document(target)
        if prepared is None:
            return
        sha, base_path, session = prepared
        doc_id = uuid.uuid4().hex
        side_tab = DocumentTab(self, self.worker, self.settings, target, doc_id, sha,
                               base_path, session)
        side_tab.begin_open("")
        window = SideWindow(self, side_tab)
        self.side_windows.append(window)
        window.closed.connect(self._side_closed)
        window.show()
        screen = self.screen().availableGeometry()
        half = screen.width() // 2
        self.setGeometry(screen.x(), screen.y(), half, screen.height())
        window.setGeometry(screen.x() + half, screen.y(), half, screen.height())
        paper.view.page_changed.connect(
            lambda page, t=paper, other=side_tab: self._sync_page(page, other)
        )
        side_tab.view.page_changed.connect(
            lambda page, t=side_tab, other=paper: self._sync_page(page, other)
        )
        side_tab.opened.connect(lambda: side_tab.view.go_to_page(paper.view.current_page))
        self.settings.save()

    def _sync_page(self, page: int, target: DocumentTab) -> None:
        if not self.settings.synced_scroll or self._sync_guard:
            return
        self._sync_guard = True
        try:
            target.view.go_to_page(page)
        finally:
            self._sync_guard = False

    def _side_closed(self, window: SideWindow) -> None:
        if window in self.side_windows:
            self.side_windows.remove(window)

    def _update_tab_title(self, tab: DocumentTab) -> None:
        index = self.tabs.indexOf(tab)
        if index < 0:
            return
        title = tab.meta.get("title") or tab.path.name
        if len(title) > 36:
            title = title[:35] + "…"
        self.tabs.setTabText(index, title)
        self.tabs.setTabToolTip(index, str(tab.path))

    def _tab_saved(self, tab: DocumentTab) -> None:
        self._update_tab_title(tab)
        self.settings.save()

    def _ask_password(self, tab: DocumentTab) -> None:
        password, ok = QInputDialog.getText(self, "Password required",
                                            f"{tab.path.name} is encrypted.\nPassword:",
                                            echo=QInputDialog.EchoMode.Password)
        if ok and password:
            tab.retry_password(password)
        else:
            self._close_tab_object(tab)

    def close_current_tab(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            self.close_tab(self.tabs.indexOf(tab))

    def close_tab(self, index: int) -> None:
        tab = self.tabs.widget(index)
        if isinstance(tab, DocumentTab):
            self._close_tab_object(tab)

    def _close_tab_object(self, tab: DocumentTab) -> None:
        index = self.tabs.indexOf(tab)
        tab.shutdown()
        if index >= 0:
            self.tabs.removeTab(index)
        tab.deleteLater()
        self._refresh_status()

    def next_tab(self) -> None:
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % max(1, self.tabs.count()))

    # -- worker routing --------------------------------------------------
    def _route_result(self, kind: str, payload: Any) -> None:
        doc_id = payload.get("doc_id") if isinstance(payload, dict) else None
        matched = False
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if isinstance(tab, DocumentTab) and (doc_id is None or tab.doc_id == doc_id):
                try:
                    tab.handle_result(kind, payload)
                except Exception:
                    traceback.print_exc()
                    self.flash(f"Error handling {kind}; see terminal")
                matched = True
        for window in self.side_windows:
            if doc_id is None or window.tab.doc_id == doc_id:
                try:
                    window.tab.handle_result(kind, payload)
                except Exception:
                    traceback.print_exc()
                    self.flash(f"Error handling {kind}; see terminal")
                matched = True
        if kind == "job_error" and not matched:
            self.flash(f"PDF worker error: {payload.get('message', '')}")

    # -- current document actions ---------------------------------------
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

    def show_find(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.find_bar.open()

    def goto_page_dialog(self) -> None:
        tab = self.current_tab()
        if tab is None or tab.page_count == 0:
            return
        page, ok = QInputDialog.getInt(self, "Go to page", "Page:",
                                       tab.view.current_page + 1, 1, tab.page_count)
        if ok:
            tab.jump_to_page(page - 1)

    def next_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.jump_to_page(tab.view.current_page + 1)

    def previous_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.jump_to_page(tab.view.current_page - 1)

    def history_back(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.history_back()

    def history_forward(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.history_forward()

    def rotate_view(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.rotate_view()
            tab.view.fit_page()

    def reset_view_rotation(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.reset_view_rotation()
            tab.view.fit_page()

    def zoom_in(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.zoom_in()

    def zoom_out(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.zoom_out()

    def zoom_reset(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.set_zoom(1.0)

    def fit_width(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.fit_width()

    def fit_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.fit_page()

    def set_page_mode(self, mode: str) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.set_mode(mode)
            self.settings.page_mode = mode
            self._check_mode(mode)

    def _check_mode(self, mode: str) -> None:
        mapping = {"continuous": self.mode_continuous, "single": self.mode_single,
                   "two": self.mode_two, "book": self.mode_book}
        action = mapping.get(mode)
        if action is not None:
            action.setChecked(True)

    def set_color_mode(self, mode: str) -> None:
        self.settings.invert_colors = mode == "invert"
        self.settings.sepia = mode == "sepia"
        tab = self.current_tab()
        if tab is not None:
            tab.view.set_color_mode(mode)
        self.settings.save()
        self._refresh_status()

    def toggle_sidebar(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.toggle_sidebar()
        else:
            self.settings.sidebar_visible = not self.settings.sidebar_visible
        self.sidebar_action.setChecked(self.settings.sidebar_visible)

    def toggle_debug(self) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        enabled = not tab.view.debug_overlay
        tab.view.set_debug_overlay(enabled)
        self.debug_action.setChecked(enabled)
        if enabled:
            for page in tab.view.visible_page_indices():
                tab.request_lines(page)
                tab.ensure_page_data(page)

    def set_tool(self, name: str) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        tab.set_tool_name(name)
        action = self.tool_actions.get(name)
        if action is not None:
            action.setChecked(True)
        self._refresh_status()

    def show_properties(self) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        meta = tab.meta or {}
        rows = [
            ("File", str(tab.path)),
            ("Title", meta.get("title", "")),
            ("Author", meta.get("author", "")),
            ("Subject", meta.get("subject", "")),
            ("Keywords", meta.get("keywords", "")),
            ("Creator", meta.get("creator", "")),
            ("Producer", meta.get("producer", "")),
            ("Pages", str(tab.page_count)),
            ("Encrypted", "Yes" if tab.encrypted else "No"),
        ]
        QMessageBox.information(self, "Document properties",
                                "\n".join(f"{name}: {value}" for name, value in rows))

    def show_ink_menu(self) -> None:
        self.ink_menu.popup(self.mapToGlobal(self.rect().center()))

    def _ink_font(self, path: str) -> None:
        self.settings.handwriting_font = path
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style()
        self.settings.save()

    def _ink_color(self, color: str) -> None:
        self.settings.handwriting_color = color
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style()
        self.settings.save()

    def _ink_size(self, size: float) -> None:
        self.settings.handwriting_size = float(size)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style()
        self.settings.save()

    def _ink_realism(self, enabled: bool) -> None:
        self.settings.handwriting_realism = bool(enabled)
        self.settings.save()

    def toggle_answers(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.set_answers_visible(not tab.answers_visible)
        self.answers_action.setChecked(self.current_tab().answers_visible if self.current_tab() else True)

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

    def show_timer(self) -> None:
        tab = self.current_tab()
        if tab is not None and hasattr(tab, "toggle_timer"):
            tab.toggle_timer()
        else:
            self.flash("Open a document first")

    def toggle_ruler(self) -> None:
        self.settings.reading_ruler = not self.settings.reading_ruler
        self.ruler_action.setChecked(self.settings.reading_ruler)
        tab = self.current_tab()
        if tab is not None:
            tab.view.viewport().update()
        self.settings.save()

    def show_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            dialog.apply()
            self.ruler_action.setChecked(self.settings.reading_ruler)
            self.answers_action.setChecked(self.settings.show_answers)
            tab = self.current_tab()
            if tab is not None:
                tab.view.cache.max_bytes = self.settings.cache_mb * 1024 * 1024
                tab.view.set_mode(self.settings.page_mode)
                tab.set_answers_visible(self.settings.show_answers)
                if tab.timer_overlay is not None:
                    tab.timer_overlay.minutes = self.settings.timer_minutes
                    tab.timer_overlay.reset()
                tab.view.viewport().update()
            self._check_mode(self.settings.page_mode)

    def show_shortcuts(self) -> None:
        text = (
            "W write   S select   H highlight   U underline   X strikeout\n"
            "N note   D draw   E edit text   I eyedropper   T exam timer\n"
            "Ctrl+F find   Ctrl+G go to page   Ctrl+S save   Ctrl+E export\n"
            "Ctrl+Z undo   Ctrl+Shift+Z redo   Ctrl+Tab next tab\n"
            "F5 presentation   F9 sidebar   F11 fullscreen   F12 debug overlay\n"
            "Ctrl+scroll zoom   Ctrl+= / Ctrl+- zoom   Ctrl+0 actual size\n"
            "Ctrl+1 fit width   Ctrl+2 fit page   Alt+Left/Right history"
        )
        QMessageBox.information(self, "Keyboard shortcuts", text)

    def show_about(self) -> None:
        QMessageBox.about(
            self, "About InkPDF",
            "<b>InkPDF</b><br>A fast PDF reader with direct handwriting and "
            "style-matched text editing.<br><br>PyQt6 + PyMuPDF.",
        )

    # -- tab/status updates ---------------------------------------------
    def _tab_changed(self, index: int) -> None:
        tab = self.current_tab()
        if tab is not None:
            self._check_mode(tab.view.mode)
            self.sidebar_action.setChecked(tab.sidebar.isVisible())
            self.debug_action.setChecked(tab.view.debug_overlay)
            action = self.tool_actions.get(tab.tool_name)
            if action is not None:
                action.setChecked(True)
        self._refresh_status()

    def _refresh_status(self) -> None:
        tab = self.current_tab()
        if tab is None:
            self.status_label.setText("No document")
            self.page_label.setText("– / –")
            self.zoom_label.setText("100%")
            self.mode_label.setText("")
            return
        self.status_label.setText(tab.status_text())
        page = tab.view.current_page + 1 if tab.page_count else 0
        self.page_label.setText(f"{page} / {tab.page_count}")
        self.zoom_label.setText(f"{int(round(tab.view.zoom * 100))}%")
        self.mode_label.setText(f"{tab.view.mode}  ·  {tab.tool_name}")
        action = self.tool_actions.get(tab.tool_name)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        self._update_tool_shortcuts()
        self._update_tab_title(tab)

    def _update_tool_shortcuts(self) -> None:
        tab = self.current_tab()
        focus = QApplication.focusWidget()
        typing = tab is not None and tab.is_typing()
        text_focus = isinstance(focus, (QLineEdit, QTextEdit)) if focus is not None else False
        for name, action in self.tool_actions.items():
            action.setEnabled(not typing and not text_focus)
        # Select stays clickable as the emergency exit from a writing run,
        # but its single-letter shortcut must be dead while text is being typed.
        select_action = self.tool_actions["select"]
        select_action.setEnabled(True)
        select_action.setShortcut(QKeySequence() if (typing or text_focus) else QKeySequence("S"))
        self.timer_action.setEnabled(not typing and not text_focus)

    def _focus_changed(self, old: QWidget | None, new: QWidget | None) -> None:
        QTimer.singleShot(0, self._update_tool_shortcuts)

    def _recent_menu_update(self) -> None:
        self.recent_menu.clear()
        existing = {str(t.path) for i in range(self.tabs.count())
                    if isinstance((t := self.tabs.widget(i)), DocumentTab)}
        for path in self.settings.last_files[: self.settings.recent_limit]:
            if path in existing:
                continue
            self.recent_menu.addAction(Path(path).name,
                                       lambda p=path: self.open_path(p))
        if self.recent_menu.isEmpty():
            empty = self.recent_menu.addAction("No recent files")
            empty.setEnabled(False)

    # -- window chrome ---------------------------------------------------
    def flash(self, text: str) -> None:
        self.statusBar().showMessage(text, 5000)

    def toggle_fullscreen(self) -> None:
        if self.fullscreen:
            self.showNormal()
        else:
            self.showFullScreen()
        self.fullscreen = not self.fullscreen
        self.fullscreen_action.setChecked(self.fullscreen)

    def toggle_presentation(self) -> None:
        tab = self.current_tab()
        if not self.presentation:
            self._presentation_state = {
                "sidebar": tab.sidebar.isVisible() if tab else False,
                "mode": tab.view.mode if tab else "continuous",
                "zoom": tab.view.zoom if tab else 1.0,
            }
            self.presentation = True
            self.presentation_action.setChecked(True)
            self.exit_presentation_action.setEnabled(True)
            self.menuBar().hide()
            self.toolbar.hide()
            self.statusBar().hide()
            self.tabs.tabBar().hide()
            if tab is not None:
                tab.sidebar.hide()
                tab.view.set_mode("single")
                tab.view.fit_page()
            self.showFullScreen()
        else:
            self.presentation = False
            self.presentation_action.setChecked(False)
            self.exit_presentation_action.setEnabled(False)
            self.menuBar().show()
            self.toolbar.show()
            self.statusBar().show()
            self.tabs.tabBar().show()
            if tab is not None:
                state = self._presentation_state
                tab.sidebar.setVisible(bool(state.get("sidebar", True)))
                tab.view.set_mode(str(state.get("mode", "continuous")))
                tab.view.set_zoom(float(state.get("zoom", 1.0)))
            if not self.fullscreen:
                self.showNormal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self.presentation:
            self.toggle_presentation()
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.open_path(url.toLocalFile())
        event.acceptProposedAction()

    def closeEvent(self, event) -> None:
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if isinstance(tab, DocumentTab):
                tab.shutdown()
        for window in list(self.side_windows):
            window.tab.shutdown()
            window.close()
        self.settings.save()
        self.worker.stop()
        self.worker.wait(3000)
        event.accept()

    # -- forms (used by the form filler milestone) -----------------------
    def register_form_callback(self, doc_id: str,
                               callback: Callable[[list[dict]], None]) -> int:
        token = self._next_form_token
        self._next_form_token += 1
        self._form_callbacks[(doc_id, token)] = callback
        return token

    def consume_form_callback(self, doc_id: str, token: int) -> Callable | None:
        return self._form_callbacks.pop((doc_id, token), None)
