package com.inkpdf.android

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** Where one page lies, in pixels of the unrotated page strip. */
class PageBox(val x: Float, val y: Float, val width: Float, val height: Float) {
    val right get() = x + width
    val bottom get() = y + height
}

/**
 * All pages laid out at one scale, like the desktop's ``PdfView._relayout``.
 * ``strip`` coordinates are unrotated; ``view`` ones are what is scrolled over.
 */
class Scene(val boxes: List<PageBox?>, val stripWidth: Float, val stripHeight: Float, val rotation: Int) {
    private val turned = rotation % 180 != 0
    val width = if (turned) stripHeight else stripWidth
    val height = if (turned) stripWidth else stripHeight

    fun toStrip(x: Float, y: Float): FloatArray = when (rotation) {
        90 -> floatArrayOf(y, stripHeight - x)
        180 -> floatArrayOf(stripWidth - x, stripHeight - y)
        270 -> floatArrayOf(stripWidth - y, x)
        else -> floatArrayOf(x, y)
    }

    fun toView(x: Float, y: Float): FloatArray = when (rotation) {
        90 -> floatArrayOf(stripHeight - y, x)
        180 -> floatArrayOf(stripWidth - x, stripHeight - y)
        270 -> floatArrayOf(y, stripWidth - x)
        else -> floatArrayOf(x, y)
    }

    /** Left, top, right, bottom of a strip rectangle after rotation. */
    fun rectToView(left: Float, top: Float, right: Float, bottom: Float): FloatArray {
        val a = toView(left, top)
        val b = toView(right, bottom)
        return floatArrayOf(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
    }

    fun pageAt(x: Float, y: Float): Int = boxes.indexOfFirst {
        it != null && x >= it.x && x < it.right && y >= it.y && y < it.bottom
    }

    /** The page closest to a strip point, or -1 without pages. */
    fun nearest(x: Float, y: Float): Int {
        var best = -1
        var distance = Float.MAX_VALUE
        boxes.forEachIndexed { index, box ->
            if (box != null) {
                val away = max(0f, max(box.x - x, x - box.right)) + max(0f, max(box.y - y, y - box.bottom))
                if (away < distance) {
                    best = index
                    distance = away
                }
            }
        }
        return best
    }
}

/** Page numbers side by side on each row. */
fun rowsOf(count: Int, mode: String): List<List<Int>> = when (mode) {
    "two" -> (0 until count).chunked(2)
    "book" -> if (count == 0) emptyList() else listOf(listOf(0)) + (1 until count).chunked(2)
    else -> (0 until count).map { listOf(it) }
}

fun arrange(sizes: List<FloatArray>, mode: String, current: Int, scale: Float,
            gap: Float, margin: Float, rotation: Int): Scene {
    val boxes = arrayOfNulls<PageBox>(sizes.size)
    val rows = if (mode == "single" && sizes.isNotEmpty()) listOf(listOf(current.coerceIn(sizes.indices)))
               else rowsOf(sizes.size, mode)
    val widths = rows.map { row -> row.sumOf { (sizes[it][0] * scale).toDouble() }.toFloat() + gap * (row.size - 1) }
    val widest = widths.maxOrNull() ?: 0f
    var y = margin
    rows.forEachIndexed { number, row ->
        var x = margin + (widest - widths[number]) / 2
        for (page in row) {
            val (width, height) = sizes[page].map { it * scale }
            // Whole pixels keep the page edges crisp.
            boxes[page] = PageBox(Math.round(x).toFloat(), Math.round(y).toFloat(), width, height)
            x += width + gap
        }
        y += row.maxOf { sizes[it][1] * scale } + gap
    }
    return Scene(boxes.asList(), widest + margin * 2, max(0f, y - gap) + margin, rotation)
}

/** The zoom at which a page fills the width, or fits completely. */
fun fitZoom(page: FloatArray, mode: String, fit: String, rotation: Int, density: Float,
            width: Float, height: Float, gap: Float, margin: Float): Float {
    val turned = rotation % 180 != 0
    val pair = mode == "two" || mode == "book"
    val across = page[0] * (if (pair) 2 else 1) * density
    val gaps = if (pair) gap else 0f
    val down = page[1] * density
    val roomX = max(1f, width - 2 * margin)
    val roomY = max(1f, height - 2 * margin)
    val byWidth = if (turned) roomX / down else (roomX - gaps) / across
    val byHeight = if (turned) (roomY - gaps) / across else roomY / down
    return (if (fit == "page") min(byWidth, byHeight) else byWidth).coerceIn(MIN_ZOOM, MAX_ZOOM)
}

const val MIN_ZOOM = 0.1f
const val MAX_ZOOM = 8f

/** Scroll position kept inside the content; content smaller than the room is centred. */
fun boundScroll(wanted: Float, content: Float, view: Float, before: Float, after: Float): Float {
    val room = view - before - after
    return if (content <= room) -(before + (room - content) / 2)
           else wanted.coerceIn(-before, content + after - view)
}

/** One replacement that turns the old text into the new one. */
class TextChange(val start: Int, val end: Int, val text: String)

/**
 * The smallest change between two texts, ending at the caret when several are
 * possible ("aab" to "aaab"): that is where the letter was typed.
 */
fun textChange(old: String, new: String, caret: Int): TextChange? {
    if (old == new) return null
    val shorter = min(old.length, new.length)
    var tail = 0
    val tailLimit = min(shorter, new.length - caret.coerceIn(0, new.length))
    while (tail < tailLimit && old[old.length - 1 - tail] == new[new.length - 1 - tail]) tail++
    if (tail > 0 && old[old.length - tail].isLowSurrogate()) tail--
    var head = 0
    while (head < shorter - tail && old[head] == new[head]) head++
    if (head > 0 && old[head - 1].isHighSurrogate()) head--
    return TextChange(head, old.length - tail, new.substring(head, new.length - tail))
}

/** Whether a sharp render at ``have`` can be shown for ``want``. */
fun sameScale(have: Float, want: Float) = abs(have - want) <= 0.01f * want
