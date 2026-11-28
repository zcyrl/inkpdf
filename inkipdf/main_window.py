"""Main window: tabs, menus, toolbar, status bar and document lifecycle."""

from __future__ import annotations

import traceback
import uuid
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer
from PyQt6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QFont,
                         QIcon, QKeySequence)
from PyQt6.QtWidgets import (QAbstractSpinBox, QApplication, QColorDialog, QComboBox, QFrame,
                             QDoubleSpinBox, QFileDialog, QHBoxLayout, QInputDialog,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMainWindow, QMenu, QMessageBox, QPushButton,
                             QSizePolicy, QStatusBar, QTextEdit, QToolBar,
                             QToolButton, QVBoxLayout, QWidget)

from . import fonts_ui
from . import icons
from .document_tab import DocumentTab
from .flow_layout import FlowLayout
from .glass import ProgressiveBlurOverlay, TabArea
from .ink_menu import InkMenu
from .pdf_thread import PdfWorker
from .session import store
from .session.store import SessionData
from .settings import Settings
from .settings_dialog import SettingsDialog
from .split_window import SideWindow
from .ui_theme import THEMES, active_theme, apply_theme, get_theme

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


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, worker: PdfWorker) -> None:
        super().__init__()
        self.setObjectName("inkMainWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.settings = settings
        self.worker = worker
        self.setWindowTitle("InkPDF")
        icon = QApplication.windowIcon()
        if icon.isNull():
            icons_dir = Path(__file__).resolve().parent / "assets" / "icons"
            svg_icon = icons_dir / "inkpdf.svg"
            png_icon = icons_dir / "inkpdf.png"
            if svg_icon.exists():
                icon = QIcon(str(svg_icon))
            elif png_icon.exists():
                icon = QIcon(str(png_icon))
            else:
                icon = QIcon.fromTheme("inkpdf")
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
        self._side_links: dict[SideWindow, list[tuple[Any, Any]]] = {}
        self._sync_guard = False
        self._build_tabs()
        self.ink_menu = InkMenu(settings, self)
        self.ink_menu.font_selected.connect(self._ink_font)
        self.ink_menu.color_selected.connect(self._ink_color)
        self.ink_menu.size_changed.connect(self._ink_size)
        self.ink_menu.realism_changed.connect(self._ink_realism)
        self._build_actions()
        self._build_menus()
        self._build_header()
        self._build_toolbar()
        self._build_statusbar()
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.setInterval(4000)
        self._flash_timer.timeout.connect(self._refresh_status)
        self._layout_chrome()
        self._recent_menu_update()
        self.worker.result.connect(self._route_result)
        QApplication.instance().focusChanged.connect(self._focus_changed)
        QTimer.singleShot(200, self._refresh_status)

    # -- construction ----------------------------------------------------
    def _build_tabs(self) -> None:
        self._root = QWidget(self)
        self._root.setObjectName("inkRoot")
        self._root.setAutoFillBackground(False)
        self._root.installEventFilter(self)
        self.setCentralWidget(self._root)

        self.tabs = TabArea(self._root)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.tabBar().setVisible(False)
        self._stack = self.tabs.stackWidget()
        self._stack.setParent(self._root)

        self._welcome = self._build_welcome()

        self._top_blur = ProgressiveBlurOverlay("top", self.current_tab, self._root)
        self._bottom_blur = ProgressiveBlurOverlay("bottom", self.current_tab, self._root)

        self._top_chrome = QWidget(self._root)
        self._top_chrome.setObjectName("topChrome")
        self._top_layout = QVBoxLayout(self._top_chrome)
        self._top_layout.setContentsMargins(0, 0, 0, 3)
        self._top_layout.setSpacing(0)

        self._bottom_chrome = QWidget(self._root)
        self._bottom_chrome.setObjectName("bottomChrome")
        self._bottom_layout = QVBoxLayout(self._bottom_chrome)
        self._bottom_layout.setContentsMargins(0, 0, 0, 0)
        self._bottom_layout.setSpacing(0)
        self._statusbar = QStatusBar(self._bottom_chrome)
        self._bottom_layout.addWidget(self._statusbar)

    def _build_welcome(self) -> QWidget:
        panel = QWidget(self._root)
        panel.setObjectName("welcomePanel")
        panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(32, 120, 32, 64)
        outer.setSpacing(14)
        outer.addStretch(1)

        card = QWidget(panel)
        card.setObjectName("welcomeCard")
        card.setMaximumWidth(520)
        card.setMinimumWidth(360)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 26, 28, 24)
        card_layout.setSpacing(12)

        title = QLabel("InkPDF", card)
        title.setStyleSheet("font-size: 26px; font-weight: 700;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(title)

        subtitle = QLabel(
            "Fast PDF reader with Direct-Write handwriting, annotations and style-matched text editing.",
            card,
        )
        subtitle.setWordWrap(True)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(subtitle)

        open_btn = QPushButton("Open PDF…  (Ctrl+O)", card)
        open_btn.setDefault(True)
        open_btn.setMinimumHeight(36)
        open_btn.clicked.connect(self.open_dialog)
        card_layout.addWidget(open_btn)

        hint = QLabel("Or drag and drop any PDF file onto this window.", card)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(hint)

        self._welcome_recent_label = QLabel("Recent files", card)
        self._welcome_recent_label.setStyleSheet("font-weight: 600; margin-top: 8px;")
        card_layout.addWidget(self._welcome_recent_label)

        self._welcome_recent = QListWidget(card)
        self._welcome_recent.setMaximumHeight(200)
        self._welcome_recent.itemClicked.connect(self._open_welcome_recent)
        self._welcome_recent.itemActivated.connect(self._open_welcome_recent)
        card_layout.addWidget(self._welcome_recent)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)
        self._style_welcome(panel)
        return panel

    def _style_welcome(self, panel: QWidget) -> None:
        theme = active_theme()
        panel.setStyleSheet(
            f"QWidget#welcomePanel {{ background: {theme.dialog_bg}; }}"
            f"QWidget#welcomeCard {{ background: {theme.panel}; border: 1px solid {theme.border_strong}; border-radius: 14px; }}"
        )

    def _open_welcome_recent(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self.open_path(str(path))

    def statusBar(self) -> QStatusBar:  # type: ignore[override]
        return self._statusbar

    def _update_tab_bar_visibility(self) -> None:
        """Show floating oval tabs whenever at least one document is open."""
        has_tabs = self.tabs.count() > 0
        self.tabs.tabBar().setVisible(has_tabs and not self.presentation)
        if hasattr(self, "_welcome"):
            self._welcome.setVisible(not has_tabs)
        self._layout_chrome()

    def _action(self, text: str, shortcut: str | QKeySequence | list[str] | None = None,
                slot: Callable | None = None, checkable: bool = False) -> QAction:
        action = QAction(text, self)
        if shortcut:
            if isinstance(shortcut, list):
                action.setShortcuts([QKeySequence(item) for item in shortcut])
            else:
                action.setShortcut(shortcut if isinstance(shortcut, QKeySequence) else QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            self.addAction(action)
        if slot is not None:
            action.triggered.connect(lambda checked=False: slot())
        action.setCheckable(checkable)
        return action

    def _build_actions(self) -> None:
        self.open_action = self._action("Open…", "Ctrl+O", self.open_dialog)
        self.save_action = self._action("Save", "Ctrl+S", self.save_current)
        self.save_copy_action = self._action("Save a copy…", "Ctrl+Shift+S", self.save_copy_current)
        self.print_action = self._action("Print…", "Ctrl+P", self.print_current)
        self.export_action = self._action("Export flattened PDF…", "Ctrl+Shift+E", self.save_copy_current)
        self.export_png_action = self._action("Export pages as PNG…", None, self.export_png_current)
        self.export_answers_action = self._action("Export answers only…", None, self.export_answers_current)
        self.close_tab_action = self._action("Close tab", "Ctrl+W", self.close_current_tab)
        self.next_tab_action = self._action("Next tab", "Ctrl+Tab", self.next_tab)
        self.prev_tab_action = self._action("Previous tab", "Ctrl+Shift+Tab", self.previous_tab)
        self.quit_action = self._action("Quit", "Ctrl+Q", self.close)
        self.properties_action = self._action("Document properties…", None, self.show_properties)

        self.undo_action = self._action("Undo", "Ctrl+Z", self.undo_current)
        self.redo_action = self._action("Redo", "Ctrl+Shift+Z", self.redo_current)
        self.redo_action.setShortcuts([QKeySequence("Ctrl+Shift+Z"), QKeySequence("Ctrl+Y")])
        self.copy_action = self._action("Copy", "Ctrl+C", self.copy_current)
        self.select_all_action = self._action("Select all text", "Ctrl+A", self.select_all_current)
        self.find_action = self._action("Find…", "Ctrl+F", self.show_find)
        self.goto_action = self._action("Go to page…", "Ctrl+G", self.goto_page_dialog)
        self.insert_page_action = self._action(
            "Insert blank page…", "Ctrl+Shift+N", self.insert_blank_page
        )
        self.delete_page_action = self._action(
            "Delete current page…", None, self.delete_current_page
        )
        self.next_page_action = self._action("Next page", "Ctrl+Down", self.next_page)
        self.previous_page_action = self._action("Previous page", "Ctrl+Up", self.previous_page)
        self.back_action = self._action("Back", "Alt+Left", self.history_back)
        self.forward_action = self._action("Forward", "Alt+Right", self.history_forward)

        self.zoom_in_action = self._action("Zoom in", ["Ctrl+=", "Ctrl++"], self.zoom_in)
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

        self.sidebar_action = self._action("Sidebar", ["F9", "Ctrl+\\"], self.toggle_sidebar, True)
        self.sidebar_action.setChecked(self.settings.sidebar_visible)
        self.debug_action = self._action("Show detected answer lines", ["Ctrl+Shift+L", "F12"], self.toggle_debug, True)
        self.fullscreen_action = self._action("Fullscreen", "F11", self.toggle_fullscreen, True)
        self.presentation_action = self._action("Presentation", "F5", self.toggle_presentation, True)
        self.exit_presentation_action = self._action("Exit presentation", "Escape", self.toggle_presentation)
        self.exit_presentation_action.setEnabled(False)
        self.settings_action = self._action("Settings…", None, self.show_settings)
        self.ruler_action = self._action("Reading ruler", None, self.toggle_ruler, True)
        self.ruler_action.setChecked(self.settings.reading_ruler)
        self.shortcuts_action = self._action("Keyboard shortcuts", ["F1", "Ctrl+/"], self.show_shortcuts)
        self.palette_action = self._action("Command palette…", ["Ctrl+K", "Ctrl+Shift+P"], self.show_palette)
        self.about_action = self._action("About InkPDF", None, self.show_about)

        self.tool_actions: dict[str, QAction] = {}
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        for name, label, key in TOOL_ACTIONS:
            action = self._action(label, key, lambda n=name: self.set_tool(n), True)
            action.setToolTip(f"{label} ({key})")
            icon_name = TOOL_ICONS.get(name)
            if icon_name:
                icons.set_icon(action, icon_name)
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
        self.timer_action = self._action("Exam timer…", "Ctrl+T", self.show_timer)
        self.word_count_action = self._action("Word count…", None, self.show_word_count)
        self.snapshot_action = self._action("Snapshot region to clipboard", None, self.snapshot_region)
        self.freetext_action = self._action("Free text…", None, lambda: self.set_tool("freetext"))
        self.stamp_action = self._action("Quick stamp", None, lambda: self.set_tool("stamp"))

        self.theme_actions: dict[str, QAction] = {}
        self.theme_group = QActionGroup(self)
        self.theme_group.setExclusive(True)
        for theme_id, theme in THEMES.items():
            action = self._action(theme.name, None,
                                  lambda n=theme_id: self.apply_theme_choice(n), True)
            self.theme_group.addAction(action)
            self.theme_actions[theme_id] = action
        fallback = self.theme_actions.get(self.settings.theme) or self.theme_actions["light-mocha"]
        fallback.setChecked(True)

        icons.set_icon(self.open_action, "open")
        icons.set_icon(self.save_action, "save")
        icons.set_icon(self.undo_action, "undo")
        icons.set_icon(self.redo_action, "redo")
        icons.set_icon(self.sidebar_action, "sidebar")
        icons.set_icon(self.find_action, "find")
        icons.set_icon(self.fullscreen_action, "fullscreen")
        icons.set_icon(self.settings_action, "settings")
        icons.set_icon(self.freetext_action, "write")
        icons.set_icon(self.stamp_action, "marks")
        icons.set_icon(self.snapshot_action, "select")

    def _build_menus(self) -> None:
        self.app_menu = QMenu("Menu", self)
        file_menu = self.app_menu.addMenu("&File")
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

        edit_menu = self.app_menu.addMenu("&Edit")
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.copy_action)
        edit_menu.addAction(self.select_all_action)
        edit_menu.addAction(self.find_action)

        page_menu = self.app_menu.addMenu("&Page")
        page_menu.addAction(self.insert_page_action)
        page_menu.addAction(self.delete_page_action)

        view_menu = self.app_menu.addMenu("&View")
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
        theme_menu = QMenu("Theme", self)
        for action in self.theme_actions.values():
            theme_menu.addAction(action)
        self.theme_menu = theme_menu
        view_menu.addMenu(theme_menu)

        tools_menu = self.app_menu.addMenu("&Tools")
        for name, label, key in TOOL_ACTIONS:
            tools_menu.addAction(self.tool_actions[name])
        shape_menu = tools_menu.addMenu("Shapes")
        shape_menu.addAction(self._action("Line", None, lambda: self.set_tool("line")))
        shape_menu.addAction(self._action("Arrow", None, lambda: self.set_tool("arrow")))
        shape_menu.addAction(self._action("Rectangle", None, lambda: self.set_tool("rect")))
        shape_menu.addAction(self._action("Ellipse", None, lambda: self.set_tool("ellipse")))
        tools_menu.addSeparator()
        tools_menu.addAction(self.freetext_action)
        tools_menu.addAction(self.stamp_action)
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
        tools_menu.addAction(self.word_count_action)
        tools_menu.addAction(self.split_action)
        tools_menu.addAction(self.snapshot_action)

        go_menu = self.app_menu.addMenu("&Go")
        go_menu.addAction(self.back_action)
        go_menu.addAction(self.forward_action)
        go_menu.addSeparator()
        go_menu.addAction(self.previous_page_action)
        go_menu.addAction(self.next_page_action)
        go_menu.addAction(self.goto_action)

        help_menu = self.app_menu.addMenu("&Help")
        help_menu.addAction(self.settings_action)
        help_menu.addAction(self.palette_action)
        help_menu.addAction(self.shortcuts_action)
        help_menu.addAction(self.about_action)

    def _build_header(self) -> None:
        """Top bar: menu, quick actions, centred document title, utilities."""
        header = QToolBar("Header", self._top_chrome)
        header.setObjectName("headerBar")
        header.setMovable(False)
        header.setIconSize(QSize(18, 18))
        self._top_layout.addWidget(header)
        self.header_bar = header

        self.menu_button = QToolButton(self)
        self.menu_button.setObjectName("menuButton")
        self.menu_button.setToolTip("Menu")
        self.menu_button.setIconSize(QSize(18, 18))
        icons.set_icon(self.menu_button, "menu")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_button.setMenu(self.app_menu)
        header.addWidget(self.menu_button)

        header.addAction(self.sidebar_action)
        header.addAction(self.undo_action)
        header.addAction(self.redo_action)
        header.addSeparator()
        header.addAction(self.open_action)
        header.addAction(self.save_action)

        left_spacer = QWidget(self)
        left_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        header.addWidget(left_spacer)
        self.doc_title = QLabel("InkPDF", self)
        self.doc_title.setObjectName("docTitle")
        self._title_action = header.addWidget(self.doc_title)
        right_spacer = QWidget(self)
        right_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        header.addWidget(right_spacer)

        self._header_tail_action = header.addAction(self.find_action)
        theme_button = QToolButton(self)
        theme_button.setToolTip("Colour theme")
        theme_button.setIconSize(QSize(18, 18))
        icons.set_icon(theme_button, "theme")
        theme_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        theme_button.setMenu(self.theme_menu)
        header.addWidget(theme_button)
        header.addAction(self.fullscreen_action)
        header.addAction(self.settings_action)

    def _build_toolbar(self) -> None:
        """Wrapping tools row: reflows onto extra lines instead of collapsing."""
        row = QWidget(self._top_chrome)
        row.setObjectName("toolsBar")
        flow = FlowLayout(row, spacing=1)
        flow.setContentsMargins(6, 3, 6, 3)
        self.toolbar = row
        # Tools live in one rounded "pill" centred in the header; the second
        # row only appears with the writing-format controls (Write/Edit).
        self.tool_pill = QFrame(self.header_bar)
        self.tool_pill.setObjectName("toolPill")
        pill_layout = QHBoxLayout(self.tool_pill)
        pill_layout.setContentsMargins(4, 2, 4, 2)
        pill_layout.setSpacing(1)
        self._tool_pill_layout = pill_layout
        for name in ("scroll", "select", "highlight", "draw", "note", "write", "edit",
                     "eyedropper", "eraser"):
            button = QToolButton(self.tool_pill)
            button.setDefaultAction(self.tool_actions[name])
            button.setIconSize(QSize(18, 18))
            if name == "highlight":
                hl_menu = QMenu(self)
                for hlabel, hhex in (
                    ("Yellow highlight", "#ffe028"),
                    ("Green highlight", "#78eb78"),
                    ("Pink highlight", "#ff78be"),
                    ("Blue highlight", "#5ab4ff"),
                    ("Orange highlight", "#ffa03c"),
                ):
                    hl_menu.addAction(hlabel, lambda checked=False, c=hhex: self._set_highlight_color(c))
                hl_menu.addSeparator()
                hl_menu.addAction("Underline tool (U)", lambda: self.set_tool("underline"))
                hl_menu.addAction("Strikeout tool (X)", lambda: self.set_tool("strikeout"))
                hl_menu.addAction("Squiggly tool", lambda: self.set_tool("squiggly"))
                button.setMenu(hl_menu)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            elif name == "draw":
                pen_menu = QMenu(self)
                for plabel, phex in (
                    ("Black ink", "#141418"),
                    ("Cobalt blue", "#1a3fb5"),
                    ("Crimson red", "#dc3232"),
                    ("Forest green", "#15803d"),
                ):
                    pen_menu.addAction(plabel, lambda checked=False, c=phex: self._set_pen_color(c))
                pen_menu.addAction("Custom pen color…", self._pick_pen_color)
                pen_menu.addSeparator()
                for wlabel, pw in (("Fine (1.0 pt)", 1.0), ("Normal (2.0 pt)", 2.0),
                                   ("Medium (3.5 pt)", 3.5), ("Bold (5.5 pt)", 5.5)):
                    pen_menu.addAction(wlabel, lambda checked=False, w=pw: self._set_pen_width(w))
                button.setMenu(pen_menu)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            pill_layout.addWidget(button)

        # Direct Writing Font & Size Controls
        format_start = flow.count()
        self.font_combo = QComboBox(self)
        self.font_combo.setMinimumWidth(128)
        self.font_combo.setMaximumWidth(156)
        self.font_combo.setToolTip("Writing font family")
        self._toolbar_fonts = fonts_ui.discover_handwriting_fonts()
        current_font = str(self.settings.handwriting_font)
        selected_font_idx = 0
        for idx, (family, path) in enumerate(self._toolbar_fonts):
            reg = fonts_ui.register_font(path)
            self.font_combo.addItem(family, path)
            item_font = QFont(reg)
            item_font.setPixelSize(15)
            self.font_combo.setItemData(idx, item_font, Qt.ItemDataRole.FontRole)
            if current_font and Path(current_font) == Path(path):
                selected_font_idx = idx
        self.font_combo.setCurrentIndex(selected_font_idx)
        self.font_combo.currentIndexChanged.connect(self._on_toolbar_font_changed)
        flow.addWidget(self.font_combo)

        self.size_down_btn = QToolButton(self)
        self.size_down_btn.setText("A−")
        self.size_down_btn.setToolTip("Decrease writing size (-1 pt)")
        self.size_down_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        self.size_down_btn.clicked.connect(lambda: self._step_ink_size(-1.0))
        flow.addWidget(self.size_down_btn)

        self.size_spin = QDoubleSpinBox(self)
        self.size_spin.setRange(6.0, 72.0)
        self.size_spin.setDecimals(1)
        self.size_spin.setSingleStep(1.0)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setFixedWidth(68)
        self.size_spin.setToolTip("Writing font size (pt)")
        self.size_spin.setValue(
            float(self.settings.handwriting_size) if self.settings.handwriting_size > 0 else 14.0
        )
        self.size_spin.valueChanged.connect(self._on_toolbar_size_changed)
        flow.addWidget(self.size_spin)

        self.size_up_btn = QToolButton(self)
        self.size_up_btn.setText("A+")
        self.size_up_btn.setToolTip("Increase writing size (+1 pt)")
        self.size_up_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        self.size_up_btn.clicked.connect(lambda: self._step_ink_size(1.0))
        flow.addWidget(self.size_up_btn)

        # Word-style Font Formatting: Bold, Italic, Underline, Strikethrough
        self.format_buttons: dict[str, QToolButton] = {}
        for fkey, icon_name, tip, settings_attr in (
            ("bold", "bold", "Bold (Ctrl+B)", "handwriting_bold"),
            ("italic", "italic", "Italic (Ctrl+I)", "handwriting_italic"),
            ("underline", "underline", "Underline (Ctrl+U)", "handwriting_underline"),
            ("strikeout", "strikeout", "Strikethrough", "handwriting_strikeout"),
        ):
            fbtn = QToolButton(self)
            fbtn.setCheckable(True)
            fbtn.setChecked(bool(getattr(self.settings, settings_attr, False)))
            fbtn.setToolTip(tip)
            fbtn.setIconSize(QSize(16, 16))
            fbtn.setFixedSize(28, 28)
            fbtn.setStyleSheet("QToolButton { padding: 3px; }")
            icons.set_icon(fbtn, icon_name)
            fbtn.clicked.connect(lambda checked=False, k=fkey: self._toggle_write_format(k, checked))
            self.format_buttons[fkey] = fbtn
            flow.addWidget(fbtn)

        self.color_buttons: dict[str, QToolButton] = {}
        for cname, chex in (
            ("Blue", "#1a3fb5"),
            ("Black", "#111114"),
            ("Graphite", "#55565c"),
            ("Red", "#c81e1e"),
            ("Green", "#15803d"),
        ):
            cbtn = QToolButton(self)
            cbtn.setFixedSize(22, 22)
            cbtn.setToolTip(f"{cname} ink")
            cbtn.clicked.connect(lambda checked=False, c=chex: self._ink_color(c))
            self.color_buttons[chex.lower()] = cbtn
            flow.addWidget(cbtn)
        self.custom_color_btn = QToolButton(self)
        self.custom_color_btn.setFixedSize(22, 22)
        self.custom_color_btn.setText("+")
        self.custom_color_btn.setToolTip("Custom ink color…")
        self.custom_color_btn.clicked.connect(self._pick_custom_ink_color)
        flow.addWidget(self.custom_color_btn)
        self._update_color_swatch_styles()

        # Text Highlight / Paper Whiteout Shading
        self.text_highlight_btn = QToolButton(self)
        self.text_highlight_btn.setToolTip("Text background shading / paper whiteout")
        self.text_highlight_btn.setIconSize(QSize(18, 18))
        self.text_highlight_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.text_highlight_btn, "highlight_fill")
        th_menu = QMenu(self)
        for label, hhex in (
            ("No background", ""),
            ("Paper whiteout (mask underlying print)", "#ffffff"),
            ("Soft yellow", "#fff3a3"),
            ("Mint green", "#d1fae5"),
            ("Sky blue", "#dbeafe"),
            ("Rose pink", "#fce7f3"),
        ):
            th_menu.addAction(label, lambda checked=False, c=hhex: self._set_text_highlight(c))
        th_menu.addSeparator()
        th_menu.addAction("Custom shading color…", self._pick_text_highlight_color)
        self.text_highlight_btn.setMenu(th_menu)
        self.text_highlight_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        flow.addWidget(self.text_highlight_btn)

        self.ink_button = QToolButton(self)
        self.ink_button.setToolTip("More handwriting options, custom color & realism")
        self.ink_button.setIconSize(QSize(18, 18))
        self.ink_button.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.ink_button, "ink")
        self.ink_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.ink_button.setMenu(self.ink_menu)
        flow.addWidget(self.ink_button)
        flow.addWidget(self._bar_separator(row))

        # Word-style Paragraph & Insert Controls
        self.align_btn = QToolButton(self)
        self.align_btn.setToolTip("Text alignment (Left / Center / Right)")
        self.align_btn.setIconSize(QSize(18, 18))
        self.align_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        cur_align = getattr(self.settings, "handwriting_align", "left")
        icons.set_icon(self.align_btn, f"align_{cur_align}" if cur_align in {"left", "center", "right"} else "align_left")
        align_menu = QMenu(self)
        for label, mode in (("Align Left", "left"), ("Align Center", "center"), ("Align Right", "right")):
            align_menu.addAction(label, lambda checked=False, m=mode: self._set_write_align(m))
        self.align_btn.setMenu(align_menu)
        self.align_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        flow.addWidget(self.align_btn)

        self.spacing_btn = QToolButton(self)
        self.spacing_btn.setToolTip("Line spacing")
        self.spacing_btn.setIconSize(QSize(18, 18))
        self.spacing_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.spacing_btn, "line_spacing")
        spacing_menu = QMenu(self)
        for mult in (1.0, 1.15, 1.5, 2.0):
            spacing_menu.addAction(f"{mult:.2g}× spacing", lambda checked=False, s=mult: self._set_line_spacing(s))
        self.spacing_btn.setMenu(spacing_menu)
        self.spacing_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        flow.addWidget(self.spacing_btn)

        self.bullet_btn = QToolButton(self)
        self.bullet_btn.setToolTip("Bulleted list (Ctrl+Shift+L)")
        self.bullet_btn.setIconSize(QSize(18, 18))
        self.bullet_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.bullet_btn, "bullet_list")
        self.bullet_btn.clicked.connect(lambda: self._apply_list_mode("bullet"))
        flow.addWidget(self.bullet_btn)

        self.number_btn = QToolButton(self)
        self.number_btn.setToolTip("Numbered list")
        self.number_btn.setIconSize(QSize(18, 18))
        self.number_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.number_btn, "number_list")
        self.number_btn.clicked.connect(lambda: self._apply_list_mode("number"))
        flow.addWidget(self.number_btn)

        self.case_btn = QToolButton(self)
        self.case_btn.setText("Aa")
        self.case_btn.setToolTip("Change Case")
        self.case_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        case_menu = QMenu(self)
        for label, mode in (
            ("Sentence case", "sentence"),
            ("lowercase", "lower"),
            ("UPPERCASE", "upper"),
            ("Capitalize Each Word", "title"),
            ("tOGGLE cASE", "toggle"),
        ):
            case_menu.addAction(label, lambda checked=False, m=mode: self._apply_case(m))
        self.case_btn.setMenu(case_menu)
        self.case_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        flow.addWidget(self.case_btn)

        self.clear_fmt_btn = QToolButton(self)
        self.clear_fmt_btn.setToolTip("Clear all text formatting")
        self.clear_fmt_btn.setIconSize(QSize(18, 18))
        self.clear_fmt_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.clear_fmt_btn, "clear_format")
        self.clear_fmt_btn.clicked.connect(self._clear_writing_formatting)
        flow.addWidget(self.clear_fmt_btn)

        self.symbol_btn = QToolButton(self)
        self.symbol_btn.setToolTip("Insert symbol or today's date")
        self.symbol_btn.setIconSize(QSize(18, 18))
        self.symbol_btn.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.symbol_btn, "symbol")
        self.symbol_btn.setMenu(self._build_symbol_menu())
        self.symbol_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        flow.addWidget(self.symbol_btn)
        # The writing-format controls are contextual: they only appear while a
        # text tool is active, so reading and marking get a calm toolbar.
        self.format_widgets = [
            flow.itemAt(index).widget() for index in range(format_start, flow.count())
            if flow.itemAt(index) is not None and flow.itemAt(index).widget() is not None
        ]

        self.shapes_button = QToolButton(self)
        self.shapes_button.setToolTip("Draw a line, arrow, rectangle or ellipse")
        self.shapes_button.setIconSize(QSize(18, 18))
        self.shapes_button.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.shapes_button, "shapes")
        shapes_menu = QMenu(self)
        for label, tool_name in (("Line", "line"), ("Arrow", "arrow"),
                                 ("Rectangle", "rect"), ("Ellipse", "ellipse")):
            shapes_menu.addAction(label, lambda checked=False, t=tool_name: self.set_tool(t))
        self.shapes_button.setMenu(shapes_menu)
        self.shapes_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        pill_layout.addWidget(self._bar_separator(self.tool_pill))
        pill_layout.addWidget(self.shapes_button)

        self.stamp_button = QToolButton(self)
        self.stamp_button.setToolTip("Place a document stamp (Approved, Draft, Confidential…)")
        self.stamp_button.setIconSize(QSize(18, 18))
        self.stamp_button.setStyleSheet("QToolButton { padding: 4px 5px; }")
        icons.set_icon(self.stamp_button, "stamp")
        stamp_menu = QMenu(self)
        from .tools.note import STAMP_KINDS
        for slabel, scode, _scolor in STAMP_KINDS:
            stamp_menu.addAction(slabel, lambda checked=False, code=scode: self._select_stamp(code))
        self.stamp_button.setMenu(stamp_menu)
        self.stamp_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        pill_layout.addWidget(self.stamp_button)
        self.header_bar.insertWidget(self._title_action, self.tool_pill)
        self._title_action.setVisible(False)  # the tab chip already names the file
        # Study + command buttons on the right of the header.
        for action in (self.timer_action, self.split_action, self.answers_action,
                       self.palette_action):
            self.header_bar.insertAction(self._header_tail_action, action)
        self.header_bar.insertSeparator(self._header_tail_action)
        icons.set_icon(self.timer_action, "timer")
        icons.set_icon(self.split_action, "split")
        icons.set_icon(self.answers_action, "eye")
        icons.set_icon(self.palette_action, "command")
        self.timer_action.setToolTip("Exam timer (Ctrl+T)")
        self.split_action.setToolTip("Open the mark scheme side by side (Ctrl+Shift+M)")
        self.answers_action.setToolTip("Show / hide my written answers")
        self.palette_action.setToolTip("Command palette - search every action (Ctrl+K)")

        # Attach wrapping tools bar and oval tab strip inside the translucent top chrome.
        self._top_layout.addWidget(row)
        tab_bar = self.tabs.tabBar()
        tab_bar.setParent(self._top_chrome)
        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(8, 2, 8, 1)
        tab_row.setSpacing(0)
        tab_row.addWidget(tab_bar)
        self._top_layout.addLayout(tab_row)
        self._top_layout.setContentsMargins(0, 0, 0, 3)

    def _bar_separator(self, parent: QWidget) -> QWidget:
        line = QWidget(parent)
        line.setObjectName("barSep")
        line.setFixedSize(1, 22)
        line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        return line

    def _build_statusbar(self) -> None:
        self.status_label = QLabel("No document", self)
        self.statusBar().addWidget(self.status_label, 1)
        self.word_count_label = QLabel("", self)
        self.word_count_label.setToolTip("Word and character count")
        self.statusBar().addPermanentWidget(self.word_count_label)
        self.mode_label = QLabel("", self)
        self.statusBar().addPermanentWidget(self.mode_label)

        prev_button = QToolButton(self)
        prev_button.setText("‹")
        prev_button.setToolTip("Previous page (Ctrl+Up)")
        prev_button.clicked.connect(self.previous_page)
        self.page_label = QToolButton(self)
        self.page_label.setText("– / –")
        self.page_label.setMinimumWidth(78)
        self.page_label.setToolTip("Click to jump to a page (Ctrl+G)")
        self.page_label.clicked.connect(self.goto_page_dialog)
        next_button = QToolButton(self)
        next_button.setText("›")
        next_button.setToolTip("Next page (Ctrl+Down)")
        next_button.clicked.connect(self.next_page)
        zoom_out_button = QToolButton(self)
        zoom_out_button.setText("−")
        zoom_out_button.setToolTip("Zoom out (Ctrl+-)")
        zoom_out_button.clicked.connect(self.zoom_out)
        self.zoom_label = QToolButton(self)
        self.zoom_label.setText("100%")
        self.zoom_label.setMinimumWidth(56)
        self.zoom_label.setToolTip("Zoom presets")
        zoom_menu = QMenu(self)
        for pct in (50, 75, 100, 125, 150, 200, 300):
            zoom_menu.addAction(f"{pct}%", lambda checked=False, p=pct: self._set_zoom_preset(p / 100.0))
        zoom_menu.addSeparator()
        zoom_menu.addAction("Fit width (Ctrl+1)", self.fit_width)
        zoom_menu.addAction("Fit page (Ctrl+2)", self.fit_page)
        self.zoom_label.setMenu(zoom_menu)
        self.zoom_label.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        zoom_in_button = QToolButton(self)
        zoom_in_button.setText("+")
        zoom_in_button.setToolTip("Zoom in (Ctrl++)")
        zoom_in_button.clicked.connect(self.zoom_in)
        for widget in (prev_button, self.page_label, next_button, zoom_out_button,
                       self.zoom_label, zoom_in_button):
            self.statusBar().addPermanentWidget(widget)

    # -- documents -------------------------------------------------------
    def current_tab(self) -> DocumentTab | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, DocumentTab) else None

    def open_dialog(self) -> None:
        tab = self.current_tab()
        if tab is not None and tab.path.parent.exists():
            start_dir = str(tab.path.parent)
        elif self.settings.last_files and Path(self.settings.last_files[0]).parent.exists():
            start_dir = str(Path(self.settings.last_files[0]).parent)
        else:
            start_dir = str(Path.home())
        paths, _ = QFileDialog.getOpenFileNames(self, "Open PDF", start_dir, "PDF (*.pdf)")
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
        tab.view.view_changed.connect(self._schedule_blur_refresh)
        index = self.tabs.addTab(tab, target.name)
        self.tabs.setCurrentIndex(index)
        self._update_tab_bar_visibility()
        self._schedule_blur_refresh()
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
        screen_obj = self.screen()
        if screen_obj is not None:
            screen = screen_obj.availableGeometry()
            half = screen.width() // 2
            self.setGeometry(screen.x(), screen.y(), half, screen.height())
            window.setGeometry(screen.x() + half, screen.y(), half, screen.height())
        slot_to_side = lambda page, other=side_tab: self._sync_page(page, other)
        slot_to_paper = lambda page, other=paper: self._sync_page(page, other)
        paper.view.page_changed.connect(slot_to_side)
        side_tab.view.page_changed.connect(slot_to_paper)
        self._side_links[window] = [
            (paper.view.page_changed, slot_to_side),
            (side_tab.view.page_changed, slot_to_paper),
        ]

        def _initial_side_sync() -> None:
            try:
                side_tab.view.go_to_page(paper.view.current_page)
            except RuntimeError:
                pass

        side_tab.opened.connect(_initial_side_sync)
        self.settings.save()

    def _sync_page(self, page: int, target: DocumentTab) -> None:
        if not self.settings.synced_scroll or self._sync_guard:
            return
        self._sync_guard = True
        try:
            target.view.go_to_page(page)
        except RuntimeError:
            pass
        finally:
            self._sync_guard = False

    def _side_closed(self, window: SideWindow) -> None:
        for sig, slot in self._side_links.pop(window, []):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        if window in self.side_windows:
            self.side_windows.remove(window)

    def _update_tab_title(self, tab: DocumentTab) -> None:
        index = self.tabs.indexOf(tab)
        if index < 0:
            return
        title = tab.meta.get("title") or tab.path.name
        if len(title) > 24:
            title = title[:23] + "…"
        display = f"• {title}" if tab.dirty else title
        self.tabs.setTabText(index, display)
        self.tabs.setTabToolTip(index, str(tab.path))
        if hasattr(self, "doc_title") and tab is self.current_tab():
            self.doc_title.setText(display)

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
        self._update_tab_bar_visibility()
        self._refresh_status()

    def next_tab(self) -> None:
        if self.tabs.count() > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % self.tabs.count())

    def previous_tab(self) -> None:
        if self.tabs.count() > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() - 1) % self.tabs.count())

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

    def insert_blank_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.open_insert_page_dialog()

    def delete_current_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.delete_current_page()

    def next_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.next_page()

    def previous_page(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.previous_page()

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
        for tab in self._all_document_tabs():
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

    FORMAT_TOOLS = {"write", "edit"}

    def _update_context_bar(self) -> None:
        tab = self.current_tab()
        show = tab is not None and tab.tool_name in self.FORMAT_TOOLS
        widgets = getattr(self, "format_widgets", [])
        if not widgets or (widgets[0].isHidden() == (not show)
                           and self.toolbar.isHidden() == (not show)):
            return
        for widget in widgets:
            widget.setVisible(show)
        self.toolbar.setVisible(show)
        self.toolbar.updateGeometry()
        layout = self.toolbar.layout()
        if layout is not None:
            layout.invalidate()
        # Re-measure the glass chrome so the page area moves with the row.
        self._layout_chrome()

    def set_tool(self, name: str) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        tab.set_tool_name(name)
        action = self.tool_actions.get(name)
        if action is not None:
            action.setChecked(True)
        self._refresh_status()

    def apply_theme_choice(self, theme_id: str) -> None:
        """Switch the whole UI (and every open viewer) to a theme."""
        theme = get_theme(theme_id)
        action = self.theme_actions.get(theme.id)
        if action is not None:
            action.setChecked(True)
        if theme.id == self.settings.theme:
            return
        self.settings.theme = theme.id
        self.settings.save()
        apply_theme(QApplication.instance(), theme)
        icons.refresh()
        self._update_color_swatch_styles()
        if hasattr(self, "_welcome"):
            self._style_welcome(self._welcome)
        for tab in self._all_document_tabs():
            tab.view.update_theme()
            if tab.timer_overlay is not None:
                tab.timer_overlay.refresh_theme()
        self._top_blur.invalidate()
        self._bottom_blur.invalidate()
        self.flash(f"Theme: {theme.name}")

    def _all_document_tabs(self) -> list[DocumentTab]:
        tabs = [w for i in range(self.tabs.count())
                if isinstance((w := self.tabs.widget(i)), DocumentTab)]
        tabs.extend(window.tab for window in self.side_windows)
        return tabs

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

    def _update_color_swatch_styles(self, active_hex: str | None = None) -> None:
        theme = active_theme()
        current = (active_hex or self.settings.handwriting_color or "#1a3fb5").lower()
        buttons = getattr(self, "color_buttons", {})
        for chex, btn in buttons.items():
            border = (f"2px solid {theme.text}" if chex == current
                      else f"1px solid {theme.border_strong}")
            btn.setStyleSheet(
                f"QToolButton {{ background: {chex}; border: {border}; border-radius: 11px; padding: 0px; }}"
            )
        custom_btn = getattr(self, "custom_color_btn", None)
        if custom_btn is not None:
            is_custom = current not in buttons
            bg = current if is_custom else theme.card
            fg = "#ffffff" if is_custom else theme.text
            border = (f"2px solid {theme.text}" if is_custom
                      else f"1px dashed {theme.border_strong}")
            custom_btn.setStyleSheet(
                f"QToolButton {{ background: {bg}; color: {fg}; border: {border}; "
                "border-radius: 11px; padding: 0px; font-weight: 700; }"
            )

    def sync_writing_controls(
        self,
        fontfile: str | None = None,
        size: float | None = None,
        color_hex: str | None = None,
        bold: bool | None = None,
        italic: bool | None = None,
        underline: bool | None = None,
        strikeout: bool | None = None,
        highlight: str | None = None,
        align: str | None = None,
        line_spacing: float | None = None,
    ) -> None:
        target_font = fontfile if fontfile is not None else str(self.settings.handwriting_font)
        if target_font and hasattr(self, "font_combo"):
            for idx, (_family, path) in enumerate(self._toolbar_fonts):
                if Path(target_font) == Path(path):
                    self.font_combo.blockSignals(True)
                    self.font_combo.setCurrentIndex(idx)
                    self.font_combo.blockSignals(False)
                    break
        target_size = size if size is not None else float(self.settings.handwriting_size or 14.0)
        if target_size > 0 and hasattr(self, "size_spin"):
            self.size_spin.blockSignals(True)
            self.size_spin.setValue(target_size)
            self.size_spin.blockSignals(False)
        for key, val, settings_attr in (
            ("bold", bold, "handwriting_bold"),
            ("italic", italic, "handwriting_italic"),
            ("underline", underline, "handwriting_underline"),
            ("strikeout", strikeout, "handwriting_strikeout"),
        ):
            btn = getattr(self, "format_buttons", {}).get(key)
            if btn is not None:
                use_val = bool(getattr(self.settings, settings_attr, False)) if val is None else bool(val)
                btn.blockSignals(True)
                btn.setChecked(use_val)
                btn.blockSignals(False)
        if hasattr(self, "align_btn"):
            use_align = align if align is not None else getattr(self.settings, "handwriting_align", "left")
            if use_align in {"left", "center", "right"}:
                icons.set_icon(self.align_btn, f"align_{use_align}")
        self._update_color_swatch_styles(color_hex)
        if hasattr(self.ink_menu, "sync_controls"):
            self.ink_menu.sync_controls(fontfile=target_font, size=target_size, color_hex=color_hex)

    def _focus_active_view(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.setFocus()

    def _build_symbol_menu(self) -> QMenu:
        menu = QMenu(self)
        from datetime import date
        today = date.today()
        date_menu = menu.addMenu("Date")
        date_menu.addAction(today.strftime("%Y-%m-%d"), lambda: self._insert_symbol(today.strftime("%Y-%m-%d")))
        date_menu.addAction(today.strftime("%d %b %Y"), lambda: self._insert_symbol(today.strftime("%d %b %Y")))
        date_menu.addAction(today.strftime("%d/%m/%Y"), lambda: self._insert_symbol(today.strftime("%d/%m/%Y")))
        menu.addSeparator()
        categories = (
            ("Math & Science", ["±", "×", "÷", "≈", "≠", "≤", "≥", "∞", "√", "∑", "∫", "Δ", "π", "Ω", "μ", "θ", "λ", "°"]),
            ("Arrows & Logic", ["→", "←", "↑", "↓", "↔", "⇒", "⇔", "∴", "∵"]),
            ("Marks & Scripts", ["✓", "✗", "★", "•", "—", "…", "⁰", "¹", "²", "³", "₀", "₁", "₂", "₃"]),
        )
        for title, syms in categories:
            sub = menu.addMenu(title)
            for sym in syms:
                sub.addAction(sym, lambda checked=False, s=sym: self._insert_symbol(s))
        return menu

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
            tab.refresh_ink_style()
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
            tab.refresh_ink_style()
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
        icons.set_icon(self.align_btn, f"align_{mode}")
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style()
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, align=mode)
            tab.view.setFocus()
        self.settings.save()

    def _set_line_spacing(self, mult: float) -> None:
        self.settings.handwriting_line_spacing = float(mult)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style()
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
            tab.refresh_ink_style()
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

    def _set_zoom_preset(self, factor: float) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.view.set_zoom(factor)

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

    def _on_toolbar_font_changed(self, index: int) -> None:
        if 0 <= index < len(self._toolbar_fonts):
            _family, path = self._toolbar_fonts[index]
            self._ink_font(path)
            tab = self.current_tab()
            if tab is not None:
                tab.view.setFocus()

    def _on_toolbar_size_changed(self, value: float) -> None:
        self._ink_size(float(value))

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
            tab.refresh_ink_style()
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, fontfile=path)
        self.settings.save()

    def _ink_color(self, color: str) -> None:
        self.settings.handwriting_color = color
        self.sync_writing_controls(color_hex=color)
        tab = self.current_tab()
        if tab is not None:
            tab.refresh_ink_style()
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
            tab.refresh_ink_style()
            if getattr(tab, "selected_write_id", None):
                tab.restyle_write_op(tab.selected_write_id, size=size)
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
            previous_theme = self.settings.theme
            dialog.apply()
            if self.settings.theme != previous_theme:
                self.apply_theme_choice(self.settings.theme)
            self.ruler_action.setChecked(self.settings.reading_ruler)
            self.answers_action.setChecked(self.settings.show_answers)
            for index in range(self.tabs.count()):
                tab = self.tabs.widget(index)
                if isinstance(tab, DocumentTab):
                    tab.view.cache.max_bytes = self.settings.cache_mb * 1024 * 1024
                    tab.view.set_mode(self.settings.page_mode)
                    tab.set_answers_visible(self.settings.show_answers)
                    if tab.timer_overlay is not None:
                        tab.timer_overlay.minutes = self.settings.timer_minutes
                        tab.timer_overlay.reset()
                    tab.view.viewport().update()
            self._check_mode(self.settings.page_mode)

    def show_shortcuts(self) -> None:
        from .shortcuts_dialog import ShortcutsDialog

        ShortcutsDialog(self).exec()

    def show_palette(self) -> None:
        from .command_palette import CommandPalette

        if getattr(self, "_palette", None) is None:
            self._palette = CommandPalette(self)
        self._palette.open()

    def palette_groups(self) -> list[tuple[str, list[QAction]]]:
        """Menu title -> leaf actions, for the palette and the cheat sheet."""
        groups: list[tuple[str, list[QAction]]] = []

        def walk(menu: QMenu, bucket: list[QAction]) -> None:
            for action in menu.actions():
                if action.menu() is not None:
                    walk(action.menu(), bucket)
                elif not action.isSeparator() and action.text():
                    bucket.append(action)

        for top in self.app_menu.actions():
            if top.menu() is None:
                continue
            bucket: list[QAction] = []
            walk(top.menu(), bucket)
            groups.append((top.text().replace("&", ""), bucket))
        tools = [action for action in self.tool_actions.values() if action not in
                 {a for _t, acts in groups for a in acts}]
        if tools:
            groups.insert(0, ("Tools", tools))
        return groups

    def palette_actions(self) -> list[tuple[QAction, str]]:
        return [(action, title) for title, actions in self.palette_groups() for action in actions]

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
            self.answers_action.setChecked(tab.answers_visible)
            action = self.tool_actions.get(tab.tool_name)
            if action is not None:
                action.setChecked(True)
        self._refresh_status()
        self._schedule_blur_refresh()

    def _refresh_status(self) -> None:
        self._update_context_bar()
        tab = self.current_tab()
        if tab is None:
            self.status_label.setText("No document")
            self.page_label.setText("– / –")
            self.zoom_label.setText("100%")
            self.word_count_label.setText("")
            self.mode_label.setText("")
            self.fit_width_action.setChecked(False)
            self.fit_page_action.setChecked(False)
            if hasattr(self, "doc_title"):
                self.doc_title.setText("InkPDF")
            self._update_tool_shortcuts()
            return
        if not (hasattr(self, "_flash_timer") and self._flash_timer.isActive()):
            self.status_label.setText(tab.status_text())
        page = tab.view.current_page + 1 if tab.page_count else 0
        self.page_label.setText(f"{page} / {tab.page_count}")
        self.zoom_label.setText(f"{int(round(tab.view.zoom * 100))}%")
        self.word_count_label.setText(tab.live_word_count_text())
        self.mode_label.setText(f"{tab.view.mode}  ·  {tab.tool_name}")
        self.fit_width_action.setChecked(tab.view.fit_mode == "width")
        self.fit_page_action.setChecked(tab.view.fit_mode == "page")
        self.answers_action.setChecked(tab.answers_visible)
        action = self.tool_actions.get(tab.tool_name)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        self._update_tool_shortcuts()
        self._update_tab_title(tab)

    def _update_tool_shortcuts(self) -> None:
        tab = self.current_tab()
        focus = QApplication.focusWidget()
        typing = tab is not None and tab.is_typing()
        text_focus = (
            isinstance(focus, (QLineEdit, QTextEdit, QAbstractSpinBox, QComboBox))
            if focus is not None
            else False
        )
        suppress = typing or text_focus
        for name, _label, key in TOOL_ACTIONS:
            action = self.tool_actions[name]
            action.setEnabled(True)
            action.setShortcut(QKeySequence() if suppress else QKeySequence(key))
        self.timer_action.setEnabled(True)
        self.timer_action.setShortcut(QKeySequence() if suppress else QKeySequence("T"))
        # Prevent WindowShortcut QActions from hijacking native text-editing keys
        # (FindBar, spinboxes) or Direct-Write / Edit-Text in-editor shortcuts.
        self.copy_action.setShortcut(QKeySequence() if suppress else QKeySequence("Ctrl+C"))
        self.select_all_action.setShortcut(QKeySequence() if suppress else QKeySequence("Ctrl+A"))
        self.undo_action.setShortcut(QKeySequence() if suppress else QKeySequence("Ctrl+Z"))
        self.redo_action.setShortcuts(
            [] if suppress else [QKeySequence("Ctrl+Shift+Z"), QKeySequence("Ctrl+Y")]
        )
        self.zoom_in_action.setShortcut(QKeySequence() if typing else QKeySequence("Ctrl++"))
        self.zoom_out_action.setShortcut(QKeySequence() if typing else QKeySequence("Ctrl+-"))
        self.next_page_action.setShortcut(QKeySequence() if typing else QKeySequence("Ctrl+Down"))
        self.previous_page_action.setShortcut(QKeySequence() if typing else QKeySequence("Ctrl+Up"))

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
        if hasattr(self, "_welcome_recent"):
            self._welcome_recent.clear()
            visible_paths = [p for p in self.settings.last_files[: self.settings.recent_limit] if Path(p).exists()]
            for path in visible_paths:
                item = QListWidgetItem(f"{Path(path).name}  —  {Path(path).parent}")
                item.setData(Qt.ItemDataRole.UserRole, path)
                item.setToolTip(path)
                self._welcome_recent.addItem(item)
            has_recent = bool(visible_paths)
            self._welcome_recent.setVisible(has_recent)
            self._welcome_recent_label.setVisible(has_recent)

    # -- window chrome ---------------------------------------------------
    def _measure_top_chrome_height(self, width: int) -> int:
        height = 0
        if self.header_bar.isVisibleTo(self._top_chrome):
            height += max(34, self.header_bar.sizeHint().height())
        if self.toolbar.isVisibleTo(self._top_chrome):
            layout = self.toolbar.layout()
            if layout is not None and layout.hasHeightForWidth():
                height += max(34, layout.heightForWidth(width))
            else:
                height += max(34, self.toolbar.sizeHint().height())
        tab_bar = self.tabs.tabBar()
        if tab_bar.isVisibleTo(self._top_chrome):
            height += max(40, tab_bar.sizeHint().height() + 4) + 3
        if height > 0:
            height += 2
        return height

    def _layout_chrome(self) -> None:
        root = getattr(self, "_root", None)
        if root is None:
            return
        w, h = root.width(), root.height()
        if w <= 0 or h <= 0:
            return
        self._stack.setGeometry(0, 0, w, h)
        if hasattr(self, "_welcome"):
            self._welcome.setGeometry(0, 0, w, h)
            self._welcome.setVisible(self.tabs.count() == 0)
        if self.presentation:
            self._top_blur.hide()
            self._top_chrome.hide()
            self._bottom_blur.hide()
            self._bottom_chrome.hide()
            for index in range(self.tabs.count()):
                tab = self.tabs.widget(index)
                if isinstance(tab, DocumentTab):
                    tab.set_chrome_insets(0, 0)
            return

        top_chrome_h = self._measure_top_chrome_height(w)
        top_total_h = top_chrome_h + self._top_blur.feather_extent
        self._top_chrome.setGeometry(0, 0, w, top_chrome_h)
        self._top_blur.set_solid_extent(top_chrome_h)
        self._top_blur.setGeometry(0, 0, w, min(h, top_total_h))
        self._top_blur.show()
        self._top_chrome.show()

        bot_chrome_h = max(26, self._statusbar.sizeHint().height() + 2)
        bot_total_h = bot_chrome_h + self._bottom_blur.feather_extent
        self._bottom_chrome.setGeometry(0, max(0, h - bot_chrome_h), w, bot_chrome_h)
        self._bottom_blur.set_solid_extent(bot_chrome_h)
        self._bottom_blur.setGeometry(0, max(0, h - bot_total_h), w, min(h, bot_total_h))
        self._bottom_blur.show()
        self._bottom_chrome.show()

        self._stack.lower()
        if hasattr(self, "_welcome") and self._welcome.isVisible():
            self._welcome.raise_()
        self._top_blur.raise_()
        self._bottom_blur.raise_()
        self._top_chrome.raise_()
        self._bottom_chrome.raise_()

        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if isinstance(tab, DocumentTab):
                tab.set_chrome_insets(top_chrome_h, bot_chrome_h)

        self._schedule_blur_refresh()

    def _schedule_blur_refresh(self) -> None:
        if hasattr(self, "_top_blur"):
            self._top_blur.schedule_refresh()
        if hasattr(self, "_bottom_blur"):
            self._bottom_blur.schedule_refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_chrome()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._layout_chrome()

    def eventFilter(self, obj: Any, event: QEvent) -> bool:
        if obj is getattr(self, "_root", None) and event.type() == QEvent.Type.Resize:
            self._layout_chrome()
        return super().eventFilter(obj, event)

    def flash(self, text: str) -> None:
        self.status_label.setText(text)
        if hasattr(self, "_flash_timer"):
            self._flash_timer.start()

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
            self._update_tab_bar_visibility()
            if tab is not None:
                tab.sidebar.hide()
                tab.view.set_mode("single")
                tab.view.fit_page()
            self.showFullScreen()
        else:
            self.presentation = False
            self.presentation_action.setChecked(False)
            self.exit_presentation_action.setEnabled(False)
            self._update_tab_bar_visibility()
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
