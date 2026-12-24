package com.inkpdf.android.ui.viewer

import com.inkpdf.android.pdf.PageInfo
import com.inkpdf.android.pdf.Pt
import com.inkpdf.android.tools.PageMode
import kotlin.math.max

/** One laid-out page in document coordinates (points, before pan/zoom). */
data class PageLayout(
    val page: Int,
    val x: Float, val y: Float,      // top-left in doc pt (rotated-display space)
    val w: Float, val h: Float,      // rotated display size in pt
    val info: PageInfo,
) {
    /** Rotated-display point -> unrotated display point (for op coordinates). */
    fun rotatedToDisplay(rx: Float, ry: Float, viewRotation: Int): Pt {
        val dw = info.displayW; val dh = info.displayH
        return when (viewRotation and 3) {
            1 -> Pt(ry, dh - rx)
            2 -> Pt(dw - rx, dh - ry)
            3 -> Pt(dw - ry, rx)
            else -> Pt(rx, ry)
        }
    }

    /** Unrotated display point -> rotated-display point. */
    fun displayToRotated(dx: Float, dy: Float, viewRotation: Int): Pt {
        val dw = info.displayW; val dh = info.displayH
        return when (viewRotation and 3) {
            1 -> Pt(dh - dy, dx)
            2 -> Pt(dw - dx, dh - dy)
            3 -> Pt(dy, dw - dx)
            else -> Pt(dx, dy)
        }
    }
}

object ViewerLayout {
    const val GAP_PT = 14f

    fun rotatedSize(info: PageInfo, viewRotation: Int): Pair<Float, Float> =
        if ((viewRotation and 1) == 1) info.displayH to info.displayW
        else info.displayW to info.displayH

    /** Pages in the current paging unit for SINGLE/TWO/BOOK modes. */
    fun pagingUnit(mode: PageMode, currentPage: Int, pageCount: Int): List<Int> {
        if (pageCount == 0) return emptyList()
        return when (mode) {
            PageMode.CONTINUOUS -> (0 until pageCount).toList()
            PageMode.SINGLE -> listOf(currentPage.coerceIn(0, pageCount - 1))
            PageMode.TWO -> {
                val start = (currentPage / 2) * 2
                listOf(start, start + 1).filter { it < pageCount }
            }
            PageMode.BOOK -> {
                if (currentPage <= 0) listOf(0)
                else {
                    val start = if (currentPage % 2 == 1) currentPage else currentPage - 1
                    listOf(start, start + 1).filter { it < pageCount }
                }
            }
        }
    }

    /**
     * Lay out [unit] pages in doc-pt space. Continuous: vertical stack centred
     * on the widest page. Paging modes: a horizontal row (1-2 pages).
     */
    fun layoutUnit(
        infos: List<PageInfo>,
        unit: List<Int>,
        mode: PageMode,
        viewRotation: Int,
        maxRotatedW: Float,
    ): List<PageLayout> {
        if (unit.isEmpty()) return emptyList()
        val out = mutableListOf<PageLayout>()
        if (mode == PageMode.CONTINUOUS) {
            var y = 0f
            // cumulative offsets need every preceding page: caller passes the
            // full range as unit; y accumulates in order.
            for (idx in unit) {
                val info = infos[idx]
                val (w, h) = rotatedSize(info, viewRotation)
                out.add(PageLayout(idx, (maxRotatedW - w) / 2f, y, w, h, info))
                y += h + GAP_PT
            }
        } else {
            val widths = unit.map { rotatedSize(infos[it], viewRotation).first }
            val totalW = widths.sum() + GAP_PT * (unit.size - 1)
            var x = -totalW / 2f // row centred on doc origin x=0
            unit.forEachIndexed { i, idx ->
                val info = infos[idx]
                val (w, h) = rotatedSize(info, viewRotation)
                out.add(PageLayout(idx, x, 0f, w, h, info))
                x += w + GAP_PT
            }
        }
        return out
    }

    fun maxRotatedWidth(infos: List<PageInfo>, viewRotation: Int): Float =
        infos.maxOfOrNull { rotatedSize(it, viewRotation).first } ?: 595f

    /** Total content height (pt) for continuous layout. */
    fun contentHeightPt(infos: List<PageInfo>, viewRotation: Int): Float {
        var y = 0f
        for (info in infos) {
            val (_, h) = rotatedSize(info, viewRotation)
            y += h + GAP_PT
        }
        return max(0f, y - GAP_PT)
    }
}
