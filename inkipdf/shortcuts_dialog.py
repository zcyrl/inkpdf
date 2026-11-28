"""The keyboard cheat sheet (F1).

Built from the window's real actions, so it can never drift out of date,
plus the in-text keys of Direct-Write that are not window actions.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (QDialog, QGridLayout, QLabel, QLineEdit,
                             QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .ui_theme import active_theme

WRITING_KEYS: list[tuple[str, str]] = [
    ("Click a line", "Start writing there (clicking just above it works too)"),
    ("Enter", "Next answer line"),
    ("Tab / Shift+Tab", "Next / previous question block"),
    ("Esc", "Finish this answer, stay in Write (Esc again: Select)"),
    ("Ctrl+Z / Ctrl+Shift+Z", "Undo / redo inside the answer"),
    ("Ctrl+Backspace", "Delete the previous word"),
    ("Ctrl+B / Ctrl+I / Ctrl+U", "Bold / italic / underline"),
    ("Ctrl+[ / Ctrl+]", "Smaller / larger handwriting"),
    ("Alt+1 … Alt+5", "Switch ink colour"),
    ("Ctrl+Shift+L", "Bullet list"),
    ("Click your writing", "Re-open it for editing"),
]

READING_KEYS: list[tuple[str, str]] = [
    ("← / →", "Previous / next page"),
    ("↑ / ↓ / Space", "Scroll"),
    ("Home / End", "First / last page"),
    ("Ctrl+scroll", "Zoom around the cursor"),
    ("Hold Space + drag", "Pan the page"),
]


def _keys(action: Any) -> str:
    sequences = action.shortcuts() or [action.shortcut()]
    texts = [seq.toString(QKeySequence.SequenceFormat.NativeText) for seq in sequences]
    return "  /  ".join(text for text in texts if text)


class ShortcutsDialog(QDialog):
    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.setWindowTitle("Keyboard shortcuts")
        self.resize(980, 700)
        theme = active_theme()
        self.setStyleSheet(f"QDialog {{ background: {theme.dialog_bg}; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 10)
        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText("Filter shortcuts…")
        self.filter.textChanged.connect(self._apply_filter)
        outer.addWidget(self.filter)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        outer.addWidget(scroll, 1)
        body = QWidget(scroll)
        scroll.setWidget(body)
        grid = QGridLayout(body)
        grid.setContentsMargins(4, 14, 4, 14)
        grid.setHorizontalSpacing(40)
        grid.setVerticalSpacing(22)
        self._rows: list[tuple[str, QLabel, QLabel]] = []
        self._headings: list[tuple[QLabel, list[int]]] = []

        sections: list[tuple[str, list[tuple[str, str]]]] = [("Writing answers", WRITING_KEYS),
                                                             ("Reading", READING_KEYS)]
        for title, actions in window.palette_groups():
            rows = [(keys, label) for label, keys in
                    ((a.text().replace("&", "").rstrip("…"), _keys(a)) for a in actions) if keys]
            if rows:
                sections.append((title, rows))

        for index, (title, rows) in enumerate(sections):
            box = QWidget(body)
            layout = QGridLayout(box)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setHorizontalSpacing(14)
            layout.setVerticalSpacing(7)
            heading = QLabel(title, box)
            heading.setStyleSheet(f"color: {theme.accent}; font-weight: 700; font-size: 14px;")
            layout.addWidget(heading, 0, 0, 1, 2)
            members: list[int] = []
            for row, (keys, label) in enumerate(rows, start=1):
                key_label = QLabel(keys, box)
                key_label.setStyleSheet(
                    f"color: {theme.text}; background: {theme.card}; border: 1px solid {theme.border_strong};"
                    "border-radius: 6px; padding: 2px 8px; font-family: monospace;"
                )
                key_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                text = QLabel(label, box)
                text.setStyleSheet(f"color: {theme.text};")
                text.setWordWrap(True)
                layout.addWidget(key_label, row, 0,
                                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                layout.addWidget(text, row, 1)
                members.append(len(self._rows))
                self._rows.append((f"{keys} {label} {title}".lower(), key_label, text))
            layout.setColumnStretch(1, 1)
            self._headings.append((heading, members))
            grid.addWidget(box, index // 2, index % 2, Qt.AlignmentFlag.AlignTop)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.filter.setFocus()

    def _apply_filter(self, text: str) -> None:
        query = text.strip().lower()
        for haystack, key_label, label in self._rows:
            visible = not query or all(part in haystack for part in query.split())
            key_label.setVisible(visible)
            label.setVisible(visible)
        for heading, members in self._headings:
            heading.setVisible(any(self._rows[i][1].isVisibleTo(self) or not query for i in members)
                               if members else True)
