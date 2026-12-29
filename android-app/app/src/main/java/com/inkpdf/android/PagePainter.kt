package com.inkpdf.android

import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * Draws one page and its overlays: the desktop's ``PageItem.paint``, with the
 * same colours and sizes. ``px`` turns the desktop's screen pixels into ours.
 */
class PagePainter(private val px: Float, private val fonts: Map<String, Typeface>) {
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val picture = Paint(Paint.FILTER_BITMAP_FLAG)
    private val letters = Paint(Paint.ANTI_ALIAS_FLAG or Paint.SUBPIXEL_TEXT_FLAG)
    private val box = RectF()
    private val path = Path()
    private val dash = DashPathEffect(floatArrayOf(6 * px, 4.5f * px), 0f)

    fun shadow(canvas: Canvas, width: Float, height: Float) {
        for ((spread, alpha) in SHADOW) {
            fill.color = Color.argb(alpha, 0, 0, 0)
            val s = spread * px
            canvas.drawRoundRect(-s, -s + 2 * px, width + s, height + s + 3 * px, s + px, s + px, fill)
        }
    }

    fun page(canvas: Canvas, page: Page, scale: Float, paper: Int) {
        val width = page.width * scale
        val height = page.height * scale
        val image = page.image
        if (image == null) {
            fill.color = paper
            canvas.drawRect(0f, 0f, width, height, fill)
        } else {
            box.set(0f, 0f, width, height)
            canvas.drawBitmap(image, null, box, picture)
        }
        val tile = page.tile
        val clip = page.tileClip
        if (tile != null && clip != null) {
            place(clip, scale)
            canvas.drawBitmap(tile, null, box, picture)
        }
        overlays(canvas, page, scale)
    }

    private fun place(rect: FloatArray, scale: Float) =
        box.set(rect[0] * scale, rect[1] * scale, rect[2] * scale, rect[3] * scale)

    private fun overlays(canvas: Canvas, page: Page, scale: Float) {
        fill.color = Color.argb(92, 64, 132, 255)
        for (rect in page.selected) { place(rect, scale); canvas.drawRect(box, fill) }
        for (rect in page.hits) hit(canvas, rect, scale, page.activeHit?.contentEquals(rect) == true)
        line.color = Color.argb(230, 255, 0, 220)
        line.strokeWidth = px
        for ((x0, x1, y) in page.debug) canvas.drawLine(x0 * scale, y * scale, x1 * scale, y * scale, line)
        for (shape in page.shapes) shape(canvas, shape, scale)
        fill.color = Color.argb(88, 59, 130, 246)
        for (rect in page.selections) { place(rect, scale); canvas.drawRect(box, fill) }
        page.writeBox?.let { writeBox(canvas, it, scale) }
        for (stroke in page.strokes) stroke(canvas, stroke, scale)
        for (row in page.committed) writing(canvas, row, scale)
        for (row in page.lines) writing(canvas, row, scale)
        page.caret?.let { (x, top, bottom) ->
            line.color = Color.argb(235, 37, 99, 235)
            line.strokeWidth = 1.8f * px
            canvas.drawLine(x * scale, top * scale, x * scale, bottom * scale, line)
        }
    }

    private fun hit(canvas: Canvas, rect: FloatArray, scale: Float, active: Boolean) {
        place(rect, scale)
        fill.color = if (active) Color.argb(145, 255, 140, 0) else Color.argb(88, 255, 214, 10)
        canvas.drawRect(box, fill)
        line.color = if (active) Color.argb(240, 215, 85, 0) else Color.argb(190, 235, 150, 0)
        line.strokeWidth = if (active) 2 * px else px
        canvas.drawRect(box, line)
    }

    private fun writeBox(canvas: Canvas, rect: FloatArray, scale: Float) {
        place(rect, scale)
        box.inset(-4 * px, -3 * px)
        fill.color = Color.argb(32, 59, 130, 246)
        canvas.drawRect(box, fill)
        line.color = Color.argb(220, 59, 130, 246)
        line.strokeWidth = 1.5f * px
        line.pathEffect = dash
        canvas.drawRoundRect(box, 4 * px, 4 * px, line)
        line.pathEffect = null
        fill.color = Color.argb(240, 59, 130, 246)
        for (x in listOf(box.left, box.right)) for (y in listOf(box.top, box.bottom)) {
            canvas.drawCircle(x, y, 3.5f * px, fill)
        }
    }

    private fun stroke(canvas: Canvas, stroke: Stroke, scale: Float) {
        if (stroke.points.size < 2) return
        line.color = stroke.color
        line.strokeWidth = max(0.7f * px, stroke.width * scale)
        path.rewind()
        stroke.points.forEachIndexed { index, (x, y) ->
            if (index == 0) path.moveTo(x * scale, y * scale) else path.lineTo(x * scale, y * scale)
        }
        canvas.drawPath(path, line)
    }

    private fun shape(canvas: Canvas, shape: Shape, scale: Float) {
        val (x0, y0, x1, y1) = shape.rect?.map { it * scale } ?: return
        box.set(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        line.color = shape.color
        line.strokeWidth = max(1.2f * px, shape.width * scale)
        when (shape.kind) {
            "mask" -> {
                fill.color = shape.color
                fill.alpha = (255 * shape.opacity).toInt().coerceIn(0, 255)
                canvas.drawRect(box, fill)
            }
            "ellipse" -> canvas.drawOval(box, line)
            "line" -> canvas.drawLine(x0, y0, x1, y1, line)
            "arrow" -> {
                canvas.drawLine(x0, y0, x1, y1, line)
                val length = hypot(x1 - x0, y1 - y0)
                if (length > 4 * px) {
                    val ux = (x1 - x0) / length
                    val uy = (y1 - y0) / length
                    val head = min(14 * scale, length * 0.35f)
                    val wing = head * 0.48f
                    canvas.drawLine(x1, y1, x1 - ux * head + uy * wing, y1 - uy * head - ux * wing, line)
                    canvas.drawLine(x1, y1, x1 - ux * head - uy * wing, y1 - uy * head + ux * wing, line)
                }
            }
            "snapshot" -> {
                line.strokeWidth = 1.5f * px
                line.pathEffect = dash
                canvas.drawRect(box, line)
                line.pathEffect = null
            }
            else -> canvas.drawRect(box, line)
        }
    }

    private fun writing(canvas: Canvas, row: Line, scale: Float) {
        if (row.text.isEmpty()) return
        val x = row.x * scale
        val y = row.y * scale
        val size = row.size * scale
        val width = row.width * scale
        parseColor(row.highlight)?.let { color ->
            fill.color = color
            if (!row.highlight.equals("#ffffff", true)) fill.alpha = 140
            canvas.drawRect(x - 2 * scale, y - size * 0.88f, x + width + 2 * scale, y + size * 0.27f, fill)
        }
        letters.typeface = fonts[row.family] ?: Typeface.DEFAULT
        letters.textSize = size
        letters.color = row.color
        letters.isFakeBoldText = row.bold
        letters.textSkewX = if (row.italic) -0.21f else 0f
        // Letter by letter at the engine's positions, so rows end exactly
        // where they will in the saved PDF.
        var at = 0
        var number = 0
        while (at < row.text.length && number < row.edges.size) {
            val next = at + Character.charCount(row.text.codePointAt(at))
            canvas.drawText(row.text, at, next, x + row.edges[number] * scale, y, letters)
            at = next
            number++
        }
        if (row.underline || row.strikeout) {
            line.color = row.color
            line.strokeWidth = max(0.8f * px, size * 0.065f)
            if (row.underline) canvas.drawLine(x, y + size * 0.14f, x + width, y + size * 0.14f, line)
            if (row.strikeout) canvas.drawLine(x, y - size * 0.30f, x + width, y - size * 0.30f, line)
        }
    }

    private companion object {
        val SHADOW = listOf(10f to 9, 6f to 16, 3f to 26, 1f to 40)
    }
}

/** ``#rrggbb`` or the theme's ``rgba(r, g, b, a)`` with alpha up to 255. */
fun parseColor(text: String): Int? {
    if (text.startsWith("rgba")) {
        val (r, g, b, a) = Regex("[\\d.]+").findAll(text).map { it.value.toFloat().toInt() }.toList()
            .takeIf { it.size == 4 } ?: return null
        return Color.argb(a, r, g, b)
    }
    val digits = text.removePrefix("#")
    if (!text.startsWith("#") || digits.length != 6) return null
    return digits.toIntOrNull(16)?.or(0xFF000000.toInt())
}
