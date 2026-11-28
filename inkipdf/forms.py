"""AcroForm field filler dialog."""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QFormLayout, QLabel, QLineEdit, QScrollArea,
                             QVBoxLayout, QWidget)


class FormFillerDialog(QDialog):
    def __init__(self, fields: list[dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fill form fields")
        self.setMinimumWidth(500)
        self.fields = fields
        self.widgets: dict[str, QWidget] = {}
        layout = QVBoxLayout(self)
        container = QWidget(self)
        form = QFormLayout(container)
        for field in fields:
            name = str(field.get("name") or "field")
            kind = str(field.get("type") or "Text")
            value = field.get("value")
            if kind in {"CheckBox", "RadioButton"}:
                widget = QCheckBox(name)
                widget.setChecked(bool(value) and str(value).lower() not in {"off", "false", "0"})
            elif kind in {"ComboBox", "ListBox"}:
                widget = QComboBox()
                choices = [str(choice) for choice in (field.get("choices") or [])]
                widget.addItems(choices)
                if value is not None and str(value) in choices:
                    widget.setCurrentText(str(value))
            else:
                widget = QLineEdit("" if value is None else str(value))
            self.widgets[name] = widget
            form.addRow(QLabel(f"{name}  ({kind})"), widget)
        if not fields:
            layout.addWidget(QLabel("This page has no form fields."))
        else:
            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setWidget(container)
            scroll.setMaximumHeight(480)
            layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for name, widget in self.widgets.items():
            if isinstance(widget, QCheckBox):
                result[name] = bool(widget.isChecked())
            elif isinstance(widget, QComboBox):
                result[name] = widget.currentText()
            elif isinstance(widget, QLineEdit):
                result[name] = widget.text()
        return result
