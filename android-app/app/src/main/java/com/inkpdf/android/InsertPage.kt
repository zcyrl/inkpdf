package com.inkpdf.android

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.max
import kotlin.math.min
import org.json.JSONObject

/** Everything chosen in the "Insert blank pages" sheet; see inkipdf/page_dialog.py. */
data class PaperChoice(
    val anchor: Int, val pageCount: Int, val currentWidth: Double, val currentHeight: Double,
    val position: String, val count: Int, val size: String, val orientation: String,
    val customWidth: Double, val customHeight: Double, val pattern: String, val spacing: Double, val margin: Double,
    val color: String, val header: Boolean, val title: String, val nameDate: Boolean,
) {
    /** Width and height in millimetres. */
    fun paper(): Pair<Double, Double> {
        val (width, height) = when (size) {
            "match" -> return currentWidth / MM to currentHeight / MM
            "a4" -> 210.0 to 297.0
            "letter" -> 215.9 to 279.4
            else -> return customWidth to customHeight
        }
        return if (orientation == "landscape") height to width else width to height
    }

    /** The answer the engine expects, the same as ``InsertPageDialog.values``. */
    fun values(): Map<String, Any?> {
        val (width, height) = paper()
        val rgb = color.removePrefix("#").chunked(2).map { it.toInt(16) }
        return mapOf(
            "at" to when (position) { "before" -> anchor; "after" -> anchor + 1; else -> pageCount },
            "count" to count, "width" to width * MM, "height" to height * MM,
            "grid" to mapOf("pattern" to pattern, "spacing_mm" to spacing, "margin_mm" to margin, "color" to rgb,
                "line_width" to 0.5, "header" to header, "title" to title.trim(), "name_date" to nameDate),
            "defaults" to mapOf("count" to count, "pattern" to pattern, "spacing_mm" to spacing, "margin_mm" to margin,
                "color" to color, "header" to header, "name_date" to nameDate, "page_size" to size,
                "orientation" to orientation, "custom_width_mm" to customWidth, "custom_height_mm" to customHeight,
                "title" to title.trim()))
    }

    companion object {
        const val MM = 72.0 / 25.4
        val PATTERNS = listOf("Blank" to "blank", "Lined" to "lined", "Squared" to "squared", "Dotted" to "dotted",
            "Graph" to "graph", "Music staff" to "staff")
        val SPACING = mapOf("blank" to 8.0, "lined" to 8.0, "squared" to 5.0, "dotted" to 5.0, "graph" to 5.0,
            "staff" to 12.0)

        fun from(ask: JSONObject): PaperChoice {
            val old = ask.optJSONObject("defaults") ?: JSONObject()
            val size = ask.getJSONArray("current_size")
            val pattern = old.optString("pattern", "lined")
            return PaperChoice(ask.getInt("anchor"), ask.getInt("page_count"), size.getDouble(0), size.getDouble(1),
                ask.optString("position", "after"), old.optInt("count", 1).coerceIn(1, 20),
                old.optString("page_size", "match"), old.optString("orientation", "portrait"),
                old.optDouble("custom_width_mm", 210.0), old.optDouble("custom_height_mm", 297.0), pattern,
                old.optDouble("spacing_mm", SPACING[pattern] ?: 8.0), old.optDouble("margin_mm", 10.0),
                old.optString("color", "#8a8f98"), old.optBoolean("header"), old.optString("title"),
                old.optBoolean("name_date"))
        }
    }
}

@Composable
fun InsertPageSheet(ask: JSONObject, cancel: () -> Unit, done: (Any?) -> Unit) {
    var paper by remember(ask) { mutableStateOf(PaperChoice.from(ask)) }
    var picking by remember { mutableStateOf(false) }
    if (picking) {
        ColorSheet("Grid line colour", paper.color, { picking = false }) {
            paper = paper.copy(color = it)
            picking = false
        }
        return
    }
    SheetFrame(cancel, keep = true) {
        Words("Add fresh paper to this document", Modifier.padding(4.dp), size = 16.sp, weight = FontWeight.SemiBold)
        Preview(paper)
        FormRow("Position") {
            Choice(listOf("After page ${paper.anchor + 1}" to "after", "Before page ${paper.anchor + 1}" to "before",
                "At the end of the document" to "end"), paper.position) { paper = paper.copy(position = it) }
        }
        FormRow("Number of pages") {
            Stepper("${paper.count}", less = { paper = paper.copy(count = max(1, paper.count - 1)) },
                more = { paper = paper.copy(count = min(20, paper.count + 1)) })
        }
        FormRow("Page size") {
            Choice(listOf("Match current page" to "match", "A4" to "a4", "US Letter" to "letter",
                "Custom size" to "custom"), paper.size) { paper = paper.copy(size = it) }
        }
        if (paper.size == "a4" || paper.size == "letter") FormRow("Orientation") {
            Choice(listOf("Portrait" to "portrait", "Landscape" to "landscape"), paper.orientation) {
                paper = paper.copy(orientation = it)
            }
        }
        if (paper.size == "custom") {
            FormRow("Width") { Millimetres(paper.customWidth, 50.0..1000.0, 5.0) { paper = paper.copy(customWidth = it) } }
            FormRow("Height") { Millimetres(paper.customHeight, 50.0..1000.0, 5.0) { paper = paper.copy(customHeight = it) } }
        }
        FormRow("Paper style") {
            Choice(PaperChoice.PATTERNS, paper.pattern) {
                val spacing = if (it == "blank" || it == "graph") paper.spacing else PaperChoice.SPACING.getValue(it)
                paper = paper.copy(pattern = it, spacing = spacing)
            }
        }
        FormRow("Spacing") { Millimetres(paper.spacing, 2.0..40.0, 0.5) { paper = paper.copy(spacing = it) } }
        FormRow("Margin") { Millimetres(paper.margin, 0.0..50.0, 1.0) { paper = paper.copy(margin = it) } }
        FormRow("Line colour") {
            Swatch(hex(paper.color), false, "Line colour", size = 32.dp) { picking = true }
            Words(paper.color)
        }
        Tick("Add a header", paper.header) { paper = paper.copy(header = it) }
        if (paper.header) {
            Field(paper.title, { paper = paper.copy(title = it) }, Modifier.fillMaxWidth(),
                "Optional title, e.g. Biology notes")
            Tick("Name / date line", paper.nameDate) { paper = paper.copy(nameDate = it) }
        }
        Row(Modifier.fillMaxWidth().padding(top = 14.dp), Arrangement.spacedBy(8.dp, Alignment.End)) {
            PushButton("Cancel", click = cancel)
            PushButton("OK", main = true) { done(paper.values()) }
        }
    }
}

@Composable
private fun Millimetres(value: Double, range: ClosedRange<Double>, step: Double, change: (Double) -> Unit) =
    Stepper("${points(value)} mm", less = { change((value - step).coerceIn(range)) },
        more = { change((value + step).coerceIn(range)) })

/** The page as it will look, drawn like the desktop's preview. */
@Composable
private fun Preview(paper: PaperChoice) = Canvas(Modifier.fillMaxWidth().height(190.dp).padding(6.dp)) {
    val (wide, high) = paper.paper()
    val scale = min(size.width / wide, size.height / high).toFloat()
    val page = Size((wide * scale).toFloat(), (high * scale).toFloat())
    val corner = Offset((size.width - page.width) / 2, (size.height - page.height) / 2)
    drawRect(Color.White, corner, page)
    drawRect(Color(0xFFC8C4BA), corner, page, style = Stroke(1f))
    val gap = (max(2.0, paper.spacing) * scale).toFloat()
    val margin = (paper.margin * scale).toFloat()
    val left = corner.x + margin
    val right = corner.x + page.width - margin
    var top = corner.y + margin
    val bottom = corner.y + page.height - margin
    if (paper.header) {
        val pen = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
        if (paper.title.isNotBlank()) {
            pen.textSize = 9.sp.toPx()
            pen.isFakeBoldText = true
            pen.textAlign = android.graphics.Paint.Align.CENTER
            pen.color = 0xFF303038.toInt()
            drawContext.canvas.nativeCanvas.drawText(paper.title.trim(), (left + right) / 2, top + pen.textSize, pen)
            top += pen.textSize * 1.5f
        }
        if (paper.nameDate) {
            pen.textSize = 6.sp.toPx()
            pen.isFakeBoldText = false
            pen.textAlign = android.graphics.Paint.Align.LEFT
            pen.color = 0xFF6C6C72.toInt()
            drawContext.canvas.nativeCanvas.drawText("Name: ______________   Date: ________", left, top + pen.textSize, pen)
            top += pen.textSize * 1.8f
        }
    }
    val color = hex(paper.color).copy(alpha = 0.43f)
    when (paper.pattern) {
        "lined" -> rows(left, right, top + gap, bottom, gap, color)
        "squared" -> grid(left, right, top, bottom, gap, color)
        "graph" -> {
            grid(left, right, top, bottom, gap / 5, color.copy(alpha = 0.27f))
            grid(left, right, top, bottom, gap, color)
        }
        "dotted" -> steps(top, bottom, gap) { y ->
            steps(left, right, gap) { x -> drawCircle(color.copy(alpha = 0.75f), 1.2f * density / 2, Offset(x, y)) }
        }
        "staff" -> {
            val line = 2f * scale
            steps(top, bottom - 4 * line, max(gap, 5 * line)) { y -> rows(left, right, y, y + 4.1f * line, line, color) }
        }
    }
}

private inline fun steps(from: Float, to: Float, by: Float, action: (Float) -> Unit) {
    if (by < 0.5f) return
    var at = from
    while (at <= to) {
        action(at)
        at += by
    }
}

private fun DrawScope.rows(left: Float, right: Float, top: Float, bottom: Float, gap: Float, color: Color) =
    steps(top, bottom, gap) { y -> drawLine(color, Offset(left, y), Offset(right, y), 0.8f * density / 2) }

private fun DrawScope.grid(left: Float, right: Float, top: Float, bottom: Float, gap: Float, color: Color) {
    rows(left, right, top, bottom, gap, color)
    steps(left, right, gap) { x -> drawLine(color, Offset(x, top), Offset(x, bottom), 0.8f * density / 2) }
}
