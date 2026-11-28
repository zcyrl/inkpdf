"""Inline search bar."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QToolButton,
                             QWidget)


class FindBar(QWidget):
    search_requested = pyqtSignal(str, bool, bool)
    next_requested = pyqtSignal()
    previous_requested = pyqtSignal()
    opened = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("floatingFindBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(4)
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Search in document")
        self.edit.setClearButtonEnabled(True)
        self.case_button = QToolButton(self)
        self.case_button.setText("Aa")
        self.case_button.setCheckable(True)
        self.case_button.setToolTip("Match case")
        self.word_button = QToolButton(self)
        self.word_button.setText("W")
        self.word_button.setCheckable(True)
        self.word_button.setToolTip("Whole words only")
        self.previous_button = QToolButton(self)
        self.previous_button.setText("‹")
        self.previous_button.setToolTip("Previous match")
        self.next_button = QToolButton(self)
        self.next_button.setText("›")
        self.next_button.setToolTip("Next match")
        self.count_label = QLabel("0/0", self)
        self.count_label.setMinimumWidth(48)
        self.close_button = QToolButton(self)
        self.close_button.setText("×")
        self.close_button.setToolTip("Close search")
        for widget in (self.edit, self.case_button, self.word_button, self.previous_button,
                       self.next_button, self.count_label, self.close_button):
            layout.addWidget(widget)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self._emit_search)
        self._last_emitted: tuple[str, bool, bool] = ("", False, False)
        self.edit.textChanged.connect(self._debounce.start)
        self.edit.returnPressed.connect(self._on_return)
        self.case_button.toggled.connect(self._emit_search)
        self.word_button.toggled.connect(self._emit_search)
        self.next_button.clicked.connect(self.next_requested)
        self.previous_button.clicked.connect(self.previous_requested)
        self.close_button.clicked.connect(self._close)
        self.hide()

    def _current_query_key(self) -> tuple[str, bool, bool]:
        return (self.edit.text(), self.case_button.isChecked(), self.word_button.isChecked())

    def _emit_search(self) -> None:
        self._debounce.stop()
        key = self._current_query_key()
        self._last_emitted = key
        self.search_requested.emit(*key)

    def _on_return(self) -> None:
        from PyQt6.QtWidgets import QApplication

        if self._debounce.isActive() or self._current_query_key() != self._last_emitted:
            self._emit_search()
            return
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.previous_requested.emit()
        else:
            self.next_requested.emit()

    def _close(self) -> None:
        self._debounce.stop()
        self._last_emitted = ("", False, False)
        self.hide()
        self.closed.emit()

    def open(self, text: str = "") -> None:
        self.show()
        self.raise_()
        self.opened.emit()
        self.edit.setFocus()
        if text:
            self.edit.blockSignals(True)
            self.edit.setText(text)
            self.edit.blockSignals(False)
            self.edit.selectAll()
            self._emit_search()
        elif self.edit.text():
            self.edit.selectAll()

    def set_count(self, current: int, total: int) -> None:
        self.count_label.setText(f"{current}/{total}" if total else "0/0")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._close()
            event.accept()
            return
        if event.key() == Qt.Key.Key_F3:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.previous_requested.emit()
            else:
                self.next_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)
