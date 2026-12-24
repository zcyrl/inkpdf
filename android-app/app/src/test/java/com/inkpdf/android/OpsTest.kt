package com.inkpdf.android

import com.inkpdf.android.analysis.AnswerLine
import com.inkpdf.android.analysis.groupAnswerBlocks
import com.inkpdf.android.analysis.mergeSegments
import com.inkpdf.android.analysis.nearestLine
import com.inkpdf.android.analysis.snapLine
import com.inkpdf.android.session.Operation
import com.inkpdf.android.session.UndoStack
import com.inkpdf.android.session.activeWriteOps
import com.inkpdf.android.session.currentPageMap
import com.inkpdf.android.session.effectiveOps
import com.inkpdf.android.session.pageDeleteOp
import com.inkpdf.android.session.pageInsertOp
import com.inkpdf.android.session.rewriteOp
import com.inkpdf.android.session.writeOp
import com.inkpdf.android.theme.THEMES
import com.inkpdf.android.theme.parseColor
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class OpsTest {

    @Test
    fun themeRegistryHasSixPcThemes() {
        assertEquals(
            listOf("light-mocha", "light", "dark-mocha", "dark", "nord", "sepia-paper"),
            THEMES.keys.toList(),
        )
        // Light Mocha accent is #9a6b2f on the desktop app
        val accent = THEMES.getValue("light-mocha").accent
        assertEquals(0x9A, (accent.red * 255).toInt())
        assertEquals(0x6B, (accent.green * 255).toInt())
        assertEquals(0x2F, (accent.blue * 255).toInt())
    }

    @Test
    fun rgbaParsingMatchesPc() {
        val c = parseColor("rgba(245, 242, 234, 212)")
        assertEquals(245, (c.red * 255).toInt())
        assertEquals(242, (c.green * 255).toInt())
        assertEquals(234, (c.blue * 255).toInt())
        assertEquals(212, (c.alpha * 255).toInt())
    }

    @Test
    fun writeOpRoundTripsJson() {
        val op = writeOp(
            page = 2,
            lines = listOf(com.inkpdf.android.session.WriteLine("hello", 40f, 100f, 14f)),
            fontfile = "Kalam-Regular.ttf",
            fontname = "Kalam",
            color = Triple(26, 63, 181),
        )
        val back = Operation.fromJson(op.toJson())
        assertEquals("write", back.kind)
        assertEquals(2, back.page)
        assertEquals("Kalam", back.str("fontname"))
        assertEquals(Triple(26, 63, 181), back.rgb("color"))
        assertEquals("hello", back.arr("lines")!!.getJSONObject(0).getString("text"))
    }

    @Test
    fun effectiveOpsDropsSupersededWrites() {
        val w1 = writeOp(0, listOf(com.inkpdf.android.session.WriteLine("a", 1f, 1f, 12f)), null, "Kalam", Triple(0, 0, 0))
        val rw = rewriteOp(w1.id, w1, listOf(com.inkpdf.android.session.WriteLine("b", 1f, 1f, 12f)))
        val eff = effectiveOps(listOf(w1, rw))
        assertEquals(1, eff.size)
        assertEquals(rw.id, eff[0].id)
        assertEquals(listOf(rw.id), activeWriteOps(listOf(w1, rw)).map { it.id })
    }

    @Test
    fun pageInsertDeleteShiftCurrentPageMap() {
        val w = writeOp(1, listOf(com.inkpdf.android.session.WriteLine("a", 1f, 1f, 12f)), null, "Kalam", Triple(0, 0, 0))
        val ins = pageInsertOp(1, 2, 595f, 842f, JSONObject())
        val map1 = currentPageMap(listOf(w, ins))
        assertEquals(3, map1[w.id])
        val del = pageDeleteOp(listOf(0))
        val map2 = currentPageMap(listOf(w, ins, del))
        assertEquals(2, map2[w.id])
    }

    @Test
    fun undoStackRedoes() {
        val stack = UndoStack()
        val op = writeOp(0, listOf(com.inkpdf.android.session.WriteLine("x", 1f, 1f, 12f)), null, "Kalam", Triple(0, 0, 0))
        stack.push(op)
        assertTrue(stack.canUndo)
        stack.undo()
        assertTrue(stack.canRedo)
        stack.redo()
        assertEquals(1, stack.ops.size)
    }

    @Test
    fun mergeSegmentsJoinsDottedRuns() {
        val segs = listOf(
            Triple(10f, 60f, 100f), Triple(63f, 120f, 100.3f), Triple(10f, 200f, 130f),
        )
        val merged = mergeSegments(segs)
        assertEquals(2, merged.size)
        assertEquals(10f, merged[0].first, 0.01f)
        assertEquals(120f, merged[0].second, 0.01f)
    }

    @Test
    fun blocksGroupByPitchAndSnap() {
        val lines = (0 until 4).map { AnswerLine(0, 72f, 520f, 200f + it * 24f) }
        val blocks = groupAnswerBlocks(lines)
        assertEquals(1, blocks.size)
        assertEquals(24f, blocks[0].pitch, 0.1f)
        // click above the second rule (writing space) snaps to it
        val snapped = snapLine(blocks[0].lines, 100f, 210f)
        assertEquals(224f, snapped?.y)
        val nearest = nearestLine(blocks[0].lines, 72f, 201f)
        assertEquals(200f, nearest?.y)
    }
}
