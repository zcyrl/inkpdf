"""Settings dialog."""

from __future__ import annotations

from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QFormLayout, QSpinBox, QVBoxLayout, QWidget)

from .settings import Settings
from .ui_theme import THEMES


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("InkPDF settings")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.theme = QComboBox()
        for theme in THEMES.values():
            self.theme.addItem(theme.name, theme.id)
        current = self.theme.findData(settings.theme)
        self.theme.setCurrentIndex(max(0, current))
        form.addRow("Theme", self.theme)

        self.page_mode = QComboBox()
        self.page_mode.addItems(["continuous", "single", "two", "book"])
        self.page_mode.setCurrentText(settings.page_mode)
        form.addRow("Default page layout", self.page_mode)

        self.default_zoom = QComboBox()
        self.default_zoom.addItems(["fit-width", "fit-page", "actual"])
        self.default_zoom.setCurrentText(settings.default_zoom)
        form.addRow("Default zoom", self.default_zoom)

        self.vim = QCheckBox("Enable vim keys (j/k/gg/G)")
        self.vim.setChecked(settings.vim_keys)
        form.addRow(self.vim)

        self.ruler = QCheckBox("Reading ruler / line focus")
        self.ruler.setChecked(settings.reading_ruler)
        form.addRow(self.ruler)

        self.answers = QCheckBox("Show written answers when opening")
        self.answers.setChecked(settings.show_answers)
        form.addRow(self.answers)

        self.synced = QCheckBox("Sync split-view scrolling")
        self.synced.setChecked(settings.synced_scroll)
        form.addRow(self.synced)

        self.dehyphenate = QCheckBox("Join hyphenated line breaks when copying")
        self.dehyphenate.setChecked(settings.dehyphenate_copy)
        form.addRow(self.dehyphenate)

        self.persist_size = QCheckBox("Keep handwriting size between sessions")
        self.persist_size.setChecked(settings.handwriting_persist_size)
        form.addRow(self.persist_size)

        self.realism = QCheckBox("Handwriting realism jitter")
        self.realism.setChecked(settings.handwriting_realism)
        form.addRow(self.realism)

        self.timer = QSpinBox()
        self.timer.setRange(1, 600)
        self.timer.setValue(settings.timer_minutes)
        self.timer.setSuffix(" min")
        form.addRow("Exam timer length", self.timer)

        self.cache = QSpinBox()
        self.cache.setRange(64, 4096)
        self.cache.setValue(settings.cache_mb)
        self.cache.setSuffix(" MB")
        form.addRow("Render cache budget", self.cache)

        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self) -> None:
        s = self.settings
        s.theme = str(self.theme.currentData() or s.theme)
        s.page_mode = self.page_mode.currentText()
        s.default_zoom = self.default_zoom.currentText()
        s.vim_keys = self.vim.isChecked()
        s.reading_ruler = self.ruler.isChecked()
        s.show_answers = self.answers.isChecked()
        s.synced_scroll = self.synced.isChecked()
        s.dehyphenate_copy = self.dehyphenate.isChecked()
        s.handwriting_persist_size = self.persist_size.isChecked()
        s.handwriting_realism = self.realism.isChecked()
        s.timer_minutes = self.timer.value()
        s.cache_mb = self.cache.value()
        s.save()
