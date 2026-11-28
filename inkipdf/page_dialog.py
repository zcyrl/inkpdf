"""Insert blank pages dialog with a live notebook-grid preview."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QComboBox,
                             QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QSpinBox, QVBoxLayout, QWidget)

MM = 72.0 / 25.4
A4_MM = (210.0, 297.0)
LETTER_MM = (215.9, 279.4)

PATTERNS = [
    ("blank", "Blank"),
    ("lined", "Lined"),
    ("squared", "Squared"),
    ("dotted", "Dotted"),
    ("graph", "Graph"),
    ("staff", "Music staff"),
]
PATTERN_SPACING = {
    "blank": 8.0,
    "lined": 8.0,
    "squared": 5.0,
    "dotted": 5.0,
    "graph": 5.0,
    "staff": 12.0,
}


class PagePreview(QWidget):
    """White page mock-up of the chosen size, grid and header."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(250, 330)
        self.page_mm = A4_MM
        self.grid = {
            "pattern": "lined",
            "spacing_mm": 8.0,
            "margin_mm": 10.0,
            "color": "#8a8f98",
            "header": False,
            "title": "",
            "name_date": False,
        }

    def set_page(self, page_mm: tuple[float, float]) -> None:
        self.page_mm = page_mm
        self.update()

    def set_grid(self, grid: dict[str, Any]) -> None:
        self.grid = dict(grid)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outer = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        page_w, page_h = self.page_mm
        scale = min(outer.width() / page_w, outer.height() / page_h)
        width = page_w * scale
        height = page_h * scale
        rect = QRectF(
            outer.center().x() - width / 2,
            outer.center().y() - height / 2,
            width,
            height,
        )
        painter.setPen(QPen(QColor("#c8c4ba"), 1))
        painter.setBrush(QColor("#ffffff"))
        painter.drawRect(rect)

        pattern = str(self.grid.get("pattern", "blank"))
        spacing = max(2.0, float(self.grid.get("spacing_mm", 5.0))) * scale
        margin = max(0.0, float(self.grid.get("margin_mm", 10.0))) * scale
        color = QColor(str(self.grid.get("color", "#8a8f98")))
        left = rect.left() + margin
        right = rect.right() - margin
        top = rect.top() + margin
        bottom = rect.bottom() - margin

        if bool(self.grid.get("header")):
            title = str(self.grid.get("title") or "").strip()
            row = top
            if title:
                painter.setPen(QColor("#303038"))
                painter.setFont(QFont("Helvetica", 9, QFont.Weight.Bold))
                painter.drawText(
                    QRectF(left, row, max(10.0, right - left), 18.0),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                    title,
                )
                row += 18.0
            if bool(self.grid.get("name_date")):
                painter.setPen(QColor("#6c6c72"))
                painter.setFont(QFont("Helvetica", 6))
                painter.drawText(
                    QPointF(left, row + 10.0),
                    "Name: ____________________    Date: ____________",
                )
                row += 18.0
            top = row + 3.0

        pen = QPen(QColor(color.red(), color.green(), color.blue(), 110), 0.8)
        painter.setPen(pen)
        if pattern == "lined":
            y = top + spacing
            while y <= bottom:
                painter.drawLine(QPointF(left, y), QPointF(right, y))
                y += spacing
        elif pattern == "squared":
            y = top
            while y <= bottom:
                painter.drawLine(QPointF(left, y), QPointF(right, y))
                y += spacing
            x = left
            while x <= right:
                painter.drawLine(QPointF(x, top), QPointF(x, bottom))
                x += spacing
        elif pattern == "dotted":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), 190))
            y = top
            while y <= bottom:
                x = left
                while x <= right:
                    painter.drawEllipse(QPointF(x, y), 0.9, 0.9)
                    x += spacing
                y += spacing
            painter.setBrush(Qt.BrushStyle.NoBrush)
        elif pattern == "graph":
            minor = QColor(color)
            minor.setAlpha(70)
            minor_pen = QPen(minor, 0.5)
            x = left
            while x <= right:
                painter.setPen(minor_pen)
                painter.drawLine(QPointF(x, top), QPointF(x, bottom))
                x += spacing / 5.0
            y = top
            while y <= bottom:
                painter.setPen(minor_pen)
                painter.drawLine(QPointF(left, y), QPointF(right, y))
                y += spacing / 5.0
            painter.setPen(pen)
            y = top
            while y <= bottom:
                painter.drawLine(QPointF(left, y), QPointF(right, y))
                y += spacing
            x = left
            while x <= right:
                painter.drawLine(QPointF(x, top), QPointF(x, bottom))
                x += spacing
        elif pattern == "staff":
            stave_gap = spacing
            line_gap = 2.0 * scale
            y = top
            while y + 4.0 * line_gap <= bottom:
                for line in range(5):
                    painter.drawLine(
                        QPointF(left, y + line * line_gap),
                        QPointF(right, y + line * line_gap),
                    )
                y += max(stave_gap, 5.0 * line_gap)
        painter.end()


class InsertPageDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        *,
        anchor: int,
        position: str,
        page_count: int,
        current_size: tuple[float, float],
        defaults: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Insert blank pages")
        self.anchor = int(anchor)
        self.page_count = int(page_count)
        self.current_size = (float(current_size[0]), float(current_size[1]))
        defaults = dict(defaults or {})
        self._color = QColor(str(defaults.get("color", "#8a8f98")))
        if not self._color.isValid():
            self._color = QColor("#8a8f98")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 12)
        header = QLabel("Add fresh paper to this document", self)
        header.setStyleSheet("font-size: 15px; font-weight: 600;")
        outer.addWidget(header)
        hint = QLabel(
            "The pages are inserted into the PDF and every change can be undone with Ctrl+Z.",
            self,
        )
        hint.setWordWrap(True)
        outer.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(18)
        form = QFormLayout()
        form.setSpacing(8)
        body.addLayout(form, 1)

        self.position_combo = QComboBox(self)
        self.position_combo.addItem(f"After page {anchor + 1}", "after")
        self.position_combo.addItem(f"Before page {anchor + 1}", "before")
        self.position_combo.addItem("At the end of the document", "end")
        index = max(0, self.position_combo.findData(position))
        self.position_combo.setCurrentIndex(index)
        form.addRow("Position", self.position_combo)

        self.count_spin = QSpinBox(self)
        self.count_spin.setRange(1, 20)
        self.count_spin.setValue(max(1, min(20, int(defaults.get("count", 1)))))
        form.addRow("Number of pages", self.count_spin)

        self.size_combo = QComboBox(self)
        self.size_combo.addItem("Match current page", "match")
        self.size_combo.addItem("A4", "a4")
        self.size_combo.addItem("US Letter", "letter")
        self.size_combo.addItem("Custom size", "custom")
        size = str(defaults.get("page_size", "match"))
        self.size_combo.setCurrentIndex(max(0, self.size_combo.findData(size)))
        form.addRow("Page size", self.size_combo)

        self.orientation_combo = QComboBox(self)
        self.orientation_combo.addItem("Portrait", "portrait")
        self.orientation_combo.addItem("Landscape", "landscape")
        orientation = str(defaults.get("orientation", "portrait"))
        self.orientation_combo.setCurrentIndex(
            max(0, self.orientation_combo.findData(orientation))
        )
        form.addRow("Orientation", self.orientation_combo)

        custom_row = QHBoxLayout()
        self.width_spin = QDoubleSpinBox(self)
        self.width_spin.setRange(50.0, 1000.0)
        self.width_spin.setDecimals(1)
        self.width_spin.setSuffix(" mm")
        self.width_spin.setValue(float(defaults.get("custom_width_mm", 210.0)))
        self.height_spin = QDoubleSpinBox(self)
        self.height_spin.setRange(50.0, 1000.0)
        self.height_spin.setDecimals(1)
        self.height_spin.setSuffix(" mm")
        self.height_spin.setValue(float(defaults.get("custom_height_mm", 297.0)))
        custom_row.addWidget(self.width_spin)
        custom_row.addWidget(QLabel("×", self))
        custom_row.addWidget(self.height_spin)
        form.addRow("Custom size", custom_row)

        self.pattern_combo = QComboBox(self)
        for key, label in PATTERNS:
            self.pattern_combo.addItem(label, key)
        pattern = str(defaults.get("pattern", "lined"))
        self.pattern_combo.setCurrentIndex(
            max(0, self.pattern_combo.findData(pattern))
        )
        form.addRow("Paper style", self.pattern_combo)

        self.spacing_spin = QDoubleSpinBox(self)
        self.spacing_spin.setRange(2.0, 40.0)
        self.spacing_spin.setDecimals(1)
        self.spacing_spin.setSingleStep(0.5)
        self.spacing_spin.setSuffix(" mm")
        self.spacing_spin.setValue(
            float(defaults.get("spacing_mm", PATTERN_SPACING.get(pattern, 8.0)))
        )
        form.addRow("Spacing", self.spacing_spin)

        self.margin_spin = QDoubleSpinBox(self)
        self.margin_spin.setRange(0.0, 50.0)
        self.margin_spin.setDecimals(1)
        self.margin_spin.setSuffix(" mm")
        self.margin_spin.setValue(float(defaults.get("margin_mm", 10.0)))
        form.addRow("Margin", self.margin_spin)

        self.color_button = QPushButton(self)
        self.color_button.setToolTip("Choose the grid line colour")
        self.color_button.clicked.connect(self._pick_color)
        form.addRow("Line colour", self.color_button)

        self.header_check = QCheckBox("Add a header", self)
        self.header_check.setChecked(bool(defaults.get("header", False)))
        form.addRow("", self.header_check)

        self.title_edit = QLineEdit(self)
        self.title_edit.setPlaceholderText("Optional title, e.g. Biology notes")
        self.title_edit.setText(str(defaults.get("title", "")))
        form.addRow("Title", self.title_edit)

        self.name_date_check = QCheckBox("Name / date line", self)
        self.name_date_check.setChecked(bool(defaults.get("name_date", False)))
        form.addRow("", self.name_date_check)

        self.preview = PagePreview(self)
        body.addWidget(self.preview, 0)
        outer.addLayout(body, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self.position_combo.currentIndexChanged.connect(self._sync)
        self.count_spin.valueChanged.connect(self._sync)
        self.size_combo.currentIndexChanged.connect(self._sync)
        self.orientation_combo.currentIndexChanged.connect(self._sync)
        self.width_spin.valueChanged.connect(self._sync)
        self.height_spin.valueChanged.connect(self._sync)
        self.pattern_combo.currentIndexChanged.connect(self._pattern_changed)
        self.spacing_spin.valueChanged.connect(self._sync)
        self.margin_spin.valueChanged.connect(self._sync)
        self.header_check.toggled.connect(self._sync)
        self.title_edit.textChanged.connect(self._sync)
        self.name_date_check.toggled.connect(self._sync)
        self._ready = False
        self._sync()
        self._ready = True
        self.resize(720, 560)

    def _pick_color(self) -> None:
        color = QColorDialog.getColor(self._color, self, "Grid line colour")
        if color.isValid():
            self._color = color
            self._sync()

    def _pattern_changed(self) -> None:
        if not self._ready:
            return
        pattern = str(self.pattern_combo.currentData())
        if pattern not in {"blank", "graph"}:
            self.spacing_spin.setValue(PATTERN_SPACING.get(pattern, 8.0))
        self._sync()

    def _page_mm(self) -> tuple[float, float]:
        if self.size_combo.currentData() == "match":
            return self.current_size[0] / MM, self.current_size[1] / MM
        if self.size_combo.currentData() == "a4":
            width, height = A4_MM
        elif self.size_combo.currentData() == "letter":
            width, height = LETTER_MM
        else:
            width, height = self.width_spin.value(), self.height_spin.value()
        if self.size_combo.currentData() != "custom" \
                and self.orientation_combo.currentData() == "landscape":
            width, height = height, width
        return width, height

    def _grid(self) -> dict[str, Any]:
        return {
            "pattern": str(self.pattern_combo.currentData()),
            "spacing_mm": float(self.spacing_spin.value()),
            "margin_mm": float(self.margin_spin.value()),
            "color": [self._color.red(), self._color.green(), self._color.blue()],
            "line_width": 0.5,
            "header": bool(self.header_check.isChecked()),
            "title": self.title_edit.text().strip(),
            "name_date": bool(self.name_date_check.isChecked()),
        }

    def _sync(self) -> None:
        custom = self.size_combo.currentData() == "custom"
        self.width_spin.setEnabled(custom)
        self.height_spin.setEnabled(custom)
        self.orientation_combo.setEnabled(self.size_combo.currentData() in {"a4", "letter"})
        self.title_edit.setEnabled(self.header_check.isChecked())
        self.name_date_check.setEnabled(self.header_check.isChecked())
        luminance = (
            0.299 * self._color.red()
            + 0.587 * self._color.green()
            + 0.114 * self._color.blue()
        )
        foreground = "#ffffff" if luminance < 140 else "#2c2c2c"
        self.color_button.setStyleSheet(
            f"background: {self._color.name()}; color: {foreground};"
            " min-width: 42px; min-height: 18px;"
        )
        self.color_button.setText(self._color.name())
        self.preview.set_page(self._page_mm())
        self.preview.set_grid(self._grid())

    def values(self) -> dict[str, Any]:
        width_mm, height_mm = self._page_mm()
        position = str(self.position_combo.currentData())
        if position == "before":
            at = self.anchor
        elif position == "after":
            at = self.anchor + 1
        else:
            at = self.page_count
        return {
            "at": at,
            "count": int(self.count_spin.value()),
            "width": width_mm * MM,
            "height": height_mm * MM,
            "grid": self._grid(),
            "defaults": {
                "pattern": str(self.pattern_combo.currentData()),
                "spacing_mm": float(self.spacing_spin.value()),
                "margin_mm": float(self.margin_spin.value()),
                "color": self._color.name(),
                "header": bool(self.header_check.isChecked()),
                "name_date": bool(self.name_date_check.isChecked()),
                "page_size": str(self.size_combo.currentData()),
                "orientation": str(self.orientation_combo.currentData()),
                "custom_width_mm": float(self.width_spin.value()),
                "custom_height_mm": float(self.height_spin.value()),
                "title": self.title_edit.text().strip(),
            },
        }
