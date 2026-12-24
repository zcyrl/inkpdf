"""Document sidebar: thumbnails, outline, bookmarks, annotations, search.

The section strip is a wrapping row of labelled buttons (not a cramped tab
bar), so the section names stay readable at any sidebar width.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QEvent, QPoint, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QMenu, QPushButton,
                             QStackedWidget, QToolButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from . import icons
from .flow_layout import FlowLayout
from .ui_theme import active_theme

_PLACEHOLDER_CACHE: dict[str, QIcon] = {}


def _pixmap_icon(pixmap: QPixmap) -> QIcon:
    """Keep thumbnails untinted when the list item is selected."""
    icon = QIcon()
    for mode in (
        QIcon.Mode.Normal,
        QIcon.Mode.Selected,
        QIcon.Mode.Active,
        QIcon.Mode.Disabled,
    ):
        icon.addPixmap(pixmap, mode)
    return icon


def placeholder_icon(label: str = "") -> QIcon:
    theme = active_theme()
    if not label:
        cached = _PLACEHOLDER_CACHE.get(theme.id)
        if cached is not None:
            return cached
    pixmap = QPixmap(140, 180)
    pixmap.fill(QColor(theme.thumb))
    painter = QPainter(pixmap)
    painter.setPen(QColor(theme.thumb_text))
    if label:
        painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, label)
    painter.end()
    result = _pixmap_icon(pixmap)
    if not label:
        _PLACEHOLDER_CACHE[theme.id] = result
    return result


class Sidebar(QWidget):
    page_requested = pyqtSignal(int)
    page_insert_requested = pyqtSignal(int, str)  # anchor page, "before"/"after"
    pages_delete_requested = pyqtSignal(object)  # list[int]
    thumbnail_needed = pyqtSignal(int)
    bookmark_add_requested = pyqtSignal()
    bookmark_remove_requested = pyqtSignal(int)
    search_hit_activated = pyqtSignal(int)
    annotation_activated = pyqtSignal(str)
    annotation_delete_requested = pyqtSignal(str)
    annotation_recolor_requested = pyqtSignal(str)
    question_activated = pyqtSignal(int)
    currentChanged = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._bar = QWidget(self)
        self._bar.setObjectName("sideTabs")
        self._bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._flow = FlowLayout(self._bar, spacing=2)
        self._flow.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self._bar)

        self._stack = QStackedWidget(self)
        self._stack.currentChanged.connect(self._on_stack_changed)
        layout.addWidget(self._stack, 1)

        self._buttons: list[QToolButton] = []

        self.thumb_list = QListWidget(self)
        self.thumb_list.setObjectName("thumbList")
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setIconSize(QSize(140, 180))
        self.thumb_list.setGridSize(QSize(158, 212))
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setMovement(QListWidget.Movement.Static)
        self.thumb_list.setSpacing(2)
        self.thumb_list.setUniformItemSizes(True)
        self.thumb_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.thumb_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.thumb_list.customContextMenuRequested.connect(self._thumb_menu)
        self.thumb_list.itemClicked.connect(self._thumb_clicked)
        self.thumb_list.verticalScrollBar().valueChanged.connect(self._request_visible_thumbs)
        self.thumb_list.viewport().installEventFilter(self)
        self.add_section(self.thumb_list, "pages", "Pages", "Thumbnails")

        self._outline_page = QWidget(self)
        outline_layout = QVBoxLayout(self._outline_page)
        outline_layout.setContentsMargins(0, 0, 0, 0)
        outline_layout.setSpacing(0)
        self.outline_hint = QLabel("", self._outline_page)
        self.outline_hint.setObjectName("outlineHint")
        self.outline_hint.hide()
        outline_layout.addWidget(self.outline_hint)

        self.outline = QTreeWidget(self._outline_page)
        self.outline.setHeaderHidden(True)
        self.outline.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.outline.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.outline.itemClicked.connect(self._outline_clicked)
        self.outline.itemActivated.connect(self._outline_clicked)
        outline_layout.addWidget(self.outline, 1)

        self.outline_empty = QLabel("No outline in this PDF", self._outline_page)
        self.outline_empty.setObjectName("outlineEmpty")
        self.outline_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.outline_empty.setWordWrap(True)
        self.outline_empty.hide()
        outline_layout.addWidget(self.outline_empty, 1)

        self.add_section(self._outline_page, "outline", "Outline", "Outline / table of contents")

        bookmarks_page = QWidget(self)
        bookmark_layout = QVBoxLayout(bookmarks_page)
        bookmark_layout.setContentsMargins(4, 4, 4, 4)
        buttons = QHBoxLayout()
        self.add_bookmark_button = QPushButton("Add", bookmarks_page)
        self.remove_bookmark_button = QPushButton("Remove", bookmarks_page)
        buttons.addWidget(self.add_bookmark_button)
        buttons.addWidget(self.remove_bookmark_button)
        bookmark_layout.addLayout(buttons)
        self.bookmark_list = QListWidget(bookmarks_page)
        self.bookmark_list.itemClicked.connect(self._bookmark_clicked)
        bookmark_layout.addWidget(self.bookmark_list)
        self.add_bookmark_button.clicked.connect(self.bookmark_add_requested)
        self.remove_bookmark_button.clicked.connect(self._remove_bookmark)
        self.add_section(bookmarks_page, "marks", "Marks", "Bookmarks")

        self.annot_list = QListWidget(self)
        self.annot_list.itemClicked.connect(self._annotation_clicked)
        self.annot_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.annot_list.customContextMenuRequested.connect(self._annotation_menu)
        self.add_section(self.annot_list, "notes", "Notes", "Annotations")

        self.search_list = QListWidget(self)
        self.search_list.itemClicked.connect(self._search_clicked)
        self.add_section(self.search_list, "find", "Find", "Search results")

        self.question_list = QListWidget(self)
        self.question_list.itemClicked.connect(self._question_clicked)
        self.add_section(self.question_list, "blocks", "Blocks", "Answer blocks")

        self._thumb_count = 0
        self._syncing = False

    # -- section strip ---------------------------------------------------
    def add_section(self, page: QWidget, icon_name: str, label: str,
                    tooltip: str) -> None:
        index = self._stack.addWidget(page)
        button = QToolButton(self._bar)
        button.setToolTip(f"{label} — {tooltip}" if label != tooltip else tooltip)
        button.setIconSize(QSize(18, 18))
        icons.set_icon(button, icon_name)
        button.setCheckable(True)
        button.setChecked(index == 0)
        button.clicked.connect(lambda checked=False, i=index: self._pick(i))
        self._flow.addWidget(button)
        self._buttons.append(button)

    def _on_stack_changed(self, index: int) -> None:
        for i, button in enumerate(self._buttons):
            button.setChecked(i == index)
        self.currentChanged.emit(index)

    def _pick(self, index: int) -> None:
        if self._stack.currentIndex() == index:
            self._buttons[index].setChecked(True)
            return
        self._stack.setCurrentIndex(index)

    def setCurrentWidget(self, widget: QWidget) -> None:  # noqa: N802 (Qt naming)
        if widget is self.outline:
            widget = self._outline_page
        self._stack.setCurrentWidget(widget)

    def indexOf(self, widget: QWidget) -> int:  # noqa: N802 (Qt naming)
        if widget is self.outline:
            widget = self._outline_page
        return self._stack.indexOf(widget)

    # -- thumbnails ------------------------------------------------------
    def eventFilter(self, obj: Any, event: QEvent) -> bool:
        thumb = getattr(self, "thumb_list", None)
        if thumb is not None and obj is thumb.viewport() and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            self._request_visible_thumbs()
        return super().eventFilter(obj, event)

    def populate_thumbnails(self, count: int) -> None:
        self.thumb_list.clear()
        self._thumb_count = count
        # Share one lightweight placeholder icon across all pages so opening
        # large (500+ page) PDFs stays instantaneous instead of painting N pixmaps.
        shared_icon = placeholder_icon("")
        self.thumb_list.setUpdatesEnabled(False)
        try:
            for index in range(count):
                item = QListWidgetItem(shared_icon, str(index + 1))
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
                item.setData(Qt.ItemDataRole.UserRole, index)
                self.thumb_list.addItem(item)
        finally:
            self.thumb_list.setUpdatesEnabled(True)
        self._request_visible_thumbs()

    def set_thumbnail(self, page: int, image: QImage) -> None:
        item = self.thumb_list.item(page)
        if item is None:
            return
        item.setIcon(_pixmap_icon(QPixmap.fromImage(image)))

    def select_thumb(self, page: int) -> None:
        if page < 0 or page >= self.thumb_list.count():
            return
        self._syncing = True
        self.thumb_list.setCurrentRow(page)
        self.thumb_list.scrollToItem(self.thumb_list.item(page),
                                     QAbstractItemView.ScrollHint.EnsureVisible)
        self._syncing = False
        self._request_visible_thumbs()

    def _thumb_clicked(self, item: QListWidgetItem) -> None:
        if self._syncing:
            return
        mods = QApplication.keyboardModifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        row = self.thumb_list.row(item)
        if row >= 0:
            self.page_requested.emit(row)

    def _thumb_selected(self, row: int) -> None:
        if self._syncing or row < 0:
            return
        self.page_requested.emit(row)

    def _thumb_menu(self, pos: Any) -> None:
        item = self.thumb_list.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.thumb_list.clearSelection()
            item.setSelected(True)
            self.thumb_list.setCurrentItem(item)
        anchor = self.thumb_list.row(item)
        selected = sorted({self.thumb_list.row(entry) for entry in self.thumb_list.selectedItems()})
        if not selected:
            selected = [anchor]
        menu = QMenu(self)
        before = menu.addAction("Insert blank page before…")
        after = menu.addAction("Insert blank page after…")
        menu.addSeparator()
        noun = "page" if len(selected) == 1 else f"{len(selected)} pages"
        delete = menu.addAction(f"Delete {noun}…")
        delete.setEnabled(len(selected) < self.thumb_list.count())
        chosen = menu.exec(self.thumb_list.mapToGlobal(pos))
        if chosen is before:
            self.page_insert_requested.emit(anchor, "before")
        elif chosen is after:
            self.page_insert_requested.emit(anchor, "after")
        elif chosen is delete:
            self.pages_delete_requested.emit(selected)

    def _request_visible_thumbs(self) -> None:
        if self._thumb_count == 0:
            return
        vp = self.thumb_list.viewport().rect()
        # Sample across the top and bottom of the viewport so padding/margins at
        # (0, 0) never cause indexAt() to miss and wrongly reset to page 0.
        first = -1
        last = -1
        grid_w = max(1, self.thumb_list.gridSize().width())
        grid_h = max(1, self.thumb_list.gridSize().height())
        if vp.width() > 0 and vp.height() > 0:
            for y_off in (8, grid_h // 2, min(vp.height() - 1, grid_h)):
                for x_off in (min(vp.width() - 1, grid_w // 2), vp.width() // 2):
                    idx = self.thumb_list.indexAt(QPoint(x_off, y_off))
                    if idx.isValid():
                        first = idx.row()
                        break
                if first >= 0:
                    break
            for y_off in (max(0, vp.height() - 8), max(0, vp.height() - grid_h // 2)):
                for x_off in (max(0, vp.width() - grid_w // 2), vp.width() // 2, min(vp.width() - 1, grid_w // 2)):
                    idx = self.thumb_list.indexAt(QPoint(x_off, y_off))
                    if idx.isValid():
                        last = max(last, idx.row())
        if first < 0:
            cols = max(1, vp.width() // grid_w) if vp.width() > 0 else 1
            scroll_y = self.thumb_list.verticalScrollBar().value()
            first = max(0, (scroll_y // grid_h) * cols)
        if last < first:
            cols = max(1, vp.width() // grid_w) if vp.width() > 0 else 1
            vis_rows = max(4, (vp.height() // grid_h) + 2) if vp.height() > 0 else 8
            last = first + cols * vis_rows
        first = max(0, first - 2)
        last = min(self._thumb_count - 1, last + 4)
        for page in range(first, last + 1):
            self.thumbnail_needed.emit(page)

    # -- outline ---------------------------------------------------------
    def set_outline_loading(self, loading: bool) -> None:
        if loading and self.outline.topLevelItemCount() == 0:
            self.outline.hide()
            self.outline_hint.hide()
            self.outline_empty.setText("Scanning outline…")
            self.outline_empty.show()
        elif not loading and self.outline.topLevelItemCount() == 0:
            self.outline.hide()
            self.outline_hint.hide()
            self.outline_empty.setText("No outline in this PDF")
            self.outline_empty.show()

    def set_outline(self, toc: list[list[Any]], *, source: str = "embedded") -> None:
        self.outline.clear()
        if not toc:
            self.outline.hide()
            self.outline_hint.hide()
            self.outline_empty.setText("No outline in this PDF")
            self.outline_empty.show()
            return

        self.outline_empty.hide()
        self.outline.show()
        if source == "links":
            self.outline_hint.setText("From table of contents")
            self.outline_hint.show()
        elif source == "headings":
            self.outline_hint.setText("Auto-detected outline")
            self.outline_hint.show()
        else:
            self.outline_hint.hide()

        stack: list[tuple[int, QTreeWidgetItem]] = []
        for entry in toc:
            if len(entry) < 3:
                continue
            level, title, page = int(entry[0]), str(entry[1]), int(entry[2])
            item = QTreeWidgetItem([title])
            if page >= 1:
                item.setToolTip(0, f"{title}  (page {page})")
                item.setData(0, Qt.ItemDataRole.UserRole, page - 1)
            else:
                item.setToolTip(0, title)
                item.setData(0, Qt.ItemDataRole.UserRole, None)
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                stack[-1][1].addChild(item)
            else:
                self.outline.addTopLevelItem(item)
            stack.append((level, item))
        self.outline.expandToDepth(0)

    @staticmethod
    def _first_valid_outline_page(item: QTreeWidgetItem) -> int | None:
        for i in range(item.childCount()):
            child = item.child(i)
            page = child.data(0, Qt.ItemDataRole.UserRole)
            if page is not None and int(page) >= 0:
                return int(page)
            nested = Sidebar._first_valid_outline_page(child)
            if nested is not None:
                return nested
        return None

    def _outline_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        page = item.data(0, Qt.ItemDataRole.UserRole)
        if page is not None and int(page) >= 0:
            self.page_requested.emit(int(page))
            return
        if item.childCount() > 0:
            if not item.isExpanded():
                item.setExpanded(True)
            first_page = self._first_valid_outline_page(item)
            if first_page is not None:
                self.page_requested.emit(first_page)

    # -- bookmarks -------------------------------------------------------
    def set_bookmarks(self, bookmarks: list[dict[str, Any]]) -> None:
        self.bookmark_list.clear()
        for bookmark in bookmarks:
            item = QListWidgetItem(f"p. {int(bookmark.get('page', 0)) + 1}  {bookmark.get('title', '')}")
            item.setData(Qt.ItemDataRole.UserRole, int(bookmark.get('page', 0)))
            self.bookmark_list.addItem(item)

    def _bookmark_clicked(self, item: QListWidgetItem) -> None:
        self.page_requested.emit(int(item.data(Qt.ItemDataRole.UserRole) or 0))

    def _remove_bookmark(self) -> None:
        row = self.bookmark_list.currentRow()
        if row >= 0:
            self.bookmark_remove_requested.emit(row)

    # -- annotations -----------------------------------------------------
    def set_annotations(self, entries: list[dict[str, Any]]) -> None:
        self.annot_list.clear()
        for entry in entries:
            snippet = " ".join(str(entry.get("text", "")).split())
            if len(snippet) > 48:
                snippet = snippet[:47] + "…"
            subtype = str(entry.get("subtype", "Note"))
            label = f"p. {int(entry['page']) + 1}  ·  {subtype}"
            if snippet:
                label += f" — {snippet}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(entry.get("id", "")))
            item.setData(Qt.ItemDataRole.UserRole + 1, int(entry["page"]))
            item.setToolTip(str(entry.get("text", "")) or label)
            self.annot_list.addItem(item)

    def _annotation_clicked(self, item: QListWidgetItem) -> None:
        self.page_requested.emit(int(item.data(Qt.ItemDataRole.UserRole + 1) or 0))
        op_id = item.data(Qt.ItemDataRole.UserRole)
        if op_id:
            self.annotation_activated.emit(str(op_id))

    def _annotation_menu(self, pos: Any) -> None:
        item = self.annot_list.itemAt(pos)
        if item is None:
            return
        from PyQt6.QtWidgets import QMenu
        menu = QMenu(self)
        delete = menu.addAction("Delete annotation")
        recolor = menu.addAction("Recolor…")
        action = menu.exec(self.annot_list.mapToGlobal(pos))
        op_id = str(item.data(Qt.ItemDataRole.UserRole))
        if action is delete:
            self.annotation_delete_requested.emit(op_id)
        elif action is recolor:
            self.annotation_recolor_requested.emit(op_id)

    # -- search ----------------------------------------------------------
    def clear_search(self) -> None:
        self.search_list.clear()

    def add_search_hit(self, page: int, snippet: str, number: int) -> None:
        item = QListWidgetItem(f"{number}.  p. {page + 1}  {snippet.strip()}")
        item.setData(Qt.ItemDataRole.UserRole, page)
        self.search_list.addItem(item)

    def _search_clicked(self, item: QListWidgetItem) -> None:
        self.search_hit_activated.emit(self.search_list.row(item))

    # -- questions -------------------------------------------------------
    def set_questions(self, entries: list[dict[str, Any]]) -> None:
        self.question_list.clear()
        for entry in entries:
            item = QListWidgetItem(str(entry.get("label", "")))
            item.setData(Qt.ItemDataRole.UserRole, int(entry.get("page", 0)))
            self.question_list.addItem(item)

    def _question_clicked(self, item: QListWidgetItem) -> None:
        self.question_activated.emit(int(item.data(Qt.ItemDataRole.UserRole) or 0))
