"""Ctrl+K command palette: type to run any action, jump to a page or open a file."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QEvent, QObject, QSize, Qt
from PyQt6.QtGui import QAction, QKeyEvent
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QVBoxLayout, QWidget)

from .ui_theme import active_theme


@dataclass
class Command:
    title: str
    hint: str
    run: Callable[[], None]
    group: str = ""
    keywords: str = ""


def _score(query: str, text: str) -> float | None:
    """Fuzzy subsequence score; higher is better, None means no match."""
    if not query:
        return 0.0
    q = query.lower()
    t = text.lower()
    if q in t:
        return 100.0 - t.index(q) - 0.1 * len(t)
    pos = -1
    score = 0.0
    streak = 0
    for ch in q:
        nxt = t.find(ch, pos + 1)
        if nxt < 0:
            return None
        streak = streak + 1 if nxt == pos + 1 else 0
        boundary = nxt == 0 or t[nxt - 1] in " -_/·("
        score += 1.0 + streak * 1.5 + (3.0 if boundary else 0.0)
        pos = nxt
    return score - 0.05 * len(t)


class _Row(QWidget):
    def __init__(self, command: Command, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(10)
        title = QLabel(command.title, self)
        layout.addWidget(title, 1)
        theme = active_theme()
        title.setStyleSheet(f"color: {theme.text}; background: transparent;")
        if command.group:
            group = QLabel(command.group, self)
            group.setStyleSheet(f"color: {theme.muted}; background: transparent;")
            layout.addWidget(group)
        if command.hint:
            hint = QLabel(command.hint, self)
            hint.setStyleSheet(
                f"color: {theme.muted}; background: {theme.card}; border: 1px solid {theme.border};"
                "border-radius: 5px; padding: 1px 7px; font-family: monospace;"
            )
            layout.addWidget(hint)


class CommandPalette(QFrame):
    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window_ref = window
        self.setObjectName("Palette")
        self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Type a command, a page number, or a file name…")
        self.input.textChanged.connect(self._refresh)
        self.input.installEventFilter(self)
        layout.addWidget(self.input)
        self.list = QListWidget(self)
        self.list.setUniformItemSizes(True)
        self.list.itemActivated.connect(self._activate)
        self.list.itemClicked.connect(self._activate)
        layout.addWidget(self.list)
        self.commands: list[Command] = []

    # -- data ------------------------------------------------------------
    def _collect(self) -> list[Command]:
        window = self.window_ref
        commands: list[Command] = []
        seen: set[str] = set()
        for action, group in window.palette_actions():
            if not isinstance(action, QAction) or not action.isEnabled():
                continue
            title = action.text().replace("&", "").rstrip("…").strip()
            if not title or title in seen:
                continue
            seen.add(title)
            hint = action.shortcut().toString(action.shortcut().SequenceFormat.NativeText)
            commands.append(Command(title, hint, action.trigger, group,
                                    action.toolTip() or ""))
        for path in window.settings.last_files[: window.settings.recent_limit]:
            name = Path(path).name
            commands.append(Command(f"Open {name}", "", lambda p=path: window.open_path(p),
                                    "Recent", path))
        return commands

    # -- behaviour -------------------------------------------------------
    def open(self) -> None:
        self.commands = self._collect()
        theme = active_theme()
        self.setStyleSheet(f"""
            QFrame#Palette {{ background: {theme.dialog_bg}; border: 1px solid {theme.border_strong};
                              border-radius: 14px; }}
            QFrame#Palette QLineEdit {{ background: transparent; border: none; color: {theme.text};
                              border-bottom: 1px solid {theme.border}; border-radius: 0;
                              padding: 13px 16px; font-size: 15px; }}
            QFrame#Palette QListWidget {{ background: transparent; border: none; padding: 6px; }}
            QFrame#Palette QListWidget::item {{ border-radius: 8px; padding: 0; }}
            QFrame#Palette QListWidget::item:selected {{ background: {theme.accent_soft};
                              border: 1px solid {theme.accent_soft_border}; }}
            QFrame#Palette QListWidget::item:hover {{ background: {theme.chrome_hover}; }}
        """)
        window = self.window_ref
        width = min(640, max(420, int(window.width() * 0.5)))
        self.resize(width, 420)
        top_left = window.mapToGlobal(window.rect().topLeft())
        self.move(top_left.x() + (window.width() - width) // 2, top_left.y() + 70)
        self.input.clear()
        self._refresh("")
        self.show()
        self.input.setFocus()

    def _refresh(self, text: str) -> None:
        self.list.clear()
        query = text.strip()
        entries: list[tuple[float, Command]] = []
        tab = self.window_ref.current_tab()
        if query.isdigit() and tab is not None and tab.page_count:
            page = max(1, min(int(query), tab.page_count))
            entries.append((1e6, Command(f"Go to page {page}", "", lambda p=page: tab.jump_to_page(p - 1),
                                         "Navigate")))
        for command in self.commands:
            score = _score(query, f"{command.title} {command.group} {command.keywords}")
            title_score = _score(query, command.title)
            if title_score is not None:
                score = max(score or 0.0, title_score + 5.0)
            if score is None:
                continue
            if not query and command.group == "Recent":
                score -= 50.0
            entries.append((score, command))
        entries.sort(key=lambda item: -item[0])
        for _score_value, command in entries[:60]:
            item = QListWidgetItem(self.list)
            item.setData(Qt.ItemDataRole.UserRole, command)
            row = _Row(command)
            item.setSizeHint(QSize(0, 36))
            self.list.setItemWidget(item, row)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _activate(self, item: QListWidgetItem | None = None) -> None:
        item = item or self.list.currentItem()
        if item is None:
            return
        command = item.data(Qt.ItemDataRole.UserRole)
        self.hide()
        if command is not None:
            command.run()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                count = self.list.count()
                if count:
                    step = 1 if key == Qt.Key.Key_Down else -1
                    self.list.setCurrentRow((self.list.currentRow() + step) % count)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._activate()
                return True
            if key == Qt.Key.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(obj, event)
