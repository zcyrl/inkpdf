package com.inkpdf.android.analysis

import com.tom_roush.pdfbox.contentstream.PDFStreamEngine
import com.tom_roush.pdfbox.cos.COSBase
import com.tom_roush.pdfbox.cos.COSFloat
import com.tom_roush.pdfbox.cos.COSName
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.inkpdf.android.pdf.FilledRect
import com.inkpdf.android.pdf.PageInfo
import com.inkpdf.android.pdf.Pt
import com.inkpdf.android.pdf.RectPt
import kotlin.math.abs
import kotlin.math.min
import kotlin.math.max

data class CollectedPaths(
    /** horizontal stroke segments in display space: (x0, x1, y) */
    val segments: List<Triple<Float, Float, Float>>,
    /** filled rects in display space with their fill colour (for background resolution) */
    val filledRects: List<FilledRect>,
    val hasImage: Boolean,
)

/**
 * Walks a page content stream recording horizontal line segments and filled
 * rectangles (with the fill colour in effect), mirroring what the desktop
 * app reads from PyMuPDF `get_drawings()`. The CTM (cm/q/Q) is tracked so
 * producers that flip/translate coordinates still land in display space.
 */
class PathCollector(private val info: PageInfo) : PDFStreamEngine() {

    private var ctm = floatArrayOf(1f, 0f, 0f, 1f, 0f, 0f) // a b c d e f
    private val stack = mutableListOf<Pair<FloatArray, Triple<Int, Int, Int>>>()
    private var fillColor = Triple(0, 0, 0)

    private var cur: Pt? = null
    private val pendingSegments = mutableListOf<Pair<Pt, Pt>>()
    private val pendingRects = mutableListOf<FloatArray>() // user-space x y w h
    private var pendingHasCurve = false
    private var pendingHasVertical = false

    val segments = mutableListOf<Triple<Float, Float, Float>>()
    val filledRects = mutableListOf<FilledRect>()
    var hasImage = false

    private fun xf(x: Float, y: Float): Pt {
        val a = ctm[0]; val b = ctm[1]; val c = ctm[2]; val d = ctm[3]; val e = ctm[4]; val f = ctm[5]
        return Pt(a * x + c * y + e, b * x + d * y + f)
    }

    private fun toDisplay(p: Pt): Pt {
        val (dx, dy) = info.userToDisplay(p.x - info.cropX, p.y - info.cropY)
        return Pt(dx, dy)
    }

    private fun num(ops: List<COSBase>, i: Int): Float =
        (ops.getOrNull(i) as? COSFloat)?.floatValue() ?: 0f

    /** CTM' = M x CTM_old (PDF premultiply, row-vector convention). */
    private fun concat(m: FloatArray) {
        val o = ctm
        ctm = floatArrayOf(
            m[0] * o[0] + m[1] * o[2],
            m[0] * o[1] + m[1] * o[3],
            m[2] * o[0] + m[3] * o[2],
            m[2] * o[1] + m[3] * o[3],
            m[4] * o[0] + m[5] * o[2] + o[4],
            m[4] * o[1] + m[5] * o[3] + o[5],
        )
    }

    override fun processOperator(operator: String, operands: MutableList<COSBase>) {
        try {
            when (operator) {
                "cm" -> if (operands.size >= 6) {
                    concat(FloatArray(6) { num(operands, it) })
                }
                "q" -> stack.add(ctm.copyOf() to fillColor)
                "Q" -> if (stack.isNotEmpty()) {
                    val (c, col) = stack.removeAt(stack.lastIndex)
                    ctm = c; fillColor = col
                }
                "m" -> {
                    cur = xf(num(operands, 0), num(operands, 1))
                    pendingHasCurve = false
                }
                "l" -> {
                    val nxt = xf(num(operands, 0), num(operands, 1))
                    cur?.let { from ->
                        pendingSegments.add(from to nxt)
                        val dx = abs(nxt.x - from.x); val dy = abs(nxt.y - from.y)
                        if (dy > 6f && dx < 2f) pendingHasVertical = true
                    }
                    cur = nxt
                }
                "c", "v", "y" -> {
                    pendingHasCurve = true
                    val n = operands.size
                    if (n >= 2) cur = xf(num(operands, n - 2), num(operands, n - 1))
                }
                "re" -> {
                    val x = num(operands, 0); val y = num(operands, 1)
                    val w = num(operands, 2); val h = num(operands, 3)
                    // transform the four corners, store the axis-aligned bbox
                    val pts = listOf(xf(x, y), xf(x + w, y), xf(x, y + h), xf(x + w, y + h))
                    val minX = pts.minOf { it.x }; val maxX = pts.maxOf { it.x }
                    val minY = pts.minOf { it.y }; val maxY = pts.maxOf { it.y }
                    pendingRects.add(floatArrayOf(minX, minY, maxX - minX, maxY - minY))
                }
                "h" -> { /* close path: ignored for straight segments */ }
                "rg", "RG" -> if (operands.size >= 3) {
                    if (operator == "rg") fillColor = Triple(
                        (num(operands, 0) * 255).toInt().coerceIn(0, 255),
                        (num(operands, 1) * 255).toInt().coerceIn(0, 255),
                        (num(operands, 2) * 255).toInt().coerceIn(0, 255),
                    )
                }
                "g", "G" -> if (operands.isNotEmpty() && operator == "g") {
                    val v = (num(operands, 0) * 255).toInt().coerceIn(0, 255)
                    fillColor = Triple(v, v, v)
                }
                "k", "K" -> if (operands.size >= 4 && operator == "k") {
                    fun ch(base: Float, key: Float) = ((1f - key) * (1f - base) * 255f).toInt().coerceIn(0, 255)
                    fillColor = Triple(
                        ch(num(operands, 0), num(operands, 3)),
                        ch(num(operands, 1), num(operands, 3)),
                        ch(num(operands, 2), num(operands, 3)),
                    )
                }
                "sc", "scn", "SC", "SCN" -> if (operands.size >= 3) {
                    fillColor = Triple(
                        (num(operands, 0) * 255).toInt().coerceIn(0, 255),
                        (num(operands, 1) * 255).toInt().coerceIn(0, 255),
                        (num(operands, 2) * 255).toInt().coerceIn(0, 255),
                    )
                }
                "Do" -> { hasImage = true }
                "S", "s" -> flushStroke()
                "f", "F", "f*" -> flushFill()
                "B", "B*", "b", "b*" -> { flushFill(); flushStroke() }
                "n" -> clearPending()
                else -> {
                    // delegate CTM/text handling for cm/q/Q already done above;
                    // everything else is ignored (words come from the stripper)
                }
            }
        } catch (_: Exception) { }
        // NOTE: intentionally not calling super for path ops (we record raw);
        // super would also maintain state we don't need.
    }

    private fun clearPending() {
        pendingSegments.clear(); pendingRects.clear()
        pendingHasCurve = false; pendingHasVertical = false
    }

    private fun flushStroke() {
        val hasHoriz = pendingSegments.count { (a, b) ->
            abs(b.y - a.y) < 0.6f && abs(b.x - a.x) >= 0.05f
        }
        // card/box borders: closed shapes with vertical/curve + <=2 horizontals are skipped,
        // mirroring _extract_vector_segments
        val skip = (pendingHasCurve || pendingHasVertical) && hasHoriz <= 2 && pendingRects.isEmpty()
        if (!skip) {
            for ((a, b) in pendingSegments) {
                if (abs(b.y - a.y) < 0.6f && abs(b.x - a.x) > 0.05f) {
                    val p1 = toDisplay(a); val p2 = toDisplay(b)
                    segments.add(Triple(min(p1.x, p2.x), max(p1.x, p2.x), (p1.y + p2.y) / 2f))
                }
            }
            for (r in pendingRects) {
                if (r[3] in 0f..1.5f && r[2] > 0.05f) {
                    val p1 = toDisplay(Pt(r[0], r[1])); val p2 = toDisplay(Pt(r[0] + r[2], r[1] + r[3]))
                    segments.add(Triple(min(p1.x, p2.x), max(p1.x, p2.x), (p1.y + p2.y) / 2f))
                }
            }
        }
        clearPending()
    }

    private fun flushFill() {
        for (r in pendingRects) {
            val p1 = toDisplay(Pt(r[0], r[1])); val p2 = toDisplay(Pt(r[0] + r[2], r[1] + r[3]))
            val rect = RectPt(minOf(p1.x, p2.x), minOf(p1.y, p2.y), maxOf(p1.x, p2.x), maxOf(p1.y, p2.y))
            filledRects.add(FilledRect(rect, fillColor))
            if (rect.height < 1.5f && rect.width > 0.05f) {
                // white fills are backgrounds/watermarks, not answer lines (1:1 with PC)
                val white = fillColor.first > 235 && fillColor.second > 235 && fillColor.third > 235
                if (!white) segments.add(Triple(rect.x0, rect.x1, (rect.y0 + rect.y1) / 2f))
            }
        }
        clearPending()
    }

    companion object {
        fun collect(page: PDPage, info: PageInfo): CollectedPaths {
            val collector = PathCollector(info)
            return try {
                collector.processPage(page)
                CollectedPaths(collector.segments.toList(), collector.filledRects.toList(), collector.hasImage)
            } catch (_: Exception) {
                CollectedPaths(emptyList(), emptyList(), false)
            }
        }
    }
}
