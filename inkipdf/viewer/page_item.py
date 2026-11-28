"""One page rendered as a QGraphicsObject."""

from __future__ import annotations

import functools
import math
import sys
import traceback
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter,
                         QPainterPath, QPen, QPolygonF)
from PyQt6.QtWidgets import QGraphicsObject

from .. import fonts_ui
from ..ui_theme import active_theme


def _safe_paint(method):
    """Never let a paint error abort the whole application (PyQt6 aborts)."""
    @functools.wraps(method)
    def wrapper(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return method(self, *args, **kwargs)
        except Exception:
            print("PageItem paint error:\n" + traceback.format_exc(),
                  file=sys.stderr, flush=True)
    return wrapper


class PageItem(QGraphicsObject):
    def __init__(self, index: int, width: float, height: float, rotation: int = 0) -> None:
        super().__init__()
        self.index = index
        self.page_width = width
        self.page_height = height
        self.rotation = rotation
        self.zoom = 1.0
        self.image: QImage | None = None
        self._last_image: QImage | None = None
        self.image_scale = 0.0
        self.quality = ""
        self.tile_image: QImage | None = None
        self.tile_rect: tuple[float, float, float, float] | None = None
        self.tile_scale = 0.0
        self.words: list[dict[str, Any]] = []
        self.selection_rects: list[QRectF] = []
        self.search_rects: list[QRectF] = []
        self.active_search_rect: QRectF | None = None
        self.debug_words: list[QRectF] = []
        self.debug_lines: list[tuple[float, float, float]] = []
        self.show_debug = False
        self.preview_lines: list[dict[str, Any]] = []
        self.commit_lines: list[dict[str, Any]] = []
        self.preview_strokes: list[dict[str, Any]] = []
        self.preview_shapes: list[dict[str, Any]] = []
        self.preview_selections: list[tuple[float, float, float, float]] = []
        self.selected_write_rect: tuple[float, float, float, float] | None = None
        self.caret: tuple[float, float, float] | None = None
        self._preview_dirty = QRectF()
        self._selection_dirty = QRectF()
        self._search_dirty = QRectF()
        self.setFlag(QGraphicsObject.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)

    # -- geometry --------------------------------------------------------
    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.page_width * self.zoom, self.page_height * self.zoom)

    def opaqueArea(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.boundingRect())
        return path

    def page_rect(self) -> QRectF:
        return QRectF(0, 0, self.page_width, self.page_height)

    def set_zoom(self, zoom: float) -> None:
        if abs(self.zoom - zoom) < 1e-6:
            return
        self.prepareGeometryChange()
        self.zoom = zoom
        self._preview_dirty = QRectF()
        self._selection_dirty = QRectF()
        self._search_dirty = QRectF()
        self.update()

    def to_page(self, point: QPointF) -> QPointF:
        return QPointF(point.x() / self.zoom, point.y() / self.zoom)

    def to_item(self, point: QPointF) -> QPointF:
        return QPointF(point.x() * self.zoom, point.y() * self.zoom)

    # -- content ---------------------------------------------------------
    def set_image(self, image: QImage, image_scale: float, quality: str = "sharp") -> None:
        if (
            self.image is not None
            and self.quality == "sharp"
            and quality == "low"
            and abs(self.image_scale - self.zoom) < 0.05
        ):
            return
        self.image = image
        self._last_image = image
        self.image_scale = image_scale
        self.quality = quality
        if quality == "sharp" and self.commit_lines:
            self.commit_lines = []
        self.update()

    def set_tile(
        self,
        image: QImage,
        clip_rect: tuple[float, float, float, float],
        scale: float,
    ) -> None:
        """Overlay a razor-sharp viewport-clipped render for deep zoom."""
        self.tile_image = image
        self.tile_rect = clip_rect
        self.tile_scale = scale
        if self.commit_lines:
            self.commit_lines = []
        x0, y0, x1, y1 = clip_rect
        self.update(QRectF(x0 * self.zoom - 2, y0 * self.zoom - 2,
                           (x1 - x0) * self.zoom + 4, (y1 - y0) * self.zoom + 4))

    def clear_tile(self) -> None:
        if self.tile_image is not None:
            self.tile_image = None
            self.tile_rect = None
            self.tile_scale = 0.0

    def set_commit_overlay(self, lines: list[dict[str, Any]]) -> None:
        """Keep newly committed writing visible until the re-rendered page arrives."""
        self.commit_lines = list(lines)
        self.update()

    def clear_image(self) -> None:
        # Keep the last render visible while a fresh one is being produced.
        # Blank placeholder strips were painted over the typing preview and
        # looked like a "white box" bug around the caret.
        if self.image is not None:
            self._last_image = self.image
        self.image = None
        self.quality = ""
        self.tile_image = None
        self.tile_rect = None
        self.tile_scale = 0.0
        self.update()

    def _screen_rects(self, rects: list[QRectF]) -> QRectF:
        zoom = self.zoom
        result = QRectF()
        for box in rects:
            target = QRectF(box.x() * zoom, box.y() * zoom,
                            box.width() * zoom, box.height() * zoom)
            result = target if result.isNull() else result.united(target)
        return result

    def set_selection(self, rects: list[QRectF]) -> None:
        old = self._selection_dirty
        self.selection_rects = rects
        new = self._screen_rects(rects)
        self._selection_dirty = new
        if old.isNull() and new.isNull():
            return
        dirty = old if new.isNull() else (new if old.isNull() else old.united(new))
        self.update(dirty.adjusted(-1, -1, 1, 1))

    def set_search(
        self,
        rects: list[QRectF],
        active_rect: QRectF | None = None,
    ) -> None:
        old = self._search_dirty
        self.search_rects = rects
        self.active_search_rect = active_rect
        all_rects = list(rects)
        if active_rect is not None:
            all_rects.append(active_rect)
        new = self._screen_rects(all_rects)
        self._search_dirty = new
        if old.isNull() and new.isNull():
            return
        dirty = old if new.isNull() else (new if old.isNull() else old.united(new))
        self.update(dirty.adjusted(-3, -3, 3, 3))

    def set_debug(self, words: list[QRectF], lines: list[tuple[float, float, float]],
                  enabled: bool) -> None:
        self.debug_words = words
        self.debug_lines = lines
        self.show_debug = enabled
        self.update()

    def set_caret(self, caret: tuple[float, float, float] | None) -> None:
        old = self.caret
        if old is None and caret is None:
            return
        self.caret = caret
        regions = []
        for value in (old, caret):
            if value is None:
                continue
            x, top, bottom = value
            regions.append(QRectF(
                (x - 5) * self.zoom - 4,
                (top - 3) * self.zoom - 4,
                10 * self.zoom + 8,
                (bottom - top + 6) * self.zoom + 8,
            ))
        if regions:
            rect = regions[0]
            for region in regions[1:]:
                rect = rect.united(region)
            self.update(rect)
        else:
            self.update()

    def _preview_rect(self) -> QRectF:
        zoom = self.zoom
        rect = QRectF()
        for line in self.preview_lines:
            text = str(line.get("text", ""))
            size = float(line.get("size", 12.0)) * zoom
            x = float(line.get("x", 0)) * zoom
            y = float(line.get("y", 0)) * zoom
            font_family = str(line.get("font_family", "Caveat"))
            bold = bool(line.get("bold", False))
            italic = bool(line.get("italic", False))
            width = fonts_ui.text_width(font_family, text, size, bold=bold, italic=italic) + size * 1.2
            box = QRectF(x - size * 0.4 - 4, y - size * 1.4 - 2, width + size * 0.6 + 8, size * 2.1 + 4)
            rect = box if rect.isNull() else rect.united(box)
        for shape in self.preview_shapes:
            raw = shape.get("rect")
            if raw is None:
                continue
            x0, y0, x1, y1 = [float(v) * zoom for v in raw]
            box = QRectF(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
            box = box.adjusted(-6, -6, 6, 6)
            rect = box if rect.isNull() else rect.united(box)
        for stroke in self.preview_strokes:
            points = stroke.get("points") or []
            if not points:
                continue
            xs = [float(p[0]) * zoom for p in points]
            ys = [float(p[1]) * zoom for p in points]
            width = float(stroke.get("width", 2.0)) * zoom + 6
            box = QRectF(min(xs) - width, min(ys) - width,
                         max(xs) - min(xs) + width * 2, max(ys) - min(ys) + width * 2)
            rect = box if rect.isNull() else rect.united(box)
        if self.caret is not None:
            x, top, bottom = self.caret
            box = QRectF(x * zoom - 5, top * zoom - 3, 11, (bottom - top) * zoom + 6)
            rect = box if rect.isNull() else rect.united(box)
        # Selections are stored as (x, y, w, h) in PDF points.
        for sx, sy, sw, sh in self.preview_selections:
            box = QRectF(sx * zoom - 2, sy * zoom - 2, sw * zoom + 4, sh * zoom + 4)
            rect = box if rect.isNull() else rect.united(box)
        if self.selected_write_rect is not None:
            wx0, wy0, wx1, wy1 = self.selected_write_rect
            box = QRectF(wx0 * zoom - 8, wy0 * zoom - 8, (wx1 - wx0) * zoom + 16, (wy1 - wy0) * zoom + 16)
            rect = box if rect.isNull() else rect.united(box)
        return rect

    def set_selected_write_rect(self, rect: tuple[float, float, float, float] | None) -> None:
        if self.selected_write_rect == rect:
            return
        old = self.selected_write_rect
        self.selected_write_rect = rect
        dirty = QRectF()
        for value in (old, rect):
            if value is None:
                continue
            wx0, wy0, wx1, wy1 = value
            box = QRectF(wx0 * self.zoom - 8, wy0 * self.zoom - 8,
                         (wx1 - wx0) * self.zoom + 16, (wy1 - wy0) * self.zoom + 16)
            dirty = box if dirty.isNull() else dirty.united(box)
        if dirty.isNull():
            return
        self.update(dirty.adjusted(-2, -2, 2, 2))

    def set_preview(self, lines: list[dict[str, Any]] | None = None,
                    caret: tuple[float, float, float] | None = ...,  # type: ignore[assignment]
                    strokes: list[dict[str, Any]] | None = None,
                    shapes: list[dict[str, Any]] | None = None,
                    selections: list[tuple[float, float, float, float]] | None = None) -> None:
        old_rect = self._preview_dirty
        if lines is not None:
            self.preview_lines = lines
        if caret is not ...:
            self.caret = caret
        if strokes is not None:
            self.preview_strokes = strokes
        if shapes is not None:
            self.preview_shapes = shapes
        if selections is not None:
            self.preview_selections = selections
        elif lines is not None and not lines:
            self.preview_selections = []
        new_rect = self._preview_rect()
        self._preview_dirty = new_rect
        if old_rect.isNull() and new_rect.isNull():
            return
        dirty = old_rect if new_rect.isNull() else (
            new_rect if old_rect.isNull() else old_rect.united(new_rect)
        )
        self.update(dirty.adjusted(-6, -6, 6, 6))

    # -- painting --------------------------------------------------------
    @_safe_paint
    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        page_rect = self.boundingRect()
        if option is not None and hasattr(option, "exposedRect"):
            try:
                exposed = QRectF(option.exposedRect)
            except Exception:
                exposed = QRectF(page_rect)
        elif option is not None and hasattr(option, "rect"):
            try:
                r = option.rect
                exposed = QRectF(float(r.x()), float(r.y()),
                                 float(r.width()), float(r.height()))
            except Exception:
                exposed = QRectF(page_rect)
        else:
            exposed = QRectF(page_rect)
        if exposed.isNull():
            exposed = QRectF(page_rect)
        # Draw the opaque page surface with Antialiasing OFF and padded source/target
        # bounds so partial repaints (caret blink, keystrokes) never leave a 1px
        # sub-pixel seam against the view's background brush at fractional DPR.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        image = self.image if self.image is not None else self._last_image
        if image is None:
            # Never rendered yet: paper-coloured placeholder.
            target = exposed.adjusted(-6.0, -6.0, 6.0, 6.0).intersected(QRectF(page_rect))
            if not target.isNull():
                painter.fillRect(target, QColor(active_theme().page_placeholder))
        else:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            img_w, img_h = image.width(), image.height()
            if img_w > 0 and img_h > 0 and page_rect.width() > 0 and page_rect.height() > 0:
                sx = img_w / page_rect.width()
                sy = img_h / page_rect.height()
                pad_x = max(4.0, 6.0 * sx)
                pad_y = max(4.0, 6.0 * sy)
                sx0 = max(0, int(math.floor(exposed.left() * sx - pad_x)))
                sy0 = max(0, int(math.floor(exposed.top() * sy - pad_y)))
                sx1 = min(img_w, int(math.ceil(exposed.right() * sx + pad_x)))
                sy1 = min(img_h, int(math.ceil(exposed.bottom() * sy + pad_y)))
                if sx1 > sx0 and sy1 > sy0:
                    source = QRectF(sx0, sy0, sx1 - sx0, sy1 - sy0)
                    target = QRectF(sx0 / sx, sy0 / sy, (sx1 - sx0) / sx, (sy1 - sy0) / sy)
                    painter.drawImage(target, image, source)
            else:
                painter.drawImage(page_rect, image)
            # Composite deep-zoom razor-sharp viewport tile on top when present.
            if (
                self.tile_image is not None
                and self.tile_rect is not None
                and not self.tile_image.isNull()
            ):
                tx0, ty0, tx1, ty1 = self.tile_rect
                tile_target = QRectF(
                    tx0 * self.zoom,
                    ty0 * self.zoom,
                    (tx1 - tx0) * self.zoom,
                    (ty1 - ty0) * self.zoom,
                )
                if tile_target.intersects(exposed):
                    painter.drawImage(tile_target, self.tile_image)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        zoom = self.zoom

        for box in self.selection_rects:
            painter.fillRect(
                QRectF(box.x() * zoom, box.y() * zoom, box.width() * zoom, box.height() * zoom),
                QColor(64, 132, 255, 92),
            )
        for box in self.search_rects:
            target = QRectF(box.x() * zoom, box.y() * zoom, box.width() * zoom, box.height() * zoom)
            is_active = self.active_search_rect is not None and box == self.active_search_rect
            if is_active:
                painter.fillRect(target, QColor(255, 140, 0, 145))
                painter.setPen(QPen(QColor(215, 85, 0, 240), 2.0))
            else:
                painter.fillRect(target, QColor(255, 214, 10, 88))
                painter.setPen(QPen(QColor(235, 150, 0, 190), 1.0))
            painter.drawRect(target)

        if self.show_debug:
            painter.setPen(QPen(QColor(255, 0, 220, 230), 1))
            for x0, x1, y in self.debug_lines:
                painter.drawLine(QPointF(x0 * zoom, y * zoom), QPointF(x1 * zoom, y * zoom))
            painter.setPen(QPen(QColor(0, 200, 255, 180), 0.8))
            for box in self.debug_words:
                painter.drawRect(QRectF(box.x() * zoom, box.y() * zoom,
                                        box.width() * zoom, box.height() * zoom))

        for shape in self.preview_shapes:
            self._paint_shape(painter, shape)
        for sx, sy, sw, sh in self.preview_selections:
            painter.fillRect(
                QRectF(sx * zoom, sy * zoom, sw * zoom, sh * zoom),
                QColor(59, 130, 246, 88),
            )
        if self.selected_write_rect is not None:
            wx0, wy0, wx1, wy1 = self.selected_write_rect
            sel_box = QRectF(wx0 * zoom - 4, wy0 * zoom - 3, (wx1 - wx0) * zoom + 8, (wy1 - wy0) * zoom + 6)
            painter.fillRect(sel_box, QColor(59, 130, 246, 32))
            pen = QPen(QColor(59, 130, 246, 220), 1.5, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(sel_box, 4.0, 4.0)
            # Draw small corner handles
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(59, 130, 246, 240))
            for hx, hy in (
                (sel_box.left(), sel_box.top()),
                (sel_box.right(), sel_box.top()),
                (sel_box.left(), sel_box.bottom()),
                (sel_box.right(), sel_box.bottom()),
            ):
                painter.drawEllipse(QPointF(hx, hy), 3.5, 3.5)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        for stroke in self.preview_strokes:
            self._paint_stroke(painter, stroke)
        if self.commit_lines:
            self._paint_line_list(painter, self.commit_lines)
        if self.preview_lines:
            self._paint_line_list(painter, self.preview_lines)
        if self.caret is not None:
            x, top, bottom = self.caret
            painter.setPen(QPen(QColor(37, 99, 235, 235), 1.8))
            painter.drawLine(QPointF(x * zoom, top * zoom), QPointF(x * zoom, bottom * zoom))

    def _paint_lines(self, painter: QPainter) -> None:
        self._paint_line_list(painter, self.preview_lines)

    def _paint_line_list(self, painter: QPainter, line_list: list[dict[str, Any]]) -> None:
        zoom = self.zoom
        for line in line_list:
            text = str(line.get("text", ""))
            if not text:
                continue
            size = float(line.get("size", 12.0))
            bold = bool(line.get("bold", False))
            italic = bool(line.get("italic", False))
            underline = bool(line.get("underline", False))
            strikeout = bool(line.get("strikeout", False))
            highlight = str(line.get("highlight") or "")
            family = str(line.get("font_family", "Caveat"))
            x = float(line["x"]) * zoom
            y = float(line["y"]) * zoom
            scaled_size = size * zoom
            text_w = fonts_ui.text_width(family, text, scaled_size, bold=bold, italic=italic)
            if highlight:
                hc = QColor(highlight)
                if hc.isValid():
                    if highlight.lower() != "#ffffff":
                        hc.setAlpha(140)
                    painter.fillRect(
                        QRectF(x - 2.0 * zoom, y - scaled_size * 0.88,
                               text_w + 4.0 * zoom, scaled_size * 1.15),
                        hc,
                    )
            color = QColor(*[int(c) for c in line.get("color", (0, 0, 0))[:3]])
            alpha = int(255 * float(line.get("opacity", 1.0)))
            color.setAlpha(max(0, min(255, alpha)))
            # Paint with the exact 100px metrics font scaled smoothly so there is
            # zero integer pixel-size rounding drift vs the caret at any zoom.
            font100 = fonts_ui.scaled_font_100(family, bold=bold, italic=italic)
            factor = max(0.01, scaled_size / 100.0)
            painter.save()
            painter.translate(x, y)
            painter.scale(factor, factor)
            painter.setFont(font100)
            painter.setPen(color)
            painter.drawText(QPointF(0.0, 0.0), text)
            painter.restore()
            if underline or strikeout:
                painter.setPen(QPen(color, max(0.8, scaled_size * 0.065),
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                if underline:
                    uy = y + scaled_size * 0.14
                    painter.drawLine(QPointF(x, uy), QPointF(x + text_w, uy))
                if strikeout:
                    sy = y - scaled_size * 0.30
                    painter.drawLine(QPointF(x, sy), QPointF(x + text_w, sy))

    def _paint_stroke(self, painter: QPainter, stroke: dict[str, Any]) -> None:
        points = stroke.get("points", [])
        if len(points) < 2:
            return
        color = QColor(*[int(c) for c in stroke.get("color", (0, 0, 0))[:3]])
        width = float(stroke.get("width", 1.5))
        painter.setPen(QPen(color, max(0.7, width * self.zoom), Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        path = QPainterPath(QPointF(float(points[0][0]) * self.zoom,
                                    float(points[0][1]) * self.zoom))
        for x, y in points[1:]:
            path.lineTo(float(x) * self.zoom, float(y) * self.zoom)
        painter.drawPath(path)

    def _paint_shape(self, painter: QPainter, shape: dict[str, Any]) -> None:
        color = QColor(*[int(c) for c in shape.get("color", (255, 220, 0))[:3]])
        fill = QColor(color)
        fill.setAlpha(int(255 * float(shape.get("opacity", 0.35))))
        stroke_w = max(1.2, float(shape.get("width", 1.5)) * self.zoom)
        painter.setBrush(fill)
        painter.setPen(QPen(color, stroke_w, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        rect = shape.get("rect")
        if rect is None:
            return
        x0, y0, x1, y1 = [float(v) for v in rect]
        p1 = QPointF(x0 * self.zoom, y0 * self.zoom)
        p2 = QPointF(x1 * self.zoom, y1 * self.zoom)
        target = QRectF(p1, p2).normalized()
        kind = shape.get("kind", "rect")
        if kind == "mask":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(target)
        elif kind == "ellipse":
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(target)
        elif kind == "line":
            painter.drawLine(p1, p2)
        elif kind == "arrow":
            painter.drawLine(p1, p2)
            dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
            length = math.hypot(dx, dy)
            if length > 4.0:
                ux, uy = dx / length, dy / length
                head = min(14.0 * self.zoom, length * 0.35)
                wing = head * 0.48
                left_pt = QPointF(p2.x() - ux * head + uy * wing, p2.y() - uy * head - ux * wing)
                right_pt = QPointF(p2.x() - ux * head - uy * wing, p2.y() - uy * head + ux * wing)
                painter.drawLine(p2, left_pt)
                painter.drawLine(p2, right_pt)
        elif kind == "snapshot":
            painter.setPen(QPen(color, 1.5, Qt.PenStyle.DashLine))
            painter.drawRect(target)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(target)
