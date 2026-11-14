"""Document sidebar: thumbnails, outline, bookmarks, annotations, search."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QPushButton,
                             QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                             QWidget)


def placeholder_icon(label: str) -> QIcon:
    pixmap = QPixmap(140, 180)
    pixmap.fill(QColor("#2a2a31"))
    painter = QPainter(pixmap)
    painter.setPen(QColor("#8b8b96"))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, label)
    painter.end()
    return QIcon(pixmap)


class Sidebar(QTabWidget):
    page_requested = pyqtSignal(int)
    thumbnail_needed = pyqtSignal(int)
    bookmark_add_requested = pyqtSignal()
    bookmark_remove_requested = pyqtSignal(int)
    search_hit_activated = pyqtSignal(int)
    annotation_activated = pyqtSignal(str)
    annotation_delete_requested = pyqtSignal(str)
    annotation_recolor_requested = pyqtSignal(str)
    question_activated = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDocumentMode(True)
        self.setTabPosition(QTabWidget.TabPosition.North)
        self.setUsesScrollButtons(True)
        self.setStyleSheet("QTabBar::tab { padding: 5px 7px; font-size: 11px; }")

        self.thumb_list = QListWidget(self)
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setIconSize(QSize(140, 180))
        self.thumb_list.setGridSize(QSize(158, 212))
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setMovement(QListWidget.Movement.Static)
        self.thumb_list.setSpacing(2)
        self.thumb_list.setUniformItemSizes(True)
        self.thumb_list.currentRowChanged.connect(self._thumb_selected)
        self.thumb_list.verticalScrollBar().valueChanged.connect(self._request_visible_thumbs)
        self.addTab(self.thumb_list, "Pg")

        self.outline = QTreeWidget(self)
        self.outline.setHeaderHidden(True)
        self.outline.itemClicked.connect(self._outline_clicked)
        self.addTab(self.outline, "TOC")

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
        self.addTab(bookmarks_page, "Bk")

        self.annot_list = QListWidget(self)
        self.annot_list.itemClicked.connect(self._annotation_clicked)
        self.annot_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.annot_list.customContextMenuRequested.connect(self._annotation_menu)
        self.addTab(self.annot_list, "An")

        self.search_list = QListWidget(self)
        self.search_list.itemClicked.connect(self._search_clicked)
        self.addTab(self.search_list, "Find")

        self.question_list = QListWidget(self)
        self.question_list.itemClicked.connect(self._question_clicked)
        self.addTab(self.question_list, "Q")
        for index, tooltip in enumerate(("Thumbnails", "Outline", "Bookmarks",
                                         "Annotations", "Search results", "Answer blocks")):
            self.setTabToolTip(index, tooltip)

        self._thumb_count = 0
        self._syncing = False

    # -- thumbnails ------------------------------------------------------
    def populate_thumbnails(self, count: int) -> None:
        self.thumb_list.clear()
        self._thumb_count = count
        for index in range(count):
            item = QListWidgetItem(placeholder_icon(str(index + 1)), str(index + 1))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.thumb_list.addItem(item)
        self._request_visible_thumbs()

    def set_thumbnail(self, page: int, image: QImage) -> None:
        item = self.thumb_list.item(page)
        if item is None:
            return
        item.setIcon(QIcon(QPixmap.fromImage(image)))

    def select_thumb(self, page: int) -> None:
        if page < 0 or page >= self.thumb_list.count():
            return
        self._syncing = True
        self.thumb_list.setCurrentRow(page)
        self.thumb_list.scrollToItem(self.thumb_list.item(page),
                                     QAbstractItemView.ScrollHint.EnsureVisible)
        self._syncing = False

    def _thumb_selected(self, row: int) -> None:
        if self._syncing or row < 0:
            return
        self.page_requested.emit(row)

    def _request_visible_thumbs(self) -> None:
        if self._thumb_count == 0:
            return
        first = max(0, self.thumb_list.indexAt(self.thumb_list.rect().topLeft()).row())
        if first < 0:
            first = max(0, self.thumb_list.currentRow())
        last = min(self._thumb_count - 1, first + 12)
        for page in range(first, last + 1):
            self.thumbnail_needed.emit(page)

    # -- outline ---------------------------------------------------------
    def set_outline(self, toc: list[list[Any]]) -> None:
        self.outline.clear()
        stack: list[tuple[int, QTreeWidgetItem]] = []
        for entry in toc:
            if len(entry) < 3:
                continue
            level, title, page = int(entry[0]), str(entry[1]), int(entry[2])
            item = QTreeWidgetItem([title])
            item.setData(0, Qt.ItemDataRole.UserRole, page - 1)
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                stack[-1][1].addChild(item)
            else:
                self.outline.addTopLevelItem(item)
            stack.append((level, item))
        self.outline.expandToDepth(0)

    def _outline_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        page = item.data(0, Qt.ItemDataRole.UserRole)
        if page is not None:
            self.page_requested.emit(int(page))

    # -- bookmarks -------------------------------------------------------
    def set_bookmarks(self, bookmarks: list[dict[str, Any]]) -> None:
        self.bookmark_list.clear()
        for bookmark in bookmarks:
            item = QListWidgetItem(f"p. {int(bookmark.get('page', 0)) + 1}  {bookmark.get('title', '')}")
            item.setData(Qt.ItemDataRole.UserRole, int(bookmark.get("page", 0)))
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
            label = f"p. {int(entry['page']) + 1}  {entry.get('subtype', 'Note')}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(entry.get("id", "")))
            item.setData(Qt.ItemDataRole.UserRole + 1, int(entry["page"]))
            item.setToolTip(str(entry.get("text", "")))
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
