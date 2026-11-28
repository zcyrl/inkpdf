"""Handwriting style popover: fonts, ink colours, size and realism."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QDoubleSpinBox,
                             QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QMenu, QPushButton, QVBoxLayout,
                             QWidget, QWidgetAction)

from . import fonts_ui
from .settings import Settings


class InkMenu(QMenu):
    font_selected = pyqtSignal(str)
    color_selected = pyqtSignal(str)
    size_changed = pyqtSignal(float)
    realism_changed = pyqtSignal(bool)

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__("Handwriting", parent)
        self.settings = settings
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        self.preview = QLabel("The quick brown fox jumps", panel)
        self.preview.setMinimumWidth(280)
        self.preview.setMinimumHeight(54)
        layout.addWidget(self.preview)

        layout.addWidget(QLabel("Writing font", panel))
        self.font_list = QListWidget(panel)
        self.font_list.setMinimumHeight(200)
        self.font_list.setMaximumHeight(240)
        self._fonts = fonts_ui.discover_handwriting_fonts()
        self._registered = [fonts_ui.register_font(path) for _family, path in self._fonts]
        selected = 0
        current = str(settings.handwriting_font)
        for index, (family, path) in enumerate(self._fonts):
            item = QListWidgetItem(family)
            item.setData(Qt.ItemDataRole.UserRole, path)
            font = QFont(self._registered[index])
            font.setPixelSize(16)
            item.setFont(font)
            self.font_list.addItem(item)
            if current and Path(current) == Path(path):
                selected = index
        self.font_list.setCurrentRow(selected)
        self.font_list.currentRowChanged.connect(self._font_row_changed)
        layout.addWidget(self.font_list)

        layout.addWidget(QLabel("Ink", panel))
        colors = QHBoxLayout()
        for name, color in (
            ("Blue", "#1a3fb5"),
            ("Black", "#111114"),
            ("Pencil", "#55565c"),
            ("Red", "#c81e1e"),
            ("Green", "#15803d"),
        ):
            button = QPushButton(name, panel)
            button.setFixedHeight(26)
            button.setStyleSheet(
                f"QPushButton {{ background: {color}; color: white; border-radius: 5px; padding: 2px 8px; }}"
            )
            button.clicked.connect(lambda checked=False, c=color: self._choose_color(c))
            colors.addWidget(button)
        custom = QPushButton("Custom…", panel)
        custom.clicked.connect(self._custom_color)
        colors.addWidget(custom)
        layout.addLayout(colors)

        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Size (pt)", panel))
        self.size_box = QDoubleSpinBox(panel)
        self.size_box.setRange(6.0, 72.0)
        self.size_box.setDecimals(1)
        self.size_box.setSingleStep(1.0)
        self.size_box.setValue(float(settings.handwriting_size) if settings.handwriting_size > 0 else 14.0)
        self.size_box.valueChanged.connect(self._on_size_spin)
        size_row.addWidget(self.size_box)
        self.persist_size = QCheckBox("Keep size", panel)
        self.persist_size.setChecked(settings.handwriting_persist_size)
        self.persist_size.toggled.connect(self._persist_toggled)
        size_row.addWidget(self.persist_size)
        layout.addLayout(size_row)

        self.realism = QCheckBox("Realism jitter", panel)
        self.realism.setChecked(settings.handwriting_realism)
        self.realism.toggled.connect(self.realism_changed)
        layout.addWidget(self.realism)

        action = QWidgetAction(self)
        action.setDefaultWidget(panel)
        self.addAction(action)
        self._apply_preview(self._registered[selected] if self._registered else "Caveat")

    def _on_size_spin(self, value: float) -> None:
        self.settings.handwriting_persist_size = True
        self.persist_size.blockSignals(True)
        self.persist_size.setChecked(True)
        self.persist_size.blockSignals(False)
        self.size_changed.emit(float(value))

    def sync_controls(
        self,
        fontfile: str | None = None,
        size: float | None = None,
        color_hex: str | None = None,
    ) -> None:
        target_font = fontfile if fontfile is not None else str(self.settings.handwriting_font)
        if target_font:
            for idx, (_family, path) in enumerate(self._fonts):
                if Path(target_font) == Path(path):
                    self.font_list.blockSignals(True)
                    self.font_list.setCurrentRow(idx)
                    self.font_list.blockSignals(False)
                    self._apply_preview(self._registered[idx])
                    break
        if size is not None and size > 0:
            self.size_box.blockSignals(True)
            self.size_box.setValue(float(size))
            self.size_box.blockSignals(False)
        if color_hex is not None:
            row = max(0, self.font_list.currentRow())
            fam = self._registered[row] if 0 <= row < len(self._registered) else "Caveat"
            self._apply_preview(fam)

    def _apply_preview(self, family: str) -> None:
        color = QColor(self.settings.handwriting_color).name()
        self.preview.setStyleSheet(
            f"font-family: '{family}'; font-size: 24px; color: {color};"
            "background: #f7f6f2; border-radius: 6px; padding: 4px 8px;"
        )

    def _font_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._fonts):
            _family, path = self._fonts[row]
            self._apply_preview(self._registered[row])
            self.font_selected.emit(path)

    def _choose_color(self, color: str) -> None:
        self.settings.handwriting_color = color
        current = str(self.settings.handwriting_font)
        family = self._registered[0] if self._registered else "Caveat"
        for index, (_name, path) in enumerate(self._fonts):
            if current and Path(current) == Path(path):
                family = self._registered[index]
        self._apply_preview(family)
        self.color_selected.emit(color)

    def _custom_color(self) -> None:
        color = QColorDialog.getColor(QColor(self.settings.handwriting_color), self, "Ink color")
        if color.isValid():
            self._choose_color(color.name())

    def _persist_toggled(self, enabled: bool) -> None:
        self.settings.handwriting_persist_size = enabled
        if enabled:
            self.size_changed.emit(self.size_box.value())
