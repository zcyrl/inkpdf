"""One page rendered as a QGraphicsObject."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import QGraphicsObject

from .. import fonts_ui


class PageItem(QGraphicsObject):
    def __init__(self, index: int, width: float, height: float, rotation: int = 0) -> None:
        super().__init__()
        self.index = index
        self.page_width = width
        self.page_height = height
        self.rotation = rotation
        self.zoom = 1.0
        self.image: QImage | None = None
        self.image_scale = 0.0
        self.quality = ""
        self.words: list[dict[str, Any]] = []
        self.selection_rects: list[QRectF] = []
        self.search_rects: list[QRectF] = []
        self.debug_words: list[QRectF] = []
        self.debug_lines: list[tuple[float, float, float]] = []
        self.show_debug = False
        self.preview_lines: list[dict[str, Any]] = []
        self.preview_strokes: list[dict[str, Any]] = []
        self.preview_shapes: list[dict[str, Any]] = []
        self.caret: tuple[float, float, float] | None = None
        self.setFlag(QGraphicsObject.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)

    # -- geometry --------------------------------------------------------
    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.page_width * self.zoom, self.page_height * self.zoom)

    def page_rect(self) -> QRectF:
        return QRectF(0, 0, self.page_width, self.page_height)

    def set_zoom(self, zoom: float) -> None:
        if abs(self.zoom - zoom) < 1e-6:
            return
        self.prepareGeometryChange()
        self.zoom = zoom
        self.update()

    def to_page(self, point: QPointF) -> QPointF:
        return QPointF(point.x() / self.zoom, point.y() / self.zoom)

    def to_item(self, point: QPointF) -> QPointF:
        return QPointF(point.x() * self.zoom, point.y() * self.zoom)

    # -- content ---------------------------------------------------------
    def set_image(self, image: QImage, image_scale: float, quality: str = "sharp") -> None:
        if self.image is not None and self.quality == "sharp" and quality == "low":
            return
        self.image = image
        self.image_scale = image_scale
        self.quality = quality
        self.update()

    def clear_image(self) -> None:
        self.image = None
        self.quality = ""
        self.update()

    def set_selection(self, rects: list[QRectF]) -> None:
        self.selection_rects = rects
        self.update()

    def set_search(self, rects: list[QRectF]) -> None:
        self.search_rects = rects
        self.update()

    def set_debug(self, words: list[QRectF], lines: list[tuple[float, float, float]],
                  enabled: bool) -> None:
        self.debug_words = words
        self.debug_lines = lines
        self.show_debug = enabled
        self.update()

    def set_preview(self, lines: list[dict[str, Any]] | None = None,
                    caret: tuple[float, float, float] | None = ...,  # type: ignore[assignment]
                    strokes: list[dict[str, Any]] | None = None,
                    shapes: list[dict[str, Any]] | None = None) -> None:
        if lines is not None:
            self.preview_lines = lines
        if caret is not ...:
            self.caret = caret
        if strokes is not None:
            self.preview_strokes = strokes
        if shapes is not None:
            self.preview_shapes = shapes
        self.update()

    # -- painting --------------------------------------------------------
    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.boundingRect()
        if self.image is None:
            painter.fillRect(rect, QColor(250, 249, 246))
        else:
            painter.drawImage(rect, self.image)
        zoom = self.zoom

        for box in self.selection_rects:
            painter.fillRect(
                QRectF(box.x() * zoom, box.y() * zoom, box.width() * zoom, box.height() * zoom),
                QColor(64, 132, 255, 92),
            )
        for box in self.search_rects:
            target = QRectF(box.x() * zoom, box.y() * zoom, box.width() * zoom, box.height() * zoom)
            painter.fillRect(target, QColor(255, 214, 10, 80))
            painter.setPen(QPen(QColor(235, 150, 0, 200), 1))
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
        for stroke in self.preview_strokes:
            self._paint_stroke(painter, stroke)
        self._paint_lines(painter)
        if self.caret is not None:
            x, top, bottom = self.caret
            painter.setPen(QPen(QColor(20, 20, 20, 220), 1.2))
            painter.drawLine(QPointF(x * zoom, top * zoom), QPointF(x * zoom, bottom * zoom))

    def _paint_lines(self, painter: QPainter) -> None:
        zoom = self.zoom
        for line in self.preview_lines:
            text = str(line.get("text", ""))
            if not text:
                continue
            size = float(line.get("size", 12.0))
            font = fonts_ui.make_font(str(line.get("font_family", "Caveat")), size * zoom)
            painter.setFont(font)
            color = QColor(*[int(c) for c in line.get("color", (0, 0, 0))[:3]])
            alpha = int(255 * float(line.get("opacity", 1.0)))
            color.setAlpha(max(0, min(255, alpha)))
            painter.setPen(color)
            painter.drawText(QPointF(float(line["x"]) * zoom, float(line["y"]) * zoom), text)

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
        painter.setBrush(fill)
        painter.setPen(QPen(color, 1))
        rect = shape.get("rect")
        if rect is None:
            return
        x0, y0, x1, y1 = rect
        target = QRectF(x0 * self.zoom, y0 * self.zoom,
                        (x1 - x0) * self.zoom, (y1 - y0) * self.zoom)
        kind = shape.get("kind", "rect")
        if kind == "mask":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(target)
        elif kind == "ellipse":
            painter.drawEllipse(target)
        elif kind == "arrow":
            painter.drawLine(target.topLeft(), target.bottomRight())
        else:
            painter.drawRect(target)
