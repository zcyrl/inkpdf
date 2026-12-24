package com.inkpdf.android.editor

import android.content.Context
import com.inkpdf.android.analysis.AnswerBlock
import com.inkpdf.android.analysis.AnswerLine
import com.inkpdf.android.analysis.adjacentLine
import com.inkpdf.android.analysis.snapLine
import com.inkpdf.android.session.WriteLine
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * Direct-Write typing session — a faithful port of the desktop `tools/write.py`
 * layout model: one text buffer (with '\n' paragraph breaks), rows derived by
 * wrapping each paragraph across the clicked answer block's rules (or a free
 * pitch grid), caret as a global offset into the buffer.
 */
data class WriteRow(
    val text: String,
    val x: Float,
    val y: Float,          // baseline
    val size: Float,
    val start: Int,        // offset into session text
    val end: Int,
    val x1: Float,
    val pitch: Float,
)

class WriteSession(
    val page: Int,
    initialText: String,
    val pageWidth: Float,
    initialStyle: WritingStyle,
    val rewriteTargetId: String? = null,
    val existingBoxX0: Float? = null,
    val existingBoxX1: Float? = null,
) {
    var text: String = initialText
        private set
    var caret: Int = initialText.length
        private set
    var style: WritingStyle = initialStyle
    var active: Boolean = true

    // geometry of the run
    private var baseY: Float = 0f
    private var startX: Float = 24f
    private var pitch: Float = 22f
    private var blockLines: List<AnswerLine> = emptyList()
    private var baseLineIndex: Int = 0
    private var freeX0: Float = 24f
    private var freeX1: Float = 0f
    private var allLines: List<AnswerLine> = emptyList()
    private var allBlocks: List<AnswerBlock> = emptyList()

    var rows: List<WriteRow> = emptyList()
        private set

    // simple session undo (PC records per keystroke-op; phone: per edit action)
    private val undoStack = ArrayDeque<Pair<String, Int>>()
    private var selAnchor: Int? = null

    val boxX0: Float? get() = existingBoxX0 ?: if (blockLines.isNotEmpty()) blockLines.getOrNull(baseLineIndex)?.x0 else freeX0
    val boxX1: Float? get() = existingBoxX1 ?: if (blockLines.isNotEmpty()) blockLines.getOrNull(baseLineIndex)?.x1 else freeX1

    fun measure(context: Context, text: String, size: Float): Float =
        HandwritingFonts.measurePt(context, style.fontAsset, text, size, style.bold, style.italic)

    fun charWidth(context: Context, ch: Char, size: Float): Float =
        HandwritingFonts.measurePt(context, style.fontAsset, ch.toString(), size, style.bold, style.italic)

    /** Position a fresh run from a tap, exactly like WriteTool.mouse_press. */
    fun placeAtTap(
        context: Context,
        tapX: Float,
        tapY: Float,
        lines: List<AnswerLine>,
        blocks: List<AnswerBlock>,
        pageWidth: Float,
        linedPitch: Float? = null, // snap to inserted notebook rules when present
    ) {
        allLines = lines
        allBlocks = blocks
        val best = snapLine(lines, tapX, tapY) ?: run {
            var bestLine: AnswerLine? = null
            var bestDistance = 26f
            for (line in lines) {
                if (tapX < line.x0 - 40f || tapX > line.x1 + 40f) continue
                val d = abs(line.y - tapY)
                if (d < bestDistance) { bestDistance = d; bestLine = line }
            }
            bestLine
        }
        if (best != null) {
            baseY = best.y - 1.5f
            pitch = if (best.pitch > 0f) best.pitch else 22f
            blockLines = if (best.blockId >= 0) {
                lines.filter { it.page == best.page && it.blockId == best.blockId }.sortedBy { it.y }
            } else listOf(best)
            baseLineIndex = blockLines.indexOfFirst { it == best }.coerceAtLeast(0)
            startX = tapX.coerceIn(best.x0, best.x1)
            freeX0 = best.x0
            freeX1 = best.x1
        } else {
            baseY = tapY
            startX = max(24f, min(tapX, pageWidth - 24f))
            pitch = linedPitch ?: 22f
            blockLines = emptyList()
            baseLineIndex = 0
            freeX0 = 24f
            freeX1 = pageWidth - 24f
        }
        layout(context)
    }

    /** Re-open an existing write op for editing (keep its first-line geometry). */
    fun placeFromExisting(
        context: Context,
        firstLine: WriteLine,
        lines: List<AnswerLine>,
        blocks: List<AnswerBlock>,
        pageWidth: Float,
    ) {
        allLines = lines
        allBlocks = blocks
        baseY = firstLine.y
        startX = firstLine.x
        pitch = 22f
        blockLines = emptyList()
        freeX0 = existingBoxX0 ?: firstLine.x
        freeX1 = existingBoxX1 ?: pageWidth - 24f
        // try to refollow the rules under the old writing
        val best = snapLine(lines, firstLine.x, firstLine.y + 1.5f)
        if (best != null && abs(best.y - 1.5f - firstLine.y) < 4f) {
            blockLines = if (best.blockId >= 0) {
                lines.filter { it.page == best.page && it.blockId == best.blockId }.sortedBy { it.y }
            } else listOf(best)
            baseLineIndex = blockLines.indexOfFirst { it == best }.coerceAtLeast(0)
            pitch = if (best.pitch > 0f) best.pitch else 22f
            freeX0 = best.x0; freeX1 = best.x1
        }
        layout(context)
    }

    private fun lineGeom(lineNo: Int): Quint {
        return if (blockLines.isNotEmpty()) {
            val index = baseLineIndex + lineNo
            if (index in blockLines.indices) {
                val line = blockLines[index]
                Quint(line.y - 1.5f, line.x0, line.x1, if (line.pitch > 0f) line.pitch else pitch)
            } else {
                val last = blockLines.last()
                val extra = index - blockLines.size + 1
                Quint(last.y - 1.5f + pitch * style.lineSpacing * extra, last.x0, last.x1, pitch)
            }
        } else {
            val freePitch = max(pitch, style.sizePt * 1.35f) * style.lineSpacing
            Quint(baseY + freePitch * lineNo, if (lineNo == 0) startX else freeX0, freeX1, freePitch)
        }
    }

    private data class Quint(val y: Float, val x0: Float, val x1: Float, val pitch: Float)

    private fun alignedX(defaultX: Float, boxX0: Float, boxX1: Float, textWidth: Float): Float = when (style.align) {
        "center" -> boxX0 + max(0f, (boxX1 - boxX0 - textWidth) / 2f)
        "right" -> max(boxX0, boxX1 - textWidth)
        else -> defaultX
    }

    fun layout(context: Context) {
        val rows = mutableListOf<WriteRow>()
        if (text.isEmpty()) {
            val g = lineGeom(0)
            val boxX0 = if (blockLines.isNotEmpty()) (blockLines.getOrNull(baseLineIndex)?.x0 ?: freeX0) else freeX0
            val x = alignedX(startX, boxX0, g.x1, 0f)
            this.rows = listOf(WriteRow("", x, g.y, style.sizePt, 0, 0, g.x1, g.pitch))
            return
        }
        var lineNo = 0
        var pos = 0
        var first = true
        val size = style.sizePt
        while (true) {
            val eol = text.indexOf('\n', pos)
            val paraEnd = if (eol < 0) text.length else eol
            var segStart = pos
            if (segStart == paraEnd) {
                val g = lineGeom(lineNo)
                val defaultX = if (first) startX else g.x0
                val boxX0 = if (blockLines.isNotEmpty()) g.x0 else freeX0
                val x = alignedX(defaultX, boxX0, g.x1, 0f)
                rows.add(WriteRow("", x, g.y, size, pos, pos, g.x1, g.pitch))
                lineNo++; first = false
            }
            while (segStart < paraEnd) {
                val g = lineGeom(lineNo)
                val defaultX = if (first) startX else g.x0
                val boxX0 = if (blockLines.isNotEmpty()) g.x0 else freeX0
                val measureX = if (style.align != "left") boxX0 else defaultX
                val available = max(8f, g.x1 - measureX)
                var end = segStart
                var width = 0f
                var lastSpace = -1
                while (end < paraEnd) {
                    val cw = charWidth(context, text[end], size)
                    if (width + cw > available && end > segStart) break
                    width += cw
                    if (text[end] == ' ' || text[end] == '\t') lastSpace = end + 1
                    end++
                }
                val split = when {
                    end >= paraEnd -> paraEnd
                    lastSpace > segStart -> lastSpace
                    else -> end
                }.let { if (it <= segStart) min(paraEnd, segStart + 1) else it }
                val segment = text.substring(segStart, split)
                val leading = segment.length - segment.trimStart(' ').length
                val visible = segment.substring(leading)
                val visW = if (style.align != "left") measure(context, visible, size) else 0f
                val x = alignedX(defaultX, boxX0, g.x1, visW)
                rows.add(WriteRow(visible, x, g.y, size, segStart + leading, split, g.x1, g.pitch))
                segStart = split
                lineNo++; first = false
            }
            if (eol < 0) break
            pos = eol + 1
        }
        this.rows = rows
    }

    fun caretRowIndex(): Int {
        if (rows.isEmpty()) return 0
        val pos = caret.coerceIn(0, text.length)
        var chosen = 0
        rows.forEachIndexed { i, row ->
            if (pos in row.start..row.end) {
                chosen = i
                if (pos < row.end) return i
            }
        }
        return chosen
    }

    fun caretXY(context: Context): Triple<Float, Float, Float> {
        val row = rows.getOrNull(caretRowIndex())
            ?: return Triple(startX, baseY - style.sizePt, baseY)
        val col = (caret - row.start).coerceIn(0, row.text.length)
        val x = row.x + measure(context, row.text.substring(0, col), row.size)
        return Triple(x, row.y - row.size * 0.9f, row.y + row.size * 0.25f)
    }

    fun caretRow(): WriteRow? = rows.getOrNull(caretRowIndex())

    // -- editing operations -------------------------------------------------------
    private fun recordUndo() {
        if (undoStack.size > 200) undoStack.removeFirst()
        undoStack.addLast(text to caret)
    }

    fun undoEdit(): Boolean {
        if (undoStack.isEmpty()) return false
        val (t, c) = undoStack.removeLast()
        text = t; caret = c.coerceAtMost(t.length)
        return true
    }

    fun insert(context: Context, s: String) {
        if (s.isEmpty()) return
        recordUndo()
        deleteSelectionInternal()
        text = text.substring(0, caret) + s + text.substring(caret)
        caret += s.length
        selAnchor = null
        layout(context)
    }

    /** Apply an IME-driven diff (proxy field value changed): replace [from, caretEnd) with [inserted]. */
    fun applyImeDiff(context: Context, from: Int, toExclusive: Int, inserted: String) {
        val f = from.coerceIn(0, text.length)
        val t = toExclusive.coerceIn(f, text.length)
        recordUndo()
        text = text.substring(0, f) + inserted + text.substring(t)
        caret = f + inserted.length
        selAnchor = null
        layout(context)
    }

    private fun deleteSelectionInternal() {
        val a = selAnchor ?: return
        val lo = min(a, caret); val hi = max(a, caret)
        if (lo == hi) return
        text = text.substring(0, lo) + text.substring(hi)
        caret = lo
    }

    fun hasSelection(): Boolean {
        val a = selAnchor ?: return false
        return a != caret
    }

    fun setCaret(pos: Int) {
        caret = pos.coerceIn(0, text.length)
        selAnchor = null
    }

    fun setSelectionRange(from: Int, to: Int) {
        selAnchor = from.coerceIn(0, text.length)
        caret = to.coerceIn(0, text.length)
    }

    fun selectedBounds(): Pair<Int, Int>? {
        val a = selAnchor ?: return null
        if (a == caret) return null
        return minOf(a, caret) to maxOf(a, caret)
    }

    fun selectAll() { selAnchor = 0; caret = text.length }

    fun selectedText(): String {
        val a = selAnchor ?: return ""
        return text.substring(min(a, caret), max(a, caret))
    }

    fun deleteBefore(context: Context, word: Boolean = false) {
        if (hasSelection()) {
            recordUndo(); deleteSelectionInternal(); selAnchor = null; layout(context); return
        }
        if (caret <= 0) return
        recordUndo()
        val start = if (word) wordLeft(caret) else caret - 1
        text = text.substring(0, start) + text.substring(caret)
        caret = start
        layout(context)
    }

    fun deleteAfter(context: Context, word: Boolean = false) {
        if (hasSelection()) {
            recordUndo(); deleteSelectionInternal(); selAnchor = null; layout(context); return
        }
        if (caret >= text.length) return
        recordUndo()
        val end = if (word) wordRight(caret) else caret + 1
        text = text.substring(0, caret) + text.substring(end.coerceAtMost(text.length))
        layout(context)
    }

    fun moveLeft(context: Context, extend: Boolean = false) {
        if (!extend && hasSelection()) {
            caret = min(selAnchor!!, caret); selAnchor = null; return
        }
        if (!extend) selAnchor = null
        caret = (caret - 1).coerceAtLeast(0)
    }

    fun moveRight(context: Context, extend: Boolean = false) {
        if (!extend && hasSelection()) {
            caret = max(selAnchor!!, caret); selAnchor = null; return
        }
        if (!extend) selAnchor = null
        caret = (caret + 1).coerceAtMost(text.length)
    }

    fun moveHome() { caret = rows.getOrNull(caretRowIndex())?.start ?: 0 }
    fun moveEnd() { caret = rows.getOrNull(caretRowIndex())?.end ?: text.length }

    fun moveUp(context: Context) {
        val idx = caretRowIndex()
        if (idx <= 0) { moveHome(); return }
        val (cx, _, _) = caretXY(context)
        val target = rows[idx - 1]
        caret = columnAtX(context, target, cx)
    }

    fun moveDown(context: Context) {
        val idx = caretRowIndex()
        if (idx >= rows.lastIndex) { moveEnd(); return }
        val (cx, _, _) = caretXY(context)
        val target = rows[idx + 1]
        caret = columnAtX(context, target, cx)
    }

    private fun columnAtX(context: Context, row: WriteRow, x: Float): Int {
        var bestCol = 0
        var bestDist = Float.MAX_VALUE
        for (col in 0..row.text.length) {
            val px = row.x + measure(context, row.text.substring(0, col), row.size)
            val d = abs(px - x)
            if (d < bestDist) { bestDist = d; bestCol = col }
        }
        return row.start + bestCol
    }

    fun wordLeft(pos: Int): Int {
        var i = pos
        while (i > 0 && text[i - 1].isWhitespace()) i--
        while (i > 0 && !text[i - 1].isWhitespace()) i--
        return i
    }

    fun wordRight(pos: Int): Int {
        var i = pos
        while (i < text.length && !text[i].isWhitespace()) i++
        while (i < text.length && text[i].isWhitespace()) i++
        return i
    }

    /** Tab: jump to the first line of the next answer block (Shift+Tab: previous). */
    fun jumpBlock(context: Context, forward: Boolean, tapX: Float, tapY: Float) {
        if (allBlocks.isEmpty()) return
        val curY = rows.getOrNull(caretRowIndex())?.y ?: tapY
        val sortedBlocks = allBlocks.sortedWith(compareBy({ it.page }, { it.lines.firstOrNull()?.y ?: 0f }))
        val curIdx = sortedBlocks.indexOfFirst { b ->
            b.page == page && b.lines.any { abs(it.y - 1.5f - curY) < 6f }
        }
        val nextIdx = when {
            curIdx < 0 -> sortedBlocks.indexOfFirst { it.page == page && (it.lines.firstOrNull()?.y ?: 0f) > curY }
            forward -> curIdx + 1
            else -> curIdx - 1
        }
        if (nextIdx !in sortedBlocks.indices) return
        val block = sortedBlocks[nextIdx]
        val first = block.lines.minByOrNull { it.y } ?: return
        if (!text.endsWith("\n") && caret < text.length) text += "\n"
        if (caret < text.length && text[caret] != '\n') {
            // move caret to the end of the current paragraph, then to a new line
            text = text.substring(0, caret) + "\n" + text.substring(caret)
        } else if (caret >= text.length && text.isNotEmpty() && !text.endsWith("\n")) {
            text += "\n"
        }
        // re-anchor geometry onto the target block
        blockLines = block.lines.sortedBy { it.y }
        baseLineIndex = 0
        baseY = first.y - 1.5f
        pitch = if (block.pitch > 0f) block.pitch else pitch
        startX = first.x0
        freeX0 = first.x0; freeX1 = first.x1
        caret = text.length
        layout(context)
    }

    /** Enter shape used by the phone Done/next-line keys: next row in block. */
    fun nextLine(context: Context) = insert(context, "\n")

    private fun stripListPrefix(s: String): String =
        s.replace(Regex("^\\s*(•|\\d+\\.)\\s+"), "")

    fun applyListMode(mode: String) {
        val paras = text.split("\n")
        val stripped = paras.map { stripListPrefix(it) }
        val already = paras.indices.all { i ->
            if (mode == "bullet") paras[i].trimStart().startsWith("•") else Regex("^\\s*\\d+\\.").containsMatchIn(paras[i])
        }
        val out = stripped.mapIndexed { i, s ->
            if (already || s.isBlank()) s
            else if (mode == "bullet") "• $s" else "${i + 1}. $s"
        }
        recordUndo()
        text = out.joinToString("\n")
        caret = caret.coerceAtMost(text.length)
    }

    fun applyCase(mode: String) {
        recordUndo()
        text = when (mode) {
            "lower" -> text.lowercase()
            "upper" -> text.uppercase()
            "title" -> text.split(Regex("(?<=\\s)")).joinToString("") { w ->
                w.replaceFirstChar { it.titlecase() }
            }
            "toggle" -> text.map { if (it.isUpperCase()) it.lowercaseChar() else it.uppercaseChar() }.joinToString("")
            "sentence" -> {
                var capNext = true
                text.map { ch ->
                    when {
                        capNext && ch.isLetter() -> { capNext = false; ch.uppercaseChar() }
                        ch in ".!?ى" -> { capNext = true; ch }
                        ch == '\n' -> { capNext = true; ch }
                        else -> { if (!ch.isWhitespace()) capNext = false; ch }
                    }
                }.joinToString("")
            }
            else -> text
        }
        caret = caret.coerceAtMost(text.length)
    }

    fun commitLines(context: Context): List<WriteLine> {
        layout(context)
        return rows.filter { it.text.isNotBlank() || it.text.isNotEmpty() }
            .filter { it.text.isNotEmpty() }
            .map { WriteLine(it.text, it.x, it.y, it.size) }
    }

    fun sourceText(): String = text

    fun nextBlockLineAfterCaret(): AnswerLine? {
        val row = rows.getOrNull(caretRowIndex()) ?: return null
        val cur = blockLines.getOrNull(baseLineIndex + caretRowIndex()) ?: return null
        return adjacentLine(allLines, cur, 1)
    }
}
