"""Copy text style or page pixel colour into the writing style."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor

from .base import BaseTool


class EyedropperTool(BaseTool):
    name = "eyedropper"
    cursor = Qt.CursorShape.CrossCursor

    def activate(self) -> None:
        self.tab.message("Eyedropper: click text for its style, or empty space for a colour")

    def mouse_press(self, page: int | None, point: QPointF | None, event: Any) -> bool:
        if page is None or point is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        self.tab.request_pick_style(
            page, point.x(), point.y(), lambda data: self._style_picked(page, point, data)
        )
        return True

    def _style_picked(self, page: int, point: QPointF, data: dict[str, Any]) -> None:
        if self.tab.tool is not self:
            return
        settings = self.tab.settings
        if not data.get("found"):
            self.tab.request_pixel_color(page, point.x(), point.y(), self._pixel_picked)
            return
        style = data.get("style") or {}
        font = data.get("font") or {}
        color = tuple(style.get("color") or (0, 0, 0))
        if font.get("fontfile"):
            settings.handwriting_font = str(font["fontfile"])
        settings.handwriting_color = "#%02x%02x%02x" % color
        settings.handwriting_size = float(style.get("size", 0.0) or 0.0)
        settings.handwriting_persist_size = True
        settings.save()
        if hasattr(self.tab.main, "sync_writing_controls"):
            self.tab.main.sync_writing_controls(
                fontfile=settings.handwriting_font,
                size=settings.handwriting_size,
                color_hex=settings.handwriting_color,
            )
        self.tab.refresh_ink_style()
        name = font.get("display_name") or style.get("font") or "font"
        self.tab.message(
            f"Picked {name} {float(style.get('size', 0)):.1f} pt  #{color[0]:02x}{color[1]:02x}{color[2]:02x}"
        )
        self.tab.set_tool_name("write")

    def _pixel_picked(self, color: tuple[int, int, int]) -> None:
        if self.tab.tool is not self:
            return
        self.tab.settings.handwriting_color = "#%02x%02x%02x" % color
        self.tab.settings.save()
        if hasattr(self.tab.main, "sync_writing_controls"):
            self.tab.main.sync_writing_controls(color_hex=self.tab.settings.handwriting_color)
        self.tab.refresh_ink_style()
        self.tab.message(
            f"Picked colour #{color[0]:02x}{color[1]:02x}{color[2]:02x}"
        )
        self.tab.set_tool_name("write")
