package com.inkpdf.android.ui.icons

import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/**
 * Theme-aware vector icons — a 1:1 port of the desktop `icons.py` glyphs
 * (same geometry in an 18-unit box, 1.6-unit round-cap strokes), drawn with
 * Compose Canvas so they tint with the active theme on every screen.
 */
@Composable
fun InkIcon(name: String, color: Color, modifier: Modifier = Modifier) {
    Canvas(modifier) {
        drawInkGlyph(name, color)
    }
}

private fun DrawScope.line(x1: Float, y1: Float, x2: Float, y2: Float, color: Color, width: Float = 1.6f) {
    val s = size.width / 18f
    drawLine(color, Offset(x1 * s, y1 * s), Offset(x2 * s, y2 * s), strokeWidth = width * s, cap = StrokeCap.Round)
}

private fun DrawScope.strokePath(path: Path, color: Color, width: Float = 1.6f) {
    val s = size.width / 18f
    drawPath(path, color, style = Stroke(width = width * s, cap = StrokeCap.Round, join = StrokeJoin.Round))
}

private fun DrawScope.fillPath(path: Path, color: Color) {
    drawPath(path, color)
}

private fun DrawScope.poly(points: List<Pair<Float, Float>>, filled: Boolean, color: Color, width: Float = 1.6f) {
    val s = size.width / 18f
    val p = Path()
    points.forEachIndexed { i, (x, y) ->
        val px = x * s; val py = y * s
        if (i == 0) p.moveTo(px, py) else p.lineTo(px, py)
    }
    p.close()
    if (filled) drawPath(p, color) else drawPath(p, color, style = Stroke(width = width * s, cap = StrokeCap.Round, join = StrokeJoin.Round))
}

private fun DrawScope.roundRect(x: Float, y: Float, w: Float, h: Float, r: Float, color: Color, filled: Boolean = false, width: Float = 1.6f) {
    val s = size.width / 18f
    val topLeft = Offset(x * s, y * s)
    val sz = Size(w * s, h * s)
    if (filled) {
        drawRoundRect(color, topLeft, sz, androidx.compose.ui.geometry.CornerRadius(r * s, r * s))
    } else {
        drawRoundRect(color, topLeft, sz, androidx.compose.ui.geometry.CornerRadius(r * s, r * s),
            style = Stroke(width = width * s, cap = StrokeCap.Round, join = StrokeJoin.Round))
    }
}

private fun DrawScope.ellipse(cx: Float, cy: Float, rx: Float, ry: Float, color: Color, filled: Boolean = false, width: Float = 1.6f) {
    val s = size.width / 18f
    val topLeft = Offset((cx - rx) * s, (cy - ry) * s)
    val sz = Size(rx * 2 * s, ry * 2 * s)
    if (filled) drawOval(color, topLeft, sz)
    else drawOval(color, topLeft, sz, style = Stroke(width = width * s, cap = StrokeCap.Round, join = StrokeJoin.Round))
}

fun DrawScope.drawInkGlyph(name: String, color: Color) {
    val s = size.width / 18f
    fun pt(x: Float, y: Float) = Offset(x * s, y * s)
    when (name) {
        "menu" -> for (y in listOf(4.5f, 9f, 13.5f)) line(2.5f, y, 15.5f, y, color)
        "sidebar" -> {
            roundRect(2f, 3f, 14f, 12f, 2f, color)
            roundRect(2f, 3f, 5.4f, 12f, 2f, color, filled = true)
        }
        "undo" -> {
            val p = Path()
            p.moveTo(14.4f, 13.4f)
            p.cubicTo(14.4f, 6.6f, 9.4f, 4.4f, 5.4f, 6.4f)
            strokePath(p, color)
            poly(listOf(2.2f to 5.4f, 7f to 4f, 6.2f to 8.8f), true, color)
        }
        "redo" -> {
            withTransform({
                translate(size.width, 0f)
                scale(-1f, 1f, pivot = Offset.Zero)
            }) {
                drawInkGlyph("undo", color)
            }
        }
        "open" -> {
            val p = Path()
            p.moveTo(2f, 14.6f); p.lineTo(2f, 4.6f); p.lineTo(7.2f, 4.6f); p.lineTo(9.2f, 6.8f); p.lineTo(16f, 6.8f); p.lineTo(16f, 14.6f); p.close()
            strokePath(p, color)
        }
        "save" -> {
            roundRect(2.6f, 2.6f, 12.8f, 12.8f, 1.6f, color)
            // top/bottom inner rects (stroked)
            drawRect(color, pt(6.2f, 2.6f), Size(5.6f * s, 4.6f * s), style = Stroke(width = 1.6f * s))
            drawRect(color, pt(5.2f, 9.6f), Size(7.6f * s, 5.8f * s), style = Stroke(width = 1.6f * s))
        }
        "find" -> {
            ellipse(7.7f, 7.7f, 4.3f, 4.3f, color)
            line(11.6f, 11.6f, 15.4f, 15.4f, color)
        }
        "theme" -> {
            ellipse(9f, 9f, 6.4f, 6.4f, color)
            val p = Path()
            p.moveTo(9f, 2.6f)
            // left half-disc
            p.arcTo(androidx.compose.ui.geometry.Rect(pt(2.6f, 2.6f), Size(12.8f * s, 12.8f * s)), 90f, 180f, false)
            p.close()
            fillPath(p, color)
        }
        "fullscreen" -> {
            for ((cx, cy, dx, dy) in listOf(floatArrayOf(2.2f, 6.2f, 1f, 1f), floatArrayOf(2.2f, 11.8f, 1f, -1f),
                floatArrayOf(15.8f, 6.2f, -1f, 1f), floatArrayOf(15.8f, 11.8f, -1f, -1f))) {
                line(cx, cy, cx, cy - 3.6f * dy, color)
                line(cx, cy, cx + 3.6f * dx, cy, color)
            }
        }
        "settings" -> {
            ellipse(9f, 9f, 2.6f, 2.6f, color, width = 2.2f)
            for (k in 0 until 8) {
                val angle = PI / 4 * k + PI / 8
                line(
                    9f + 4.9f * cos(angle).toFloat(), 9f + 4.9f * sin(angle).toFloat(),
                    9f + 7.2f * cos(angle).toFloat(), 9f + 7.2f * sin(angle).toFloat(), color, width = 2.2f,
                )
            }
        }
        "scroll" -> {
            val p = Path()
            p.moveTo(9f, 4.4f)
            p.cubicTo(7f, 3f, 3.6f, 3.2f, 2.6f, 4.4f)
            p.lineTo(2.6f, 13.4f)
            p.cubicTo(3.8f, 12.4f, 7.2f, 12.4f, 9f, 13.8f)
            p.cubicTo(10.8f, 12.4f, 14.2f, 12.4f, 15.4f, 13.4f)
            p.lineTo(15.4f, 4.4f)
            p.cubicTo(14.4f, 3.2f, 11f, 3f, 9f, 4.4f)
            strokePath(p, color)
            line(9f, 4.6f, 9f, 13.6f, color)
        }
        "select" -> poly(
            listOf(4.6f to 2.4f, 4.6f to 13.4f, 7.6f to 10.6f, 9.6f to 15.2f, 11.8f to 14.2f, 9.9f to 9.8f, 13.6f to 9.8f),
            true, color,
        )
        "highlight" -> {
            line(7.2f, 10.8f, 12.6f, 5.4f, color, width = 3.8f)
            line(5.8f, 12.2f, 3.6f, 14.4f, color, width = 2.2f)
            line(2.8f, 15.4f, 8.2f, 15.4f, color, width = 2.2f)
        }
        "draw" -> {
            line(12.6f, 4f, 7f, 9.6f, color, width = 2.6f)
            poly(listOf(6.6f to 10f, 8f to 11.4f, 4.2f to 14.2f), true, color)
        }
        "note" -> {
            val p = Path()
            p.moveTo(3.4f, 3.4f); p.lineTo(14.6f, 3.4f); p.lineTo(14.6f, 10.6f); p.lineTo(10.6f, 14.6f); p.lineTo(3.4f, 14.6f); p.close()
            strokePath(p, color)
            line(10.6f, 14.6f, 10.6f, 10.6f, color)
            line(10.6f, 10.6f, 14.6f, 10.6f, color)
        }
        "write" -> {
            line(3.4f, 5.8f, 14.6f, 5.8f, color)
            line(3.4f, 10.2f, 11.4f, 10.2f, color)
            line(3.4f, 14.6f, 14.6f, 14.6f, color)
            line(13.4f, 8.2f, 13.4f, 12.6f, color, width = 1.9f)
        }
        "edit" -> {
            line(9f, 3.2f, 9f, 14.8f, color)
            line(5.8f, 3.2f, 12.2f, 3.2f, color)
            line(5.8f, 14.8f, 12.2f, 14.8f, color)
        }
        "eyedropper" -> {
            rotate(degrees = 45f, pivot = pt(9f, 9f)) {
                roundRect(6.6f, 1.8f, 4.8f, 5.2f, 1.4f, color)
                line(6.6f, 4.4f, 11.4f, 4.4f, color)
                line(9f, 7f, 9f, 13.8f, color)
                poly(listOf(7.2f to 13.6f, 10.8f to 13.6f, 9f to 16.4f), true, color)
            }
        }
        "shapes" -> {
            roundRect(2.4f, 8.4f, 6.4f, 6.4f, 0.8f, color)
            ellipse(12.8f, 5.8f, 2.8f, 2.8f, color)
        }
        "ink" -> {
            val p = Path()
            p.moveTo(9f, 2.4f); p.lineTo(13.2f, 10.2f); p.lineTo(9f, 15.4f); p.lineTo(4.8f, 10.2f); p.close()
            strokePath(p, color)
            ellipse(9f, 10.1f, 1.1f, 1.1f, color, filled = true)
            line(9f, 11.4f, 9f, 15f, color, width = 1.4f)
        }
        "eraser" -> {
            rotate(degrees = 45f, pivot = pt(9f, 9f)) {
                roundRect(3.4f, 5.6f, 11.2f, 6.8f, 1.4f, color)
                line(9.8f, 5.6f, 9.8f, 12.4f, color)
            }
        }
        "pages" -> {
            roundRect(5.6f, 2.4f, 9.4f, 11.2f, 1.4f, color)
            roundRect(3f, 4.4f, 9.4f, 11.2f, 1.4f, color)
            line(5f, 7.6f, 10.4f, 7.6f, color)
            line(5f, 10.4f, 10.4f, 10.4f, color)
        }
        "outline" -> for ((y, x2) in listOf(4.6f to 15f, 9f to 11.6f, 13.4f to 8.2f)) line(3.2f, y, x2, y, color)
        "marks" -> {
            val p = Path()
            p.moveTo(4.6f, 2.6f); p.lineTo(13.4f, 2.6f); p.lineTo(13.4f, 15.4f); p.lineTo(9f, 11.4f); p.lineTo(4.6f, 15.4f); p.close()
            strokePath(p, color)
        }
        "notes" -> {
            val p = Path()
            p.moveTo(3.2f, 5.6f)
            p.arcTo(androidx.compose.ui.geometry.Rect(pt(3.2f, 3.4f), Size(11.6f * s, 8.4f * s)), 90f, 180f, false)
            p.lineTo(14.8f, 12f); p.lineTo(15f, 12f)
            p.arcTo(androidx.compose.ui.geometry.Rect(pt(3.2f, 3.4f), Size(11.6f * s, 8.4f * s)), 0f, 90f, false)
            p.close()
            strokePath(p, color)
            poly(listOf(4.6f to 11.8f, 8.2f to 11.8f, 4.8f to 15.6f), true, color)
        }
        "blocks" -> {
            line(2.6f, 3.4f, 2.6f, 14.6f, color)
            for ((y, x2) in listOf(5f to 15.2f, 9f to 12.6f, 13f to 10f)) {
                line(5f, y, x2, y, color)
                ellipse(3f, y, 1f, 1f, color, filled = true)
            }
        }
        "bold" -> {
            line(5.2f, 3.4f, 5.2f, 14.6f, color, width = 2.3f)
            val p = Path()
            p.moveTo(5.2f, 3.4f); p.lineTo(10f, 3.4f)
            p.cubicTo(13.2f, 3.4f, 13.2f, 8.6f, 10f, 8.6f)
            p.lineTo(5.2f, 8.6f)
            p.moveTo(5.2f, 8.6f); p.lineTo(10.6f, 8.6f)
            p.cubicTo(14f, 8.6f, 14f, 14.6f, 10.6f, 14.6f)
            p.lineTo(5.2f, 14.6f)
            strokePath(p, color, width = 2.3f)
        }
        "italic" -> {
            line(7.6f, 3.4f, 13.2f, 3.4f, color)
            line(4.8f, 14.6f, 10.4f, 14.6f, color)
            line(10.4f, 3.4f, 7.6f, 14.6f, color)
        }
        "underline" -> {
            val p = Path()
            p.moveTo(5.2f, 3f); p.lineTo(5.2f, 8.6f)
            p.cubicTo(5.2f, 12.2f, 12.8f, 12.2f, 12.8f, 8.6f)
            p.lineTo(12.8f, 3f)
            strokePath(p, color)
            line(4f, 14.8f, 14f, 14.8f, color)
        }
        "strikeout" -> {
            val p = Path()
            p.moveTo(12.6f, 4.6f)
            p.cubicTo(11.6f, 2.8f, 5.8f, 2.8f, 5.8f, 6f)
            p.cubicTo(5.8f, 8.8f, 12.6f, 8.8f, 12.6f, 12f)
            p.cubicTo(12.6f, 15f, 6.2f, 15f, 5.2f, 13f)
            strokePath(p, color)
            line(2.8f, 9f, 15.2f, 9f, color)
        }
        "highlight_fill" -> {
            poly(listOf(6.4f to 11.4f, 11.6f to 3.4f, 14.2f to 5f, 9f to 13f), false, color)
            line(6.4f, 11.4f, 5f, 13.8f, color)
            line(3f, 15.2f, 15f, 15.2f, color, width = 2.4f)
        }
        "align_left" -> for ((y, x2) in listOf(4.2f to 15f, 7.4f to 10.6f, 10.6f to 15f, 13.8f to 11.4f)) line(3f, y, x2, y, color)
        "align_center" -> for ((y, x1, x2) in listOf(Triple(4.2f, 3f, 15f), Triple(7.4f, 5.2f, 12.8f), Triple(10.6f, 3f, 15f), Triple(13.8f, 4.8f, 13.2f))) line(x1, y, x2, y, color)
        "align_right" -> for ((y, x1) in listOf(4.2f to 3f, 7.4f to 7.4f, 10.6f to 3f, 13.8f to 6.6f)) line(x1, y, 15f, y, color)
        "bullet_list" -> for (y in listOf(4.6f, 9f, 13.4f)) {
            ellipse(3.7f, y, 1.1f, 1.1f, color, filled = true)
            line(6.8f, y, 15.2f, y, color)
        }
        "number_list" -> {
            line(3.6f, 3.4f, 3.6f, 6f, color); line(2.8f, 8.2f, 4.4f, 8.2f, color)
            line(4.4f, 8.2f, 2.8f, 10.2f, color); line(2.8f, 10.2f, 4.6f, 10.2f, color); line(2.8f, 13.4f, 4.4f, 13.4f, color)
            for (y in listOf(4.6f, 9.2f, 13.6f)) line(6.8f, y, 15.2f, y, color)
        }
        "line_spacing" -> {
            line(4.2f, 4f, 4.2f, 14f, color)
            line(2.6f, 5.8f, 4.2f, 3.8f, color); line(5.8f, 5.8f, 4.2f, 3.8f, color)
            line(2.6f, 12.2f, 4.2f, 14.2f, color); line(5.8f, 12.2f, 4.2f, 14.2f, color)
            for (y in listOf(4.6f, 9f, 13.4f)) line(8f, y, 15.2f, y, color)
        }
        "clear_format" -> {
            line(3.4f, 3.8f, 11.6f, 3.8f, color)
            line(7.5f, 3.8f, 5.8f, 13.8f, color)
            line(10.6f, 10.6f, 15f, 15f, color); line(15f, 10.6f, 10.6f, 15f, color)
        }
        "symbol" -> {
            val p = Path()
            p.moveTo(3.2f, 14.2f); p.lineTo(6.6f, 14.2f)
            p.cubicTo(4f, 11.4f, 4.4f, 3.8f, 9f, 3.8f)
            p.cubicTo(13.6f, 3.8f, 14f, 11.4f, 11.4f, 14.2f)
            p.lineTo(14.8f, 14.2f)
            strokePath(p, color)
        }
        "stamp" -> {
            val p = Path()
            p.moveTo(7.2f, 7.6f)
            p.cubicTo(6.2f, 3.2f, 11.8f, 3.2f, 10.8f, 7.6f)
            p.lineTo(11.4f, 9.6f); p.lineTo(14.6f, 10.6f); p.lineTo(14.6f, 12.8f); p.lineTo(3.4f, 12.8f); p.lineTo(3.4f, 10.6f); p.lineTo(6.6f, 9.6f); p.close()
            strokePath(p, color)
            line(2.8f, 15f, 15.2f, 15f, color)
        }
        "timer" -> {
            ellipse(9f, 10.2f, 6f, 6f, color)
            line(9f, 10.2f, 9f, 6.8f, color)
            line(9f, 10.2f, 11.2f, 11.8f, color)
            line(7f, 2.2f, 11f, 2.2f, color)
            line(14.2f, 4.6f, 15.4f, 3.4f, color)
        }
        "split" -> {
            roundRect(2f, 3f, 14f, 12f, 2f, color)
            line(9f, 3f, 9f, 15f, color)
            for (y in listOf(6.5f, 9f, 11.5f)) {
                line(4.2f, y, 7f, y, color); line(11f, y, 13.8f, y, color)
            }
        }
        "eye", "eye_off" -> {
            val p = Path()
            p.moveTo(1.8f, 9f)
            p.cubicTo(4.5f, 4.2f, 13.5f, 4.2f, 16.2f, 9f)
            p.cubicTo(13.5f, 13.8f, 4.5f, 13.8f, 1.8f, 9f)
            strokePath(p, color)
            ellipse(9f, 9f, 2.2f, 2.2f, color)
            if (name == "eye_off") line(3f, 3f, 15f, 15f, color)
        }
        "command" -> {
            ellipse(5.5f, 5.5f, 2.2f, 2.2f, color); ellipse(12.5f, 5.5f, 2.2f, 2.2f, color)
            ellipse(5.5f, 12.5f, 2.2f, 2.2f, color); ellipse(12.5f, 12.5f, 2.2f, 2.2f, color)
            drawRect(color, pt(5.5f, 5.5f), Size(7f * s, 7f * s), style = Stroke(width = 1.6f * s))
        }
        // phone extras (PC uses text glyphs ‹ › − + × for these)
        "close" -> {
            line(5.6f, 5.6f, 12.4f, 12.4f, color); line(12.4f, 5.6f, 5.6f, 12.4f, color)
        }
        "chevron_left" -> {
            val p = Path(); p.moveTo(11f, 3.5f); p.lineTo(5.5f, 9f); p.lineTo(11f, 14.5f)
            strokePath(p, color, width = 2f)
        }
        "chevron_right" -> {
            val p = Path(); p.moveTo(7f, 3.5f); p.lineTo(12.5f, 9f); p.lineTo(7f, 14.5f)
            strokePath(p, color, width = 2f)
        }
        "chevron_down" -> {
            val p = Path(); p.moveTo(3.5f, 7f); p.lineTo(9f, 12.5f); p.lineTo(14.5f, 7f)
            strokePath(p, color, width = 2f)
        }
        "plus" -> { line(9f, 3.5f, 9f, 14.5f, color, width = 2f); line(3.5f, 9f, 14.5f, 9f, color, width = 2f) }
        "minus" -> line(3.5f, 9f, 14.5f, 9f, color, width = 2f)
        "check" -> {
            val p = Path(); p.moveTo(3.5f, 9.5f); p.lineTo(7.5f, 13.5f); p.lineTo(14.5f, 4.5f)
            strokePath(p, color, width = 2f)
        }
        "more" -> for (x in listOf(4.5f, 9f, 13.5f)) ellipse(x, 9f, 1.4f, 1.4f, color, filled = true)
        else -> ellipse(9f, 9f, 7f, 7f, color)
    }
}
