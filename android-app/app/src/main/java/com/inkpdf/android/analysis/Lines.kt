package com.inkpdf.android.analysis

import android.graphics.Bitmap
import com.inkpdf.android.pdf.RectPt
import com.inkpdf.android.pdf.Word
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Answer-line detection and block grouping — a faithful port of the desktop
 * `analysis/lines.py` (same thresholds: merge gaps < 6 pt at |dy| <= 0.8,
 * min length 40 pt, thin rects < 1.5 pt, >=70% line-chars text spans >= 8,
 * grouping at 1.4x median pitch, underline/header filtering, raster scan
 * for scanned pages).
 */
data class AnswerLine(
    val page: Int,
    val x0: Float,
    val x1: Float,
    val y: Float,
    val blockId: Int = -1,
    val pitch: Float = 0f,
)

data class AnswerBlock(
    val blockId: Int,
    val page: Int,
    val lines: List<AnswerLine>,
    val pitch: Float,
)

private val LINE_CHARS = setOf('.', '_', '…', '-', '—', '–', '‒', '―', '⋅', '·', '•')
private const val DY_TOL = 0.6f
private const val Y_MERGE_TOL = 0.8f
private const val GAP_MERGE_TOL = 6f
private const val MIN_LINE_LEN = 40f
private const val MAX_RECT_HEIGHT = 1.5f
private const val DEFAULT_PITCH = 22f

private fun isLineText(text: String): Boolean {
    val stripped = text.trim()
    if (stripped.length < 8) return false
    val count = stripped.count { it in LINE_CHARS }
    if (count.toFloat() / stripped.length >= 0.70f) return true
    val nonSpace = stripped.filter { !it.isWhitespace() }
    return nonSpace.length >= 8 && nonSpace.all { it in LINE_CHARS }
}

/**
 * Dotted/underscored text runs from extracted words. Words have already lost
 * the per-character run detail of the PC span decoder, so a word made mostly
 * of line characters contributes its own span as a segment (runs of >= 8).
 */
private fun textSegments(words: List<Word>): List<Triple<Float, Float, Float>> {
    val out = mutableListOf<Triple<Float, Float, Float>>()
    for (w in words) {
        val text = w.text
        val lineCount = text.count { it in LINE_CHARS }
        if (lineCount < 8) continue
        if (!isLineText(text)) continue
        // baseline y in display space is rect bottom-ish; PC uses the span origin
        out.add(Triple(w.rect.x0, w.rect.x1, w.baseline.y))
    }
    return out
}

fun mergeSegments(
    segments: List<Triple<Float, Float, Float>>,
    yTol: Float = Y_MERGE_TOL,
    maxGap: Float = GAP_MERGE_TOL,
    minLen: Float = MIN_LINE_LEN,
): List<Triple<Float, Float, Float>> {
    val cleaned = segments.map { (x0, x1, y) -> Triple(min(x0, x1), max(x0, x1), y) }
        .filter { abs(it.second - it.first) > 0.05f }
        .sortedWith(compareBy({ it.third }, { it.first }, { it.second }))
    if (cleaned.isEmpty()) return emptyList()

    val bands = mutableListOf<MutableList<Triple<Float, Float, Float>>>()
    for (seg in cleaned) {
        val band = bands.lastOrNull()
        if (band == null) {
            bands.add(mutableListOf(seg)); continue
        }
        val bandY = band.sumOf { it.third.toDouble() } / band.size
        if (abs(seg.third - bandY) <= yTol || abs(seg.third - band.last().third) <= yTol) band.add(seg)
        else bands.add(mutableListOf(seg))
    }

    val merged = mutableListOf<Triple<Float, Float, Float>>()
    for (band in bands) {
        val sorted = band.sortedWith(compareBy({ it.first }, { it.second }))
        var (curX0, curX1, curY) = sorted[0]
        var curW = max(0.1f, curX1 - curX0)
        for ((nx0, nx1, ny) in sorted.drop(1)) {
            if (nx0 - curX1 < maxGap && abs(ny - curY) <= yTol) {
                val w = max(0.1f, nx1 - nx0)
                curY = (curY * curW + ny * w) / (curW + w)
                curW += w
                curX0 = min(curX0, nx0); curX1 = max(curX1, nx1)
            } else {
                if (curX1 - curX0 >= minLen) merged.add(Triple(curX0, curX1, curY))
                curX0 = nx0; curX1 = nx1; curY = ny
                curW = max(0.1f, curX1 - curX0)
            }
        }
        if (curX1 - curX0 >= minLen) merged.add(Triple(curX0, curX1, curY))
    }
    return merged.sortedWith(compareBy({ it.third }, { it.first }))
}

private fun similarXExtent(a: AnswerLine, b: AnswerLine): Boolean {
    val widthA = max(1f, a.x1 - a.x0)
    val widthB = max(1f, b.x1 - b.x0)
    val overlap = min(a.x1, b.x1) - max(a.x0, b.x0)
    if (overlap <= 0f) return false
    if (overlap / min(widthA, widthB) < 0.60f) return false
    return abs(a.x1 - b.x1) <= 45f && abs(a.x0 - b.x0) <= 75f
}

private fun medianFloat(values: List<Float>): Float {
    if (values.isEmpty()) return DEFAULT_PITCH
    val s = values.sorted()
    val mid = s.size / 2
    return if (s.size % 2 == 1) s[mid] else (s[mid - 1] + s[mid]) / 2f
}

fun groupAnswerBlocks(lines: List<AnswerLine>): List<AnswerBlock> {
    if (lines.isEmpty()) return emptyList()
    val ordered = lines.sortedWith(compareBy({ it.page }, { it.y }, { it.x0 }))

    val candidateGaps = mutableListOf<Float>()
    for (i in 0 until ordered.size - 1) {
        val prev = ordered[i]; val curr = ordered[i + 1]
        if (prev.page != curr.page) continue
        val dy = curr.y - prev.y
        if (dy in 5f..72f && similarXExtent(prev, curr)) candidateGaps.add(dy)
    }
    val medianPitch = medianFloat(candidateGaps)
    val maxGap = 1.4f * medianPitch

    val rawGroups = mutableListOf<MutableList<AnswerLine>>()
    rawGroups.add(mutableListOf(ordered[0]))
    for (curr in ordered.drop(1)) {
        val group = rawGroups.last()
        val prev = group.last()
        val dy = curr.y - prev.y
        val fits = if (group.size >= 2) {
            val own = group[group.lastIndex].y - group[group.lastIndex - 1].y
            abs(dy - own) <= max(2f, 0.4f * own)
        } else {
            dy in 4f..max(maxGap, 45f)
        }
        if (curr.page == prev.page && dy >= 4f && fits && similarXExtent(prev, curr)) {
            group.add(curr)
        } else {
            rawGroups.add(mutableListOf(curr))
        }
    }
    val kept = rawGroups.filter { g ->
        !(g.size >= 6 && (g.last().y - g.first().y) / (g.size - 1) < 9f)
    }
    if (kept.isEmpty()) return emptyList()

    return kept.mapIndexed { blockId, group ->
        val pitch = if (group.size >= 2) {
            val gaps = (1 until group.size).map { group[it].y - group[it - 1].y }.filter { it > 1f }
            medianFloat(gaps)
        } else medianPitch
        val updated = group.map { it.copy(blockId = blockId, pitch = pitch) }
        AnswerBlock(blockId, updated[0].page, updated, pitch)
    }
}

private val HANDWRITING_TAGS = listOf(
    "caveat", "patrick", "kalam", "homemade", "hand", "script", "indie", "architect",
    "dancing", "permanent", "gochi", "shortstack", "comic", "courgette", "marker", "pen", "write", "casual",
)

private fun spanIsHandwriting(fontName: String): Boolean {
    val low = fontName.lowercase()
    return HANDWRITING_TAGS.any { it in low }
}

/** Non-line printed text boxes (words), excluding our own handwriting. */
private fun nonLineTextBoxes(words: List<Word>): List<RectPt> =
    words.filter { w ->
        !spanIsHandwriting(w.fontName) && !isLineText(w.text)
    }.map { it.rect }

private fun filterUnderlinesAndHeaders(
    segments: List<Triple<Float, Float, Float>>,
    textBoxes: List<RectPt>,
    pageHeight: Float,
): List<Triple<Float, Float, Float>> {
    val out = mutableListOf<Triple<Float, Float, Float>>()
    for ((x0, x1, y) in segments) {
        val width = max(1f, x1 - x0)
        if (pageHeight > 200f && (y < 32f || y > pageHeight - 36f)) continue
        var overlapped = 0f
        for (tb in textBoxes) {
            if (tb.y0 - 1.5f <= y && y <= tb.y1 + 10.5f) {
                val ov = min(x1, tb.x1) - max(x0, tb.x0)
                if (ov > 0) overlapped += ov
            }
        }
        if (overlapped / width >= 0.15f || overlapped >= 40f) continue
        out.add(Triple(x0, x1, y))
    }
    return out
}

/**
 * Raster answer-line scan for scanned/image pages (port of
 * `_extract_raster_segments`): long dark neutral runs, thin-band test,
 * clear-stretch trimming. [bitmap] is the page rendered in display space;
 * returns segments in PDF points.
 */
fun extractRasterSegments(bitmap: Bitmap, displayW: Float, displayH: Float): List<Triple<Float, Float, Float>> {
    val w = bitmap.width; val h = bitmap.height
    if (w < 40 || h < 40) return emptyList()
    val dpi = bitmap.width.toFloat() / max(1f, displayW) * 72f
    val px = dpi / 72f
    val pixels = IntArray(w * h)
    bitmap.getPixels(pixels, 0, w, 0, 0, w, h)

    // background level from a coarse sample (median of sampled gray/3)
    val sample = mutableListOf<Int>()
    val stepY = max(1, h / 80); val stepX = max(1, w / 80)
    var yy = 0
    while (yy < h) {
        var xx = 0
        while (xx < w) {
            val c = pixels[yy * w + xx]
            sample.add((android.graphics.Color.red(c) + android.graphics.Color.green(c) + android.graphics.Color.blue(c)) / 3)
            xx += stepX
        }
        yy += stepY
    }
    sample.sort()
    val background = sample[sample.size / 2].toFloat()
    val darkThreshold = if (background >= 100f) min(205f, background - 42f) else min(235f, background + 55f)
    val lightRules = background < 100f

    // dark mask + neutral chroma
    val dark = BooleanArray(w * h)
    for (i in pixels.indices) {
        val c = pixels[i]
        val r = android.graphics.Color.red(c); val g = android.graphics.Color.green(c); val b = android.graphics.Color.blue(c)
        val gray = (r + g + b) / 3f
        val chroma = maxOf(r, g, b) - minOf(r, g, b)
        dark[i] = if (!lightRules) gray < darkThreshold && chroma < 40 else gray > darkThreshold && chroma < 40
    }

    val minSpan = max((48f * px).roundToInt(), (w * 0.07f).toInt())
    val gapPx = max(6, (5f * px).roundToInt())
    val off0 = max(2, (1.5f * px).roundToInt())
    val off1 = max(off0 + 2, (4.2f * px).roundToInt())

    // column prefix sums for band queries
    val colPrefix = IntArray((h + 1) * w)
    for (y in 0 until h) {
        var run = 0
        for (x in 0 until w) {
            val idx = y * w + x
            if (dark[idx]) run++
            colPrefix[idx + w] = colPrefix[y * w + x] + if (dark[idx]) 1 else 0
        }
    }
    fun bandCount(x: Int, lo: Int, hi: Int): Int {
        val a = lo.coerceIn(0, h); val b = hi.coerceIn(0, h)
        if (b <= a) return 0
        return colPrefix[b * w + x] - colPrefix[a * w + x]
    }

    data class Cand(val y: Int, val x0: Int, val x1: Int)
    val candidates = mutableListOf<Cand>()
    for (y in 0 until h) {
        // thin test: row pixel itself must be clear above/below in its band; we
        // evaluate per run below, here just collect dark runs
        var x = 0
        while (x < w) {
            if (!dark[y * w + x]) { x++; continue }
            val startRun = x
            var lastDark = x
            var gap = 0
            x++
            while (x < w) {
                if (dark[y * w + x]) { lastDark = x; gap = 0 }
                else {
                    gap++
                    if (gap > gapPx) break
                }
                x++
            }
            val length = lastDark - startRun
            if (length < minSpan) continue
            val density = length.toFloat() / (length + 1f) // runs are dense by construction after gap merge approx
            if (density < 0.18f) continue
            // thin test over the run's columns (sample every column in first span)
            var thinOk = true
            var cx = startRun
            var checked = 0
            while (cx <= lastDark && checked < 64) {
                val above = bandCount(cx, y - off1, y - off0 + 1)
                val below = bandCount(cx, y + off0, y + off1 + 1)
                if (above > 0 || below > 0) { thinOk = false; break }
                cx += max(1, length / 64); checked++
            }
            if (thinOk) candidates.add(Cand(y, startRun, lastDark))
        }
    }
    if (candidates.isEmpty()) return emptyList()

    // group neighbouring rows (same x overlap, dy <= 3)
    val groups = mutableListOf<MutableList<Cand>>()
    for (cand in candidates.sortedWith(compareBy({ it.y }, { it.x0 }))) {
        var placed = false
        for (group in groups.takeLast(4)) {
            val last = group.last()
            if (cand.y - last.y <= 3 && min(cand.x1, last.x1) - max(cand.x0, last.x0) > 0) {
                group.add(cand); placed = true; break
            }
        }
        if (!placed) groups.add(mutableListOf(cand))
    }

    val scale = 72f / dpi
    val segments = mutableListOf<Triple<Float, Float, Float>>()
    for (group in groups) {
        val best = group.maxByOrNull { it.x1 - it.x0 } ?: continue
        var x0 = best.x0; var x1 = best.x1
        val yTop = group.first().y; val yBottom = group.last().y
        // clear-stretch: longest stretch with clear paper above the run
        val bandTop = max(0, (yTop - 7.5f * px).toInt())
        val bandBottom = max(bandTop, (yTop - 1.5f * px).toInt())
        if (bandBottom > bandTop) {
            var bestStart = 0; var bestEnd = -1
            var runStart = -1; var lastClear = -1; var blockedRun = 0
            val tolerance = max(2, (1.5f * px).roundToInt())
            for (cx in x0..x1) {
                var blocked = false
                var ry = bandTop
                while (ry < bandBottom) { if (dark[ry * w + cx]) { blocked = true; break }; ry++ }
                if (!blocked) {
                    if (runStart < 0) runStart = cx
                    lastClear = cx; blockedRun = 0
                } else {
                    blockedRun++
                    if (runStart >= 0 && blockedRun > tolerance) {
                        if (lastClear - runStart > bestEnd - bestStart) { bestStart = runStart; bestEnd = lastClear }
                        runStart = -1
                    }
                }
            }
            if (runStart >= 0 && lastClear - runStart > bestEnd - bestStart) { bestStart = runStart; bestEnd = lastClear }
            if (bestEnd <= bestStart) continue
            x1 = best.x0 + bestEnd; x0 = best.x0 + bestStart
            // thin underneath check
            val belowTop = (yBottom + 1.5f * px).toInt()
            val belowBottom = (yBottom + 4.0f * px).toInt()
            var belowDark = 0; var belowTotal = 0
            for (cx in x0..x1) {
                for (ry in belowTop until min(belowBottom, h)) {
                    belowTotal++; if (dark[ry * w + cx]) belowDark++
                }
            }
            if (belowTotal > 0 && belowDark.toFloat() / belowTotal > 0.35f) continue
        }
        if (x1 - x0 < minSpan) continue
        val yMid = (yTop + yBottom) / 2f
        segments.add(Triple(x0 * scale, x1 * scale, yMid * scale))
    }
    return segments
}

fun detectAnswerBlocksFromPaths(
    paths: CollectedPaths,
    words: List<Word>,
    page: Int,
    pageHeight: Float = 792f,
    rasterSegments: List<Triple<Float, Float, Float>> = emptyList(),
): Pair<List<AnswerLine>, List<AnswerBlock>> {
    val textBoxes = nonLineTextBoxes(words)
    // vector segments already filtered for white fills / card borders in the collector
    var merged = mergeSegments(paths.segments + textSegments(words))
    merged = filterUnderlinesAndHeaders(merged, textBoxes, pageHeight)
    if (rasterSegments.isNotEmpty()) {
        val filtered = filterUnderlinesAndHeaders(rasterSegments, textBoxes, pageHeight)
        val combined = merged.toMutableList()
        for ((x0, x1, y) in filtered) {
            val duplicate = combined.any { (vx0, vx1, vy) ->
                val overlap = min(x1, vx1) - max(x0, vx0)
                abs(y - vy) <= 2.5f && overlap > 0.45f * max(1f, min(x1 - x0, vx1 - vx0))
            }
            if (!duplicate) combined.add(Triple(x0, x1, y))
        }
        merged = combined.sortedWith(compareBy({ it.third }, { it.first }))
    }
    val initial = merged.map { (x0, x1, y) -> AnswerLine(page, x0, x1, y) }
    val blocks = groupAnswerBlocks(initial)
    val populated = blocks.flatMap { it.lines }
    return populated to blocks
}

fun nearestLine(lines: List<AnswerLine>, x: Float, y: Float, yTol: Float = 14f, xMargin: Float = 6f): AnswerLine? {
    var best: AnswerLine? = null
    var bestDy = Float.MAX_VALUE; var bestDx = Float.MAX_VALUE
    for (line in lines) {
        val dy = abs(line.y - y)
        if (dy > yTol) continue
        if (x < line.x0 - xMargin || x > line.x1 + xMargin) continue
        val dx = when {
            x < line.x0 -> line.x0 - x
            x > line.x1 -> x - line.x1
            else -> 0f
        }
        if (dy < bestDy || (dy == bestDy && dx < bestDx)) {
            best = line; bestDy = dy; bestDx = dx
        }
    }
    return best
}

fun adjacentLine(lines: List<AnswerLine>, line: AnswerLine, direction: Int): AnswerLine? {
    if (direction == 0 || lines.isEmpty()) return null
    val step = if (direction > 0) 1 else -1
    val candidates = if (line.blockId >= 0) {
        lines.filter { it.page == line.page && it.blockId == line.blockId }
    } else lines.filter { it.page == line.page }
    if (candidates.isEmpty()) return null
    val sorted = candidates.sortedWith(compareBy({ it.y }, { it.x0 }))
    val idx = sorted.indexOfFirst {
        it == line || (abs(it.y - line.y) < 0.5f && abs(it.x0 - line.x0) < 1f && abs(it.x1 - line.x1) < 1f)
    }
    if (idx >= 0) {
        val t = idx + step
        return if (t in sorted.indices) sorted[t] else null
    }
    return if (step > 0) {
        sorted.filter { it.y > line.y + 0.5f }.minByOrNull { it.y - line.y }
    } else {
        sorted.filter { it.y < line.y - 0.5f }.minByOrNull { line.y - it.y }
    }
}

/** PC snap_line: a click above the line (in the writing space) counts up to ~one pitch. */
fun snapLine(lines: List<AnswerLine>, x: Float, y: Float, xMargin: Float = 10f): AnswerLine? {
    var best: AnswerLine? = null
    var bestCost = Float.POSITIVE_INFINITY
    for (line in lines) {
        if (x < line.x0 - xMargin || x > line.x1 + xMargin) continue
        val pitch = line.pitch.takeIf { it > 0f } ?: DEFAULT_PITCH
        val cost: Float
        if (line.y >= y) {
            val distance = line.y - y
            if (distance > max(18f, min(40f, pitch * 1.05f))) continue
            cost = distance
        } else {
            val distance = y - line.y
            if (distance > 7f) continue
            cost = distance * 2.5f
        }
        if (cost < bestCost) { bestCost = cost; best = line }
    }
    return best
}
