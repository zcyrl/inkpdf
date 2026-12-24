package com.inkpdf.android.ui.dialogs

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.theme.InkTheme
import com.inkpdf.android.viewmodel.ColorPickerRequest
import com.inkpdf.android.viewmodel.DocumentState
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.viewmodel.Sheet
import org.json.JSONObject

private val MM = 72f / 25.4f
private val A4_MM = 210f to 297f
private val LETTER_MM = 215.9f to 279.4f

private val PATTERNS = listOf(
    "blank" to "Blank", "lined" to "Lined", "squared" to "Squared",
    "dotted" to "Dotted", "graph" to "Graph", "staff" to "Music staff",
)
private val PATTERN_SPACING = mapOf(
    "blank" to 8f, "lined" to 8f, "squared" to 5f, "dotted" to 5f, "graph" to 5f, "staff" to 12f,
)

/**
 * Insert blank pages — the desktop dialog becomes a phone bottom sheet:
 * same fields (position, count, size, orientation, custom mm, paper style,
 * spacing, margin, line colour, header/title/name-date) with a live preview,
 * single-column because phones are narrow.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun InsertPageSheet(
    vm: MainViewModel,
    doc: DocumentState,
    anchor: Int,
    position: String,
    onDismiss: () -> Unit,
) {
    val theme = vm.theme
    val defaults = vm.settings.insertPageDefaults
    var pos by remember { mutableStateOf(position) } // after | before | end
    var count by remember { mutableIntStateOf(defaults.optInt("count", 1).coerceIn(1, 20)) }
    var sizeKind by remember { mutableStateOf(defaults.optString("page_size", "match")) }
    var orientation by remember { mutableStateOf(defaults.optString("orientation", "portrait")) }
    var customW by remember { mutableFloatStateOf(defaults.optDouble("custom_width_mm", 210.0).toFloat()) }
    var customH by remember { mutableFloatStateOf(defaults.optDouble("custom_height_mm", 297.0).toFloat()) }
    var pattern by remember { mutableStateOf(defaults.optString("pattern", "lined")) }
    var spacing by remember { mutableFloatStateOf(defaults.optDouble("spacing_mm", PATTERN_SPACING[defaults.optString("pattern", "lined")]?.toDouble() ?: 8.0).toFloat()) }
    var margin by remember { mutableFloatStateOf(defaults.optDouble("margin_mm", 10.0).toFloat()) }
    var lineColorHex by remember { mutableStateOf(defaults.optString("color", "#8a8f98")) }
    var header by remember { mutableStateOf(defaults.optBoolean("header", false)) }
    var title by remember { mutableStateOf(defaults.optString("title", "")) }
    var nameDate by remember { mutableStateOf(defaults.optBoolean("name_date", false)) }

    val currentInfo = doc.pageInfos.getOrNull(anchor)
    fun pageMm(): Pair<Float, Float> {
        val (w, h) = when (sizeKind) {
            "match" -> if (currentInfo != null) (currentInfo.displayW / MM) to (currentInfo.displayH / MM) else A4_MM
            "a4" -> A4_MM
            "letter" -> LETTER_MM
            else -> customW to customH
        }
        return if (sizeKind != "custom" && orientation == "landscape") h to w else w to h
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = theme.panel,
        shape = RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp),
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .fillMaxHeight(0.92f)
                .imePadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 8.dp),
        ) {
            Text("Insert blank pages", style = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = theme.text))
            Text(
                "Add fresh paper to this document. The pages are inserted into the PDF and every change can be undone.",
                style = TextStyle(fontSize = 13.sp, color = theme.muted),
                modifier = Modifier.padding(vertical = 6.dp),
            )
            // live preview (desktop had it beside the form; phone puts it on top)
            val (pw, ph) = pageMm()
            PagePreviewCanvas(
                theme = theme,
                pageMm = pw to ph,
                pattern = pattern,
                spacingMm = spacing,
                marginMm = margin,
                colorHex = lineColorHex,
                header = header,
                titleText = title,
                nameDate = nameDate,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(200.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(theme.card)
                    .border(1.dp, theme.border, RoundedCornerShape(8.dp)),
            )
            Spacer(Modifier.height(10.dp))

            SheetFieldLabel("Position", theme)
            ChoiceChips(
                options = listOf(
                    "after" to "After page ${anchor + 1}",
                    "before" to "Before page ${anchor + 1}",
                    "end" to "At the end",
                ),
                selected = pos,
                theme = theme,
                onSelect = { pos = it },
            )
            Spacer(Modifier.height(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Pages", style = TextStyle(fontSize = 14.sp, color = theme.text), modifier = Modifier.weight(1f))
                Stepper(count, 1..20, theme) { count = it }
            }
            Spacer(Modifier.height(10.dp))
            SheetFieldLabel("Page size", theme)
            ChoiceChips(
                options = listOf(
                    "match" to "Match current page", "a4" to "A4", "letter" to "US Letter", "custom" to "Custom",
                ),
                selected = sizeKind,
                theme = theme,
                onSelect = { sizeKind = it },
            )
            if (sizeKind == "a4" || sizeKind == "letter") {
                Spacer(Modifier.height(8.dp))
                ChoiceChips(
                    options = listOf("portrait" to "Portrait", "landscape" to "Landscape"),
                    selected = orientation,
                    theme = theme,
                    onSelect = { orientation = it },
                )
            }
            if (sizeKind == "custom") {
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    NumberField(customW, "Width mm", theme, Modifier.weight(1f)) { customW = it }
                    NumberField(customH, "Height mm", theme, Modifier.weight(1f)) { customH = it }
                }
            }
            Spacer(Modifier.height(10.dp))
            SheetFieldLabel("Paper style", theme)
            ChoiceChips(
                options = PATTERNS,
                selected = pattern,
                theme = theme,
                onSelect = {
                    pattern = it
                    if (it !in listOf("blank", "graph")) {
                        spacing = PATTERN_SPACING[it] ?: 8f
                    }
                },
            )
            Spacer(Modifier.height(12.dp))
            LabeledSlider("Spacing", spacing, 2f..40f, "%.1f mm".format(spacing), theme) { spacing = it }
            LabeledSlider("Margin", margin, 0f..50f, "%.1f mm".format(margin), theme) { margin = it }
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Line colour", style = TextStyle(fontSize = 14.sp, color = theme.text), modifier = Modifier.weight(1f))
                Box(
                    Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(Color(android.graphics.Color.parseColor(lineColorHex)))
                        .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
                        .clickable {
                            vm.colorPicker = ColorPickerRequest("Grid line colour", lineColorHex) { hex ->
                                lineColorHex = hex
                            }
                        }
                        .padding(horizontal = 14.dp, vertical = 9.dp),
                ) {
                    Text(lineColorHex, style = TextStyle(fontSize = 13.sp, color = Color.White))
                }
            }
            Spacer(Modifier.height(8.dp))
            CheckRow("Add a header", header, theme) { header = it }
            if (header) {
                Spacer(Modifier.height(6.dp))
                androidx.compose.foundation.text.BasicTextField(
                    value = title,
                    onValueChange = { title = it },
                    textStyle = TextStyle(fontSize = 15.sp, color = theme.text),
                    singleLine = true,
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(theme.card)
                        .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
                        .padding(horizontal = 12.dp, vertical = 11.dp),
                    decorationBox = { inner ->
                        Box {
                            if (title.isEmpty()) Text("Optional title, e.g. Biology notes",
                                style = TextStyle(fontSize = 15.sp, color = theme.muted))
                            inner()
                        }
                    },
                )
                Spacer(Modifier.height(6.dp))
                CheckRow("Name / date line", nameDate, theme) { nameDate = it }
            }
            Spacer(Modifier.height(16.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                TextButtonTheme("Cancel", theme) { onDismiss() }
                Spacer(Modifier.width(14.dp))
                Box(
                    Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(theme.accent)
                        .clickable {
                            val (wMm, hMm) = pageMm()
                            val at = when (pos) {
                                "before" -> anchor
                                "after" -> anchor + 1
                                else -> doc.pageCount
                            }
                            val rgb = com.inkpdf.android.pdf.hexToRgb(lineColorHex) ?: Triple(138, 143, 152)
                            val grid = JSONObject().apply {
                                put("pattern", pattern)
                                put("spacing_mm", spacing.toDouble())
                                put("margin_mm", margin.toDouble())
                                put("color", org.json.JSONArray(listOf(rgb.first, rgb.second, rgb.third)))
                                put("line_width", 0.5)
                                put("header", header)
                                put("title", title.trim())
                                put("name_date", nameDate)
                            }
                            val defaultsOut = JSONObject().apply {
                                put("pattern", pattern); put("spacing_mm", spacing.toDouble())
                                put("margin_mm", margin.toDouble()); put("color", lineColorHex)
                                put("header", header); put("name_date", nameDate)
                                put("page_size", sizeKind); put("orientation", orientation)
                                put("custom_width_mm", customW.toDouble()); put("custom_height_mm", customH.toDouble())
                                put("title", title.trim()); put("count", count)
                            }
                            vm.insertBlankPages(doc, at, count, wMm * MM, hMm * MM, grid, defaultsOut)
                            onDismiss()
                        }
                        .padding(horizontal = 18.dp, vertical = 10.dp),
                ) {
                    Text("Insert $count page${if (count == 1) "" else "s"}",
                        style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = theme.accentText))
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

@Composable
private fun SheetFieldLabel(text: String, theme: InkTheme) {
    Text(text, style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.padding(bottom = 6.dp))
}

@Composable
private fun ChoiceChips(
    options: List<Pair<String, String>>,
    selected: String,
    theme: InkTheme,
    onSelect: (String) -> Unit,
) {
    Row(
        Modifier
            .fillMaxWidth()
            .horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        options.forEach { (value, label) ->
            val isSel = value == selected
            Box(
                Modifier
                    .clip(RoundedCornerShape(999.dp))
                    .background(if (isSel) theme.accentSoft else theme.card)
                    .border(1.dp, if (isSel) theme.accentSoftBorder else theme.borderStrong, RoundedCornerShape(999.dp))
                    .clickable { onSelect(value) }
                    .padding(horizontal = 13.dp, vertical = 8.dp),
            ) {
                Text(
                    label,
                    style = TextStyle(
                        fontSize = 13.sp,
                        color = if (isSel) theme.accent else theme.text,
                        fontWeight = if (isSel) FontWeight.SemiBold else FontWeight.Normal,
                    ),
                )
            }
        }
    }
}

@Composable
private fun Stepper(value: Int, range: IntRange, theme: InkTheme, onChange: (Int) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        StepButton("−", theme, enabled = value > range.first) { onChange((value - 1).coerceIn(range)) }
        Text(
            "$value",
            style = TextStyle(fontSize = 16.sp, color = theme.text),
            modifier = Modifier.width(44.dp),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
        StepButton("+", theme, enabled = value < range.last) { onChange((value + 1).coerceIn(range)) }
    }
}

@Composable
private fun StepButton(label: String, theme: InkTheme, enabled: Boolean, onClick: () -> Unit) {
    Box(
        Modifier
            .size(38.dp)
            .clip(CircleShape)
            .background(theme.card)
            .border(1.dp, theme.borderStrong, CircleShape)
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(label, style = TextStyle(fontSize = 18.sp, color = if (enabled) theme.text else theme.muted))
    }
}

@Composable
private fun NumberField(value: Float, label: String, theme: InkTheme, modifier: Modifier, onChange: (Float) -> Unit) {
    var text by remember(value) { mutableStateOf("%.1f".format(value)) }
    androidx.compose.foundation.text.BasicTextField(
        value = text,
        onValueChange = {
            text = it
            it.toFloatOrNull()?.let { v -> onChange(v.coerceIn(50f, 1000f)) }
        },
        singleLine = true,
        keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(
            keyboardType = androidx.compose.ui.text.input.KeyboardType.Decimal),
        textStyle = TextStyle(fontSize = 15.sp, color = theme.text),
        modifier = modifier
            .clip(RoundedCornerShape(8.dp))
            .background(theme.card)
            .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
            .padding(horizontal = 12.dp, vertical = 11.dp),
        decorationBox = { inner ->
            Box {
                if (text.isEmpty()) Text(label, style = TextStyle(fontSize = 15.sp, color = theme.muted))
                inner()
            }
        },
    )
}

@Composable
private fun LabeledSlider(
    label: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    valueLabel: String,
    theme: InkTheme,
    onChange: (Float) -> Unit,
) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(label, style = TextStyle(fontSize = 14.sp, color = theme.text), modifier = Modifier.width(72.dp))
        Slider(value = value, onValueChange = onChange, valueRange = range, modifier = Modifier.weight(1f))
        Text(valueLabel, style = TextStyle(fontSize = 13.sp, color = theme.text), modifier = Modifier.width(62.dp))
    }
}

@Composable
private fun CheckRow(label: String, checked: Boolean, theme: InkTheme, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.clickable { onChange(!checked) }.padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(checked = checked, onCheckedChange = onChange)
        Text(label, style = TextStyle(fontSize = 14.sp, color = theme.text))
    }
}

/** Live notebook-grid preview (port of the desktop PagePreview painter). */
@Composable
private fun PagePreviewCanvas(
    theme: InkTheme,
    pageMm: Pair<Float, Float>,
    pattern: String,
    spacingMm: Float,
    marginMm: Float,
    colorHex: String,
    header: Boolean,
    titleText: String,
    nameDate: Boolean,
    modifier: Modifier = Modifier,
) {
    Canvas(modifier) {
        val outerW = size.width - 16f; val outerH = size.height - 16f
        val (pwMm, phMm) = pageMm
        val scale = minOf(outerW / maxOf(1f, pwMm), outerH / maxOf(1f, phMm))
        val w = pwMm * scale; val h = phMm * scale
        val left0 = (size.width - w) / 2f; val top0 = (size.height - h) / 2f
        drawRect(Color.White, Offset(left0, top0), androidx.compose.ui.geometry.Size(w, h))
        drawRect(Color(0xFFC8C4BA), Offset(left0, top0), androidx.compose.ui.geometry.Size(w, h),
            style = androidx.compose.ui.graphics.drawscope.Stroke(width = 1.5f))
        val spacing = maxOf(2f, spacingMm) * scale
        val margin = maxOf(0f, marginMm) * scale
        val base = runCatching { Color(android.graphics.Color.parseColor(colorHex)) }.getOrDefault(Color(0xFF8A8F98))
        val left = left0 + margin; val right = left0 + w - margin
        var top = top0 + margin; val bottom = top0 + h - margin
        if (header) {
            var row = top
            if (titleText.isNotBlank()) {
                drawContext.canvas.nativeCanvas.apply {
                    val p = android.graphics.Paint().apply {
                        color = android.graphics.Color.rgb(48, 48, 56)
                        textSize = 12f * scale
                        isFakeBoldText = true
                        textAlign = android.graphics.Paint.Align.CENTER
                    }
                    drawText(titleText, (left + right) / 2f, row + 12f * scale, p)
                }
                row += 16f * scale
            }
            if (nameDate) {
                drawContext.canvas.nativeCanvas.apply {
                    val p = android.graphics.Paint().apply {
                        color = android.graphics.Color.rgb(108, 108, 114)
                        textSize = 8f * scale
                        textAlign = android.graphics.Paint.Align.LEFT
                    }
                    drawText("Name: ____________________    Date: ____________", left, row + 9f * scale, p)
                }
                row += 16f * scale
            }
            top = row + 3f
        }
        fun hline(y: Float) = drawLine(base.copy(alpha = 0.55f), Offset(left, y), Offset(right, y), strokeWidth = 1f)
        fun vline(x: Float) = drawLine(base.copy(alpha = 0.55f), Offset(x, top), Offset(x, bottom), strokeWidth = 1f)
        when (pattern) {
            "lined" -> { var y = top + spacing; while (y <= bottom) { hline(y); y += spacing } }
            "squared" -> {
                var y = top; while (y <= bottom) { hline(y); y += spacing }
                var x = left; while (x <= right) { vline(x); x += spacing }
            }
            "dotted" -> {
                var y = top
                while (y <= bottom) {
                    var x = left
                    while (x <= right) { drawCircle(base.copy(alpha = 0.75f), radius = 1.2f, center = Offset(x, y)); x += spacing }
                    y += spacing
                }
            }
            "graph" -> {
                val minor = base.copy(alpha = 0.3f)
                var x = left
                while (x <= right) { drawLine(minor, Offset(x, top), Offset(x, bottom), strokeWidth = 0.6f); x += spacing / 5f }
                var y = top
                while (y <= bottom) { drawLine(minor, Offset(left, y), Offset(right, y), strokeWidth = 0.6f); y += spacing / 5f }
                y = top; while (y <= bottom) { hline(y); y += spacing }
                x = left; while (x <= right) { vline(x); x += spacing }
            }
            "staff" -> {
                val lineGap = 2f * scale
                var y = top
                while (y + 4f * lineGap <= bottom) {
                    for (l in 0 until 5) hline(y + l * lineGap)
                    y += maxOf(spacing, 5f * lineGap)
                }
            }
            else -> Unit
        }
    }
}
