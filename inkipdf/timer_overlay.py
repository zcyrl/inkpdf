"""Exam countdown overlay with pause and reset."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QHBoxLayout, QInputDialog, QLabel, QPushButton,
                             QVBoxLayout, QWidget)

from .ui_theme import active_theme


class TimerOverlay(QWidget):
    finished = pyqtSignal()
    minutes_changed = pyqtSignal(int)

    def __init__(self, minutes: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.minutes = max(1, int(minutes))
        self.remaining = self.minutes * 60
        self.running = False
        self.setObjectName("examTimer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.refresh_theme()
        self.setFixedWidth(230)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)
        self.label = QLabel("105:00", self)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.label.font()
        font.setPointSize(24)
        font.setBold(True)
        self.label.setFont(font)
        layout.addWidget(self.label)
        buttons = QHBoxLayout()
        self.pause_button = QPushButton("Start", self)
        self.pause_button.clicked.connect(self.toggle_pause)
        self.reset_button = QPushButton("Reset", self)
        self.reset_button.clicked.connect(self.reset)
        self.set_button = QPushButton("Set", self)
        self.set_button.clicked.connect(self.ask_minutes)
        buttons.addWidget(self.pause_button)
        buttons.addWidget(self.reset_button)
        buttons.addWidget(self.set_button)
        self.close_button = QPushButton("✕", self)
        self.close_button.setFixedWidth(26)
        self.close_button.setToolTip("Hide timer (T shows it again)")
        self.close_button.clicked.connect(self.hide)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._update()

    def refresh_theme(self) -> None:
        """Rebuild the panel colours from the active theme."""
        theme = active_theme()
        self.setStyleSheet(
            f"#examTimer {{ background: {theme.timer_bg}; border: 1px solid {theme.timer_border};"
            f" border-radius: 10px; }} QLabel {{ color: {theme.timer_text}; font-size: 22px; }}"
            " QPushButton { padding: 3px 8px; }"
        )
        if hasattr(self, "label"):
            self._update()

    def start(self) -> None:
        self.running = True
        self._timer.start()
        self.pause_button.setText("Pause")
        self._update()

    def toggle_pause(self) -> None:
        if self.remaining <= 0:
            return
        if self.running:
            self.running = False
            self._timer.stop()
            self.pause_button.setText("Resume")
        else:
            self.start()

    def reset(self) -> None:
        self.remaining = self.minutes * 60
        self.running = False
        self._timer.stop()
        self.pause_button.setText("Start")
        self._update()

    def ask_minutes(self) -> None:
        minutes, ok = QInputDialog.getInt(
            self, "Exam timer", "Minutes:", self.minutes, 1, 600
        )
        if ok:
            self.minutes = minutes
            self.remaining = minutes * 60
            self.running = False
            self._timer.stop()
            self.pause_button.setText("Start")
            self.minutes_changed.emit(minutes)
            self._update()

    def _tick(self) -> None:
        if not self.running:
            return
        self.remaining -= 1
        if self.remaining <= 0:
            self.remaining = 0
            self.running = False
            self._timer.stop()
            self.pause_button.setText("Done")
            self.finished.emit()
        self._update()

    def _update(self) -> None:
        minutes, seconds = divmod(max(0, self.remaining), 60)
        self.label.setText(f"{minutes:02d}:{seconds:02d}")
        if self.remaining <= 120:
            color = "#ff5555"
        elif self.remaining <= 600:
            color = "#ffb347"
        else:
            color = active_theme().timer_text
        self.label.setStyleSheet(f"color: {color};")
