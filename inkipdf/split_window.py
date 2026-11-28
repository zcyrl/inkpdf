"""A side-by-side mark-scheme window."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (QInputDialog, QLabel, QMainWindow, QToolBar)

from .document_tab import DocumentTab


class SideWindow(QMainWindow):
    closed = pyqtSignal(object)

    def __init__(self, main: Any, tab: DocumentTab) -> None:
        super().__init__()
        self.main = main
        self.tab = tab
        self.tab.password_required.connect(self._password)
        self.tab.close_requested.connect(lambda _tab: self.close())
        self.tab.saved.connect(lambda _tab: self._update_title())
        self.setCentralWidget(tab)
        self.resize(760, 950)
        toolbar = QToolBar("Mark scheme", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        prev = QAction("Previous", self)
        prev.triggered.connect(tab.view.previous_page)
        nxt = QAction("Next", self)
        nxt.triggered.connect(tab.view.next_page)
        fit = QAction("Fit width", self)
        fit.triggered.connect(tab.view.fit_width)
        zoom_in = QAction("Zoom +", self)
        zoom_in.triggered.connect(tab.view.zoom_in)
        zoom_out = QAction("Zoom −", self)
        zoom_out.triggered.connect(tab.view.zoom_out)
        toolbar.addAction(prev)
        self.page_label = QLabel("– / –")
        toolbar.addWidget(self.page_label)
        toolbar.addAction(nxt)
        toolbar.addSeparator()
        toolbar.addAction(zoom_out)
        toolbar.addAction(zoom_in)
        toolbar.addAction(fit)
        tab.view.page_changed.connect(self._page_changed)
        tab.view.zoom_changed.connect(lambda _z: self._update_title())
        tab.status_changed.connect(self._update_title)
        self.setWindowTitle(f"Mark scheme — {tab.path.name}")
        self._update_title()

    def _page_changed(self, page: int) -> None:
        self._update_title()

    def _update_title(self) -> None:
        tab = self.tab
        self.setWindowTitle(f"Mark scheme — {tab.path.name}")
        if tab.page_count:
            self.page_label.setText(f"{tab.view.current_page + 1} / {tab.page_count}")
        else:
            self.page_label.setText("– / –")

    def _password(self, tab: DocumentTab) -> None:
        password, ok = QInputDialog.getText(
            self, "Password required", f"{tab.path.name} is encrypted.\nPassword:",
            echo=QInputDialog.EchoMode.Password,
        )
        if ok and password:
            tab.retry_password(password)
        else:
            self.close()

    def closeEvent(self, event) -> None:
        self.tab.shutdown()
        self.closed.emit(self)
        event.accept()
