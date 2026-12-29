package com.inkpdf.android

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.random.Random

class PageLayoutTest {
    private val a4 = floatArrayOf(595f, 842f)
    private val wide = floatArrayOf(842f, 595f)

    @Test fun rowsMatchTheDesktopModes() {
        assertEquals(listOf(listOf(0), listOf(1), listOf(2)), rowsOf(3, "continuous"))
        assertEquals(listOf(listOf(0, 1), listOf(2)), rowsOf(3, "two"))
        assertEquals(listOf(listOf(0), listOf(1, 2), listOf(3)), rowsOf(4, "book"))
        assertEquals(emptyList<List<Int>>(), rowsOf(0, "book"))
    }

    @Test fun narrowPagesAreCentredAndSingleShowsOnePage() {
        val scene = arrange(listOf(a4, wide), "continuous", 0, 1f, 10f, 8f, 0)
        assertEquals(858f, scene.stripWidth, 0.01f)
        assertEquals(132f, scene.boxes[0]!!.x, 1f)
        assertEquals(8f + 842f + 10f, scene.boxes[1]!!.y, 1f)
        val single = arrange(listOf(a4, wide), "single", 1, 1f, 10f, 8f, 0)
        assertNull(single.boxes[0])
        assertEquals(1, single.pageAt(20f, 20f))
        assertEquals(1, single.nearest(5000f, 5000f))
    }

    @Test fun rotationGoesThereAndBack() {
        for (rotation in listOf(0, 90, 180, 270)) {
            val scene = arrange(listOf(a4, a4), "continuous", 0, 2f, 10f, 8f, rotation)
            for ((x, y) in listOf(0f to 0f, 100f to 900f, scene.stripWidth to scene.stripHeight)) {
                val shown = scene.toView(x, y)
                assertTrue(shown[0] in 0f..scene.width && shown[1] in 0f..scene.height)
                assertArrayEquals(floatArrayOf(x, y), scene.toStrip(shown[0], shown[1]), 0.01f)
            }
        }
    }

    @Test fun fittedPagesFillTheRoom() {
        for (rotation in listOf(0, 90)) for (mode in listOf("continuous", "two")) {
            val zoom = fitZoom(a4, mode, "width", rotation, 2.5f, 1000f, 2000f, 10f, 8f)
            val scene = arrange(listOf(a4, a4), mode, 0, zoom * 2.5f, 10f, 8f, rotation)
            if (rotation == 0) assertEquals(1000f, scene.width, 1f)
            val page = fitZoom(a4, mode, "page", rotation, 2.5f, 1000f, 700f, 10f, 8f)
            assertTrue(page <= fitZoom(a4, mode, "width", rotation, 2.5f, 1000f, 700f, 10f, 8f))
        }
    }

    @Test fun scrollingStaysInBounds() {
        assertEquals(-50f, boundScroll(-400f, 5000f, 1000f, 50f, 30f), 0f)
        assertEquals(4030f, boundScroll(9999f, 5000f, 1000f, 50f, 30f), 0f)
        assertEquals(-(50f + 410f), boundScroll(0f, 100f, 1000f, 50f, 30f), 0f)
    }

    private fun apply(old: String, change: TextChange) =
        old.substring(0, change.start) + change.text + old.substring(change.end)

    @Test fun changesEndAtTheCaret() {
        val typed = textChange("aab", "aaab", 2)!!
        assertEquals(1, typed.start)
        assertEquals("a", typed.text)
        val removed = textChange("aaab", "aab", 2)!!
        assertEquals(2 to 3, removed.start to removed.end)
        val corrected = textChange("teh cat", "the cat", 3)!!
        assertEquals("the cat", apply("teh cat", corrected))
        assertNull(textChange("same", "same", 2))
    }

    @Test fun anyChangeIsReproducedWithoutSplittingEmoji() {
        val letters = listOf("a", "b", " ", "\uD83D\uDE42", "\uD83D\uDE00", "é")
        val random = Random(7)
        repeat(3000) {
            val old = List(random.nextInt(8)) { letters.random(random) }.joinToString("")
            val new = List(random.nextInt(8)) { letters.random(random) }.joinToString("")
            val change = textChange(old, new, random.nextInt(new.length + 1)) ?: return@repeat
            assertEquals(new, apply(old, change))
            for (at in listOf(change.start, change.end)) {
                assertTrue(at == 0 || at == old.length || !old[at].isLowSurrogate())
            }
        }
    }
}
