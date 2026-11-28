"""Theme-aware vector icons drawn with QPainter (no icon font needed).

Glyphs are painted on a 4x canvas and downsampled into @1x..@4x pixmaps so
18px toolbar icons stay crisp instead of muddy.

``icon(name)`` renders a glyph in the active theme's text colour;
``set_icon(target, name)`` remembers the pair so ``refresh()`` can re-render
everything when the user switches themes.
"""

from __future__ import annotations

import math
import weakref

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QApplication, QWidget

from .ui_theme import active_theme

_SIZE = 18
_SUPERSAMPLE = 4

_cache: dict[tuple[str, str, int], QIcon] = {}
_registry: list[tuple[weakref.ref[object], str]] = []


def _pen(painter: QPainter, color: str, width: float = 1.6) -> None:
    pen = QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
               Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _poly(points: list[tuple[float, float]]) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in points])


def _path(points: list[tuple[float, float]]) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(points[0][0], points[0][1])
    for x, y in points[1:]:
        path.lineTo(x, y)
    return path


def _draw(painter: QPainter, name: str, color: str) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    w, half = 1.6, 9.0
    _pen(painter, color, w)
    c = color

    if name == "menu":
        for y in (4.5, 9.0, 13.5):
            painter.drawLine(QPointF(2.5, y), QPointF(15.5, y))

    elif name == "sidebar":
        painter.drawRoundedRect(QRectF(2.0, 3.0, 14.0, 12.0), 2.0, 2.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawRoundedRect(QRectF(2.0, 3.0, 5.4, 12.0), 2.0, 2.0)

    elif name == "undo":
        path = QPainterPath()
        path.moveTo(14.4, 13.4)
        path.cubicTo(14.4, 6.6, 9.4, 4.4, 5.4, 6.4)
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawPolygon(_poly([(2.2, 5.4), (7.0, 4.0), (6.2, 8.8)]))

    elif name == "redo":
        painter.translate(float(_SIZE), 0.0)
        painter.scale(-1.0, 1.0)
        _draw(painter, "undo", color)
        return

    elif name == "open":
        path = QPainterPath()
        path.moveTo(2.0, 14.6)
        path.lineTo(2.0, 4.6)
        path.lineTo(7.2, 4.6)
        path.lineTo(9.2, 6.8)
        path.lineTo(16.0, 6.8)
        path.lineTo(16.0, 14.6)
        path.closeSubpath()
        painter.drawPath(path)

    elif name == "save":
        painter.drawRoundedRect(QRectF(2.6, 2.6, 12.8, 12.8), 1.6, 1.6)
        painter.drawRect(QRectF(6.2, 2.6, 5.6, 4.6))
        painter.drawRect(QRectF(5.2, 9.6, 7.6, 5.8))

    elif name == "find":
        painter.drawEllipse(QRectF(3.4, 3.4, 8.6, 8.6))
        painter.drawLine(QPointF(11.6, 11.6), QPointF(15.4, 15.4))

    elif name == "theme":
        painter.drawEllipse(QRectF(2.6, 2.6, 12.8, 12.8))
        path = QPainterPath()
        path.moveTo(9.0, 2.6)
        path.arcTo(QRectF(2.6, 2.6, 12.8, 12.8), 90, 180)
        path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawPath(path)

    elif name == "fullscreen":
        for cx, cy, dx, dy in ((2.2, 6.2, 1, 1), (2.2, 11.8, 1, -1),
                               (15.8, 6.2, -1, 1), (15.8, 11.8, -1, -1)):
            painter.drawLine(QPointF(cx, cy), QPointF(cx, cy - 3.6 * dy))
            painter.drawLine(QPointF(cx, cy), QPointF(cx + 3.6 * dx, cy))

    elif name == "settings":
        painter.drawEllipse(QRectF(6.4, 6.4, 5.2, 5.2))
        painter.setPen(QPen(QColor(c), 2.2))
        for k in range(8):
            angle = math.pi / 4 * k + math.pi / 8
            x1 = 9.0 + 4.9 * math.cos(angle)
            y1 = 9.0 + 4.9 * math.sin(angle)
            x2 = 9.0 + 7.2 * math.cos(angle)
            y2 = 9.0 + 7.2 * math.sin(angle)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    elif name == "scroll":
        path = QPainterPath()
        path.moveTo(9.0, 4.4)
        path.cubicTo(7.0, 3.0, 3.6, 3.2, 2.6, 4.4)
        path.lineTo(2.6, 13.4)
        path.cubicTo(3.8, 12.4, 7.2, 12.4, 9.0, 13.8)
        path.cubicTo(10.8, 12.4, 14.2, 12.4, 15.4, 13.4)
        path.lineTo(15.4, 4.4)
        path.cubicTo(14.4, 3.2, 11.0, 3.0, 9.0, 4.4)
        painter.drawPath(path)
        painter.drawLine(QPointF(9.0, 4.6), QPointF(9.0, 13.6))

    elif name == "select":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawPolygon(_poly([(4.6, 2.4), (4.6, 13.4), (7.6, 10.6), (9.6, 15.2),
                                   (11.8, 14.2), (9.9, 9.8), (13.6, 9.8)]))

    elif name == "highlight":
        painter.setPen(QPen(QColor(c), 3.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(7.2, 10.8), QPointF(12.6, 5.4))
        painter.setPen(QPen(QColor(c), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(5.8, 12.2), QPointF(3.6, 14.4))
        painter.drawLine(QPointF(2.8, 15.4), QPointF(8.2, 15.4))

    elif name == "draw":
        painter.setPen(QPen(QColor(c), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(12.6, 4.0), QPointF(7.0, 9.6))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawPolygon(_poly([(6.6, 10.0), (8.0, 11.4), (4.2, 14.2)]))

    elif name == "note":
        path = QPainterPath()
        path.moveTo(3.4, 3.4)
        path.lineTo(14.6, 3.4)
        path.lineTo(14.6, 10.6)
        path.lineTo(10.6, 14.6)
        path.lineTo(3.4, 14.6)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(10.6, 14.6), QPointF(10.6, 10.6))
        painter.drawLine(QPointF(10.6, 10.6), QPointF(14.6, 10.6))

    elif name == "write":
        painter.drawLine(QPointF(3.4, 5.8), QPointF(14.6, 5.8))
        painter.drawLine(QPointF(3.4, 10.2), QPointF(11.4, 10.2))
        painter.drawLine(QPointF(3.4, 14.6), QPointF(14.6, 14.6))
        painter.setPen(QPen(QColor(c), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(13.4, 8.2), QPointF(13.4, 12.6))

    elif name == "edit":
        painter.drawLine(QPointF(9.0, 3.2), QPointF(9.0, 14.8))
        painter.drawLine(QPointF(5.8, 3.2), QPointF(12.2, 3.2))
        painter.drawLine(QPointF(5.8, 14.8), QPointF(12.2, 14.8))

    elif name == "eyedropper":
        painter.save()
        painter.translate(9.0, 9.0)
        painter.rotate(-45.0)
        painter.drawRoundedRect(QRectF(-2.4, -7.2, 4.8, 5.2), 1.4, 1.4)
        painter.drawLine(QPointF(-2.4, -4.6), QPointF(2.4, -4.6))
        painter.drawLine(QPointF(0.0, -2.0), QPointF(0.0, 4.8))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawPolygon(_poly([(-1.8, 4.6), (1.8, 4.6), (0.0, 7.4)]))
        painter.restore()

    elif name == "shapes":
        painter.drawRoundedRect(QRectF(2.4, 8.4, 6.4, 6.4), 0.8, 0.8)
        painter.drawEllipse(QRectF(10.0, 3.0, 5.6, 5.6))

    elif name == "ink":
        path = QPainterPath()
        path.moveTo(9.0, 2.4)
        path.lineTo(13.2, 10.2)
        path.lineTo(9.0, 15.4)
        path.lineTo(4.8, 10.2)
        path.closeSubpath()
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawEllipse(QRectF(7.9, 9.0, 2.2, 2.2))
        painter.setPen(QPen(QColor(c), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(9.0, 11.4), QPointF(9.0, 15.0))

    elif name == "eraser":
        painter.save()
        painter.translate(9.0, 9.0)
        painter.rotate(-45)
        painter.drawRoundedRect(QRectF(-5.6, -3.4, 11.2, 6.8), 1.4, 1.4)
        painter.drawLine(QPointF(0.8, -3.4), QPointF(0.8, 3.4))
        painter.restore()

    elif name == "pages":
        painter.drawRoundedRect(QRectF(5.6, 2.4, 9.4, 11.2), 1.4, 1.4)
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        painter.fillRect(QRectF(3.0, 4.4, 9.4, 11.2), Qt.GlobalColor.transparent)
        painter.restore()
        painter.drawRoundedRect(QRectF(3.0, 4.4, 9.4, 11.2), 1.4, 1.4)
        painter.drawLine(QPointF(5.0, 7.6), QPointF(10.4, 7.6))
        painter.drawLine(QPointF(5.0, 10.4), QPointF(10.4, 10.4))

    elif name == "outline":
        for y, x2 in ((4.6, 15.0), (9.0, 11.6), (13.4, 8.2)):
            painter.drawLine(QPointF(3.2, y), QPointF(x2, y))

    elif name == "marks":
        path = QPainterPath()
        path.moveTo(4.6, 2.6)
        path.lineTo(13.4, 2.6)
        path.lineTo(13.4, 15.4)
        path.lineTo(9.0, 11.4)
        path.lineTo(4.6, 15.4)
        path.closeSubpath()
        painter.drawPath(path)

    elif name == "notes":
        path = QPainterPath()
        path.moveTo(3.2, 5.6)
        path.arcTo(QRectF(3.2, 3.4, 11.6, 8.4), 90, 180)
        path.lineTo(14.8, 12.0)
        path.lineTo(15.0, 12.0)
        path.arcTo(QRectF(3.2, 3.4, 11.6, 8.4), 0, 90)
        path.closeSubpath()
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c))
        painter.drawPolygon(_poly([(4.6, 11.8), (8.2, 11.8), (4.8, 15.6)]))

    elif name == "blocks":
        painter.setPen(QPen(QColor(c), 1.6))
        painter.drawLine(QPointF(2.6, 3.4), QPointF(2.6, 14.6))
        for y, x2 in ((5.0, 15.2), (9.0, 12.6), (13.0, 10.0)):
            painter.drawLine(QPointF(5.0, y), QPointF(x2, y))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c))
            painter.drawEllipse(QRectF(2.0, y - 1.0, 2.0, 2.0))
            painter.setPen(QPen(QColor(c), 1.6))

    elif name == "bold":
        painter.setPen(QPen(QColor(c), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawLine(QPointF(5.2, 3.4), QPointF(5.2, 14.6))
        path = QPainterPath()
        path.moveTo(5.2, 3.4)
        path.lineTo(10.0, 3.4)
        path.cubicTo(13.2, 3.4, 13.2, 8.6, 10.0, 8.6)
        path.lineTo(5.2, 8.6)
        path.moveTo(5.2, 8.6)
        path.lineTo(10.6, 8.6)
        path.cubicTo(14.0, 8.6, 14.0, 14.6, 10.6, 14.6)
        path.lineTo(5.2, 14.6)
        painter.drawPath(path)

    elif name == "italic":
        painter.drawLine(QPointF(7.6, 3.4), QPointF(13.2, 3.4))
        painter.drawLine(QPointF(4.8, 14.6), QPointF(10.4, 14.6))
        painter.drawLine(QPointF(10.4, 3.4), QPointF(7.6, 14.6))

    elif name == "underline":
        path = QPainterPath()
        path.moveTo(5.2, 3.0)
        path.lineTo(5.2, 8.6)
        path.cubicTo(5.2, 12.2, 12.8, 12.2, 12.8, 8.6)
        path.lineTo(12.8, 3.0)
        painter.drawPath(path)
        painter.drawLine(QPointF(4.0, 14.8), QPointF(14.0, 14.8))

    elif name == "strikeout":
        path = QPainterPath()
        path.moveTo(12.6, 4.6)
        path.cubicTo(11.6, 2.8, 5.8, 2.8, 5.8, 6.0)
        path.cubicTo(5.8, 8.8, 12.6, 8.8, 12.6, 12.0)
        path.cubicTo(12.6, 15.0, 6.2, 15.0, 5.2, 13.0)
        painter.drawPath(path)
        painter.drawLine(QPointF(2.8, 9.0), QPointF(15.2, 9.0))

    elif name == "highlight_fill":
        painter.drawPolygon(_poly([(6.4, 11.4), (11.6, 3.4), (14.2, 5.0), (9.0, 13.0)]))
        painter.drawLine(QPointF(6.4, 11.4), QPointF(5.0, 13.8))
        painter.setPen(QPen(QColor(c), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(3.0, 15.2), QPointF(15.0, 15.2))

    elif name == "align_left":
        for y, x2 in ((4.2, 15.0), (7.4, 10.6), (10.6, 15.0), (13.8, 11.4)):
            painter.drawLine(QPointF(3.0, y), QPointF(x2, y))

    elif name == "align_center":
        for y, x1, x2 in ((4.2, 3.0, 15.0), (7.4, 5.2, 12.8), (10.6, 3.0, 15.0), (13.8, 4.8, 13.2)):
            painter.drawLine(QPointF(x1, y), QPointF(x2, y))

    elif name == "align_right":
        for y, x1 in ((4.2, 3.0), (7.4, 7.4), (10.6, 3.0), (13.8, 6.6)):
            painter.drawLine(QPointF(x1, y), QPointF(15.0, y))

    elif name == "bullet_list":
        for y in (4.6, 9.0, 13.4):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c))
            painter.drawEllipse(QRectF(2.6, y - 1.1, 2.2, 2.2))
            _pen(painter, c, w)
            painter.drawLine(QPointF(6.8, y), QPointF(15.2, y))

    elif name == "number_list":
        painter.drawLine(QPointF(3.6, 3.4), QPointF(3.6, 6.0))
        painter.drawLine(QPointF(2.8, 8.2), QPointF(4.4, 8.2))
        painter.drawLine(QPointF(4.4, 8.2), QPointF(2.8, 10.2))
        painter.drawLine(QPointF(2.8, 10.2), QPointF(4.6, 10.2))
        painter.drawLine(QPointF(2.8, 13.4), QPointF(4.4, 13.4))
        for y in (4.6, 9.2, 13.6):
            painter.drawLine(QPointF(6.8, y), QPointF(15.2, y))

    elif name == "line_spacing":
        painter.drawLine(QPointF(4.2, 4.0), QPointF(4.2, 14.0))
        painter.drawLine(QPointF(2.6, 5.8), QPointF(4.2, 3.8))
        painter.drawLine(QPointF(5.8, 5.8), QPointF(4.2, 3.8))
        painter.drawLine(QPointF(2.6, 12.2), QPointF(4.2, 14.2))
        painter.drawLine(QPointF(5.8, 12.2), QPointF(4.2, 14.2))
        for y in (4.6, 9.0, 13.4):
            painter.drawLine(QPointF(8.0, y), QPointF(15.2, y))

    elif name == "clear_format":
        painter.drawLine(QPointF(3.4, 3.8), QPointF(11.6, 3.8))
        painter.drawLine(QPointF(7.5, 3.8), QPointF(5.8, 13.8))
        painter.drawLine(QPointF(10.6, 10.6), QPointF(15.0, 15.0))
        painter.drawLine(QPointF(15.0, 10.6), QPointF(10.6, 15.0))

    elif name == "symbol":
        path = QPainterPath()
        path.moveTo(3.2, 14.2)
        path.lineTo(6.6, 14.2)
        path.cubicTo(4.0, 11.4, 4.4, 3.8, 9.0, 3.8)
        path.cubicTo(13.6, 3.8, 14.0, 11.4, 11.4, 14.2)
        path.lineTo(14.8, 14.2)
        painter.drawPath(path)

    elif name == "stamp":
        path = QPainterPath()
        path.moveTo(7.2, 7.6)
        path.cubicTo(6.2, 3.2, 11.8, 3.2, 10.8, 7.6)
        path.lineTo(11.4, 9.6)
        path.lineTo(14.6, 10.6)
        path.lineTo(14.6, 12.8)
        path.lineTo(3.4, 12.8)
        path.lineTo(3.4, 10.6)
        path.lineTo(6.6, 9.6)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(2.8, 15.0), QPointF(15.2, 15.0))

    elif name == "timer":
        painter.drawEllipse(QPointF(9.0, 10.2), 6.0, 6.0)
        painter.drawLine(QPointF(9.0, 10.2), QPointF(9.0, 6.8))
        painter.drawLine(QPointF(9.0, 10.2), QPointF(11.2, 11.8))
        painter.drawLine(QPointF(7.0, 2.2), QPointF(11.0, 2.2))
        painter.drawLine(QPointF(14.2, 4.6), QPointF(15.4, 3.4))

    elif name == "split":
        painter.drawRoundedRect(QRectF(2.0, 3.0, 14.0, 12.0), 2.0, 2.0)
        painter.drawLine(QPointF(9.0, 3.0), QPointF(9.0, 15.0))
        for y in (6.5, 9.0, 11.5):
            painter.drawLine(QPointF(4.2, y), QPointF(7.0, y))
            painter.drawLine(QPointF(11.0, y), QPointF(13.8, y))

    elif name in ("eye", "eye_off"):
        path = QPainterPath()
        path.moveTo(1.8, 9.0)
        path.cubicTo(4.5, 4.2, 13.5, 4.2, 16.2, 9.0)
        path.cubicTo(13.5, 13.8, 4.5, 13.8, 1.8, 9.0)
        painter.drawPath(path)
        painter.drawEllipse(QPointF(9.0, 9.0), 2.2, 2.2)
        if name == "eye_off":
            painter.drawLine(QPointF(3.0, 3.0), QPointF(15.0, 15.0))

    elif name == "command":
        path = QPainterPath()
        path.addEllipse(QPointF(5.5, 5.5), 2.2, 2.2)
        path.addEllipse(QPointF(12.5, 5.5), 2.2, 2.2)
        path.addEllipse(QPointF(5.5, 12.5), 2.2, 2.2)
        path.addEllipse(QPointF(12.5, 12.5), 2.2, 2.2)
        painter.drawPath(path)
        painter.drawRect(QRectF(5.5, 5.5, 7.0, 7.0))


def icon(name: str, color: str | None = None, size: int = _SIZE) -> QIcon:
    theme = active_theme()
    key = (name, color or theme.text, size)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    # Paint once at 4x and downsample into @1x..@4x variants.  Rendering
    # straight into an 18px pixmap gave thin, muddy strokes on most screens.
    big_size = size * _SUPERSAMPLE
    big = QPixmap(big_size, big_size)
    big.fill(Qt.GlobalColor.transparent)
    painter = QPainter(big)
    painter.scale(float(_SUPERSAMPLE), float(_SUPERSAMPLE))
    _draw(painter, name, color or theme.text)
    painter.end()
    result = QIcon()
    for factor in range(1, _SUPERSAMPLE + 1):
        target = big_size if factor == _SUPERSAMPLE else size * factor
        result.addPixmap(
            big.scaled(
                target,
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
    _cache[key] = result
    return result


def set_icon(target: object, name: str) -> None:
    """Attach an icon to an action/button and remember it for theme refreshes."""
    target.setIcon(icon(name))
    for idx, (ref, _old_name) in enumerate(_registry):
        obj = ref()
        if obj is target:
            _registry[idx] = (ref, name)
            return
    try:
        _registry.append((weakref.ref(target), name))
    except TypeError:
        pass


def refresh() -> None:
    """Re-render every registered icon after a theme switch."""
    alive: list[tuple[weakref.ref[object], str]] = []
    for ref, name in _registry:
        target = ref()
        if target is None:
            continue
        try:
            target.setIcon(icon(name))
            alive.append((ref, name))
        except RuntimeError:
            continue  # target deleted (closed tab/window)
    _registry[:] = alive


def dev_sheet(path: str) -> None:
    """Render every icon large with its label — for eyeballing the set."""
    from PyQt6.QtGui import QColor, QFont
    from .ui_theme import parse_color_rgba
    app = QApplication.instance() or QApplication([])
    names = ("menu", "sidebar", "undo", "redo", "open", "save", "find", "theme",
             "fullscreen", "settings", "scroll", "select", "highlight", "draw",
             "note", "write", "edit", "eyedropper", "shapes", "ink", "pages",
             "outline", "marks", "notes", "blocks", "eraser", "bold", "italic",
             "underline", "strikeout", "highlight_fill", "align_left",
             "align_center", "align_right", "bullet_list", "number_list",
             "line_spacing", "clear_format", "symbol", "stamp")
    columns, cell = 7, 92
    rows = (len(names) + columns - 1) // columns
    sheet = QPixmap(columns * cell, rows * cell)
    sheet.fill(parse_color_rgba(active_theme().dialog_bg))
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    font = QFont()
    font.setPixelSize(11)
    painter.setFont(font)
    for index, name in enumerate(names):
        x, y = (index % columns) * cell, (index // columns) * cell
        icon_pixmap = icon(name).pixmap(64, 64)
        painter.drawPixmap(x + (cell - 64) // 2, y + 8, icon_pixmap)
        painter.setPen(QColor(active_theme().text))
        painter.drawText(QRectF(x, y + 60, cell, 24), Qt.AlignmentFlag.AlignCenter, name)
    painter.end()
    sheet.save(path, "PNG")
