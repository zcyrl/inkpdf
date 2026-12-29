package com.inkpdf.android

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.io.File
import java.util.Locale
import kotlinx.coroutines.delay

/** One bar; what does not fit is reached by swiping it sideways. */
@Composable
private fun Bar(content: @Composable RowScope.() -> Unit) = Row(
    Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 6.dp, vertical = 2.dp),
    Arrangement.spacedBy(1.dp), Alignment.CenterVertically, content)

private fun InkApp.menu(title: String, entries: List<Entry>) {
    sheet = Sheet.Menu(title, entries)
}

/** The desktop's header: menu, quick actions, study tools, view. */
@Composable
fun Header(app: InkApp, wide: Boolean) = Bar {
    val open = app.status.optBoolean("open")
    BarButton("Menu", "menu") { app.menu("Menu", appMenu(app)) }
    BarButton("Sidebar", "sidebar", on = app.panelOpen, enabled = open) { app.togglePanel() }
    BarButton("Undo", "undo", enabled = app.status.optBoolean("undo")) { app.command("undo") }
    BarButton("Redo", "redo", enabled = app.status.optBoolean("redo")) { app.command("redo") }
    BarLine()
    BarButton("Open", "open") { app.host?.pickPdf() }
    BarButton("Save", "save", enabled = open) { app.command("save") }
    if (wide) ToolPill(app) else BarLine()
    BarButton("Find", "find", on = app.findOpen, enabled = open) {
        if (app.findOpen) app.closeFind() else app.command("find")
    }
    BarButton("Exam timer", "timer", on = app.timer.visible, enabled = open) { app.command("timer") }
    BarButton("Open the mark scheme side by side", "split", on = app.splitDoc != null, enabled = open) {
        chooseSplit(app)
    }
    val answers = app.status.optBoolean("answers", true)
    BarButton("Show or hide my written answers", if (answers) "eye" else "eye_off", on = answers, enabled = open) {
        app.command("answers")
    }
    BarButton("Command palette", "command") { app.sheet = Sheet.Palette }
    BarLine()
    BarButton("Colour theme", "theme") { app.menu("Theme", themeMenu(app)) }
    BarButton("Fullscreen", "fullscreen", on = app.fullscreen) { app.fullscreen = !app.fullscreen }
    BarButton("Settings", "settings") { app.sheet = Sheet.Settings }
}

/** The rounded group of tools. Tapping the active pen or marker again shows its options. */
@Composable
fun ToolPill(app: InkApp) {
    val ink = LocalInk.current
    val enabled = app.status.optBoolean("open")
    val shape = RoundedCornerShape(12.dp)
    Row(
        Modifier.padding(horizontal = 4.dp).clip(shape).background(ink.hover).border(1.dp, ink.glassEdge, shape)
            .padding(horizontal = 4.dp, vertical = 1.dp),
        Arrangement.spacedBy(1.dp), Alignment.CenterVertically,
    ) {
        for (name in listOf("scroll", "select", "highlight", "draw", "note", "write", "edit", "eyedropper", "eraser")) {
            val options = when (name) {
                "highlight" -> { { app.menu("Highlight", highlightMenu(app)) } }
                "draw" -> { { app.menu("Pen", penMenu(app)) } }
                else -> null
            }
            // Underline, strikeout and squiggly live behind the marker.
            val on = app.tool == name || name == "highlight" && app.tool in setOf("underline", "strikeout", "squiggly")
            BarButton(name.replaceFirstChar(Char::uppercase), name, on = on && enabled, enabled = enabled,
                width = 36.dp, more = options != null, hold = options) {
                if (on && options != null) options() else app.command("tool", name)
            }
        }
        BarLine()
        BarButton("Shapes", "shapes", on = enabled && app.tool in setOf("line", "arrow", "rect", "ellipse"),
            enabled = enabled, width = 36.dp) { app.menu("Shapes", shapeMenu(app)) }
        BarButton("Stamp", "stamp", on = enabled && app.tool == "stamp", enabled = enabled, width = 36.dp) {
            app.menu("Stamp", stampMenu(app))
        }
    }
}

@Composable
fun ToolBar(app: InkApp) = Bar { ToolPill(app) }

private val INKS = listOf("Blue" to "#1a3fb5", "Black" to "#111114", "Graphite" to "#55565c",
    "Red" to "#c81e1e", "Green" to "#15803d")

fun points(size: Double): String = String.format(Locale.ROOT, "%.1f", size)

fun askSize(app: InkApp) {
    app.sheet = Sheet.Number("Writing size", "Size (pt)", app.format.optDouble("size", 14.0), 6.0..72.0, 1) {
        app.command("size", it)
    }
}

/** Font, ink and paragraph controls; shown while Write or Edit is active. */
@Composable
fun FormatBar(app: InkApp) = Bar {
    val ink = LocalInk.current
    val format = app.format
    val font = app.fonts.find { File(it.second) == File(format.optString("font")) } ?: app.fonts.firstOrNull()
    Box(
        Modifier.clip(RoundedCornerShape(8.dp)).background(ink.card)
            .border(1.dp, ink.borderStrong, RoundedCornerShape(8.dp))
            .clickable { app.menu("Writing font", fontMenu(app)) }
            .widthIn(96.dp, 150.dp).padding(horizontal = 10.dp, vertical = 7.dp),
    ) {
        Words(font?.first ?: "Font", size = 16.sp, lines = 1,
            style = TextStyle(fontFamily = app.typefaces[font?.first]?.let(::FontFamily)))
    }
    BarButton("Smaller writing", text = "A−", width = 34.dp) { app.command("size_step", -1.0) }
    BarButton("Writing size", text = "${points(format.optDouble("size", 14.0))} pt") { askSize(app) }
    BarButton("Larger writing", text = "A+", width = 34.dp) { app.command("size_step", 1.0) }
    for (name in listOf("bold", "italic", "underline", "strikeout")) {
        BarButton(name.replaceFirstChar(Char::uppercase), name, on = format.optBoolean(name), width = 34.dp) {
            app.command(name)
        }
    }
    val color = format.optString("color", "#1a3fb5").lowercase()
    for ((name, value) in INKS) Swatch(hex(value), color == value, "$name ink") { app.command("ink", value) }
    val custom = INKS.none { it.second == color }
    Swatch(if (custom) hex(color) else ink.card, custom, "Custom ink colour", "+") { app.command("pick_ink") }
    BarButton("Text background", "highlight_fill", on = format.optString("highlight").isNotEmpty(), width = 34.dp) {
        app.menu("Text background", shadingMenu(app))
    }
    BarButton("Handwriting style", "ink", width = 34.dp) { app.sheet = Sheet.InkStyle }
    BarLine()
    BarButton("Alignment", "align_" + format.optString("align", "left"), width = 34.dp) {
        app.menu("Alignment", alignMenu(app))
    }
    BarButton("Line spacing", "line_spacing", width = 34.dp) { app.menu("Line spacing", spacingMenu(app)) }
    BarButton("Bulleted list", "bullet_list", width = 34.dp) { app.command("list", "bullet") }
    BarButton("Numbered list", "number_list", width = 34.dp) { app.command("list", "number") }
    BarButton("Change case", text = "Aa", width = 34.dp) { app.menu("Change case", caseMenu(app)) }
    BarButton("Clear formatting", "clear_format", width = 34.dp) { app.command("clear_format") }
    BarButton("Insert symbol or date", "symbol", width = 34.dp) { app.menu("Insert", symbolMenu(app)) }
}

fun fontMenu(app: InkApp) = app.fonts.map { (family, path) ->
    Entry(family, checked = File(path) == File(app.format.optString("font")), icon = "font") { app.command("font", path) }
}

@Composable
fun TabBar(app: InkApp) = Bar {
    val ink = LocalInk.current
    for (tab in app.tabs) {
        val on = tab.id == app.current
        val shape = CircleShape
        Row(
            Modifier.padding(horizontal = 3.dp, vertical = 2.dp).clip(shape)
                .background(if (on) ink.tabActive else ink.tabIdle)
                .border(1.dp, if (on) ink.accentSoftBorder else ink.border, shape)
                .clickable { app.select(tab) }.padding(start = 14.dp, end = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val title = if (tab.title.length > 24) tab.title.take(23) + "…" else tab.title
            Words(if (tab.dirty) "• $title" else title, color = if (on) ink.text else ink.muted, size = 13.sp,
                weight = if (on) FontWeight.SemiBold else FontWeight.Medium, lines = 1)
            Box(Modifier.size(32.dp).clip(CircleShape).clickable { app.close(tab) }
                .semantics { contentDescription = "Close ${tab.title}" }, contentAlignment = Alignment.Center) {
                Words("×", color = ink.muted, size = 18.sp)
            }
        }
    }
}

/** Status text, page and zoom. */
@Composable
fun StatusBar(app: InkApp) {
    val ink = LocalInk.current
    val status = app.status
    val open = status.optBoolean("open")
    val zoom = app.status.optString("text").let { Regex("(\\d+)%").find(it)?.value } ?: "100%"
    Row(Modifier.fillMaxWidth().padding(horizontal = 6.dp).height(38.dp), verticalAlignment = Alignment.CenterVertically) {
        val words = status.optString("counts")
        Words(when {
            !open -> "No document"
            words.isNotEmpty() -> words
            else -> "${status.optString("mode")}  ·  ${app.tool}"
        }, Modifier.weight(1f).padding(horizontal = 6.dp), ink.muted, 12.sp, lines = 1)
        BarButton("Previous page", text = "‹", enabled = open, width = 34.dp) { app.turn(-1) }
        BarButton("Go to page", text = if (open) "${status.optInt("page") + 1} / ${status.optInt("pages")}" else "– / –",
            enabled = open, width = 64.dp) { goToPage(app) }
        BarButton("Next page", text = "›", enabled = open, width = 34.dp) { app.turn(1) }
        BarButton("Zoom out", text = "−", enabled = open, width = 34.dp) { app.doc(app.current)?.view?.zoomBy(1 / 1.2f) }
        BarButton("Zoom", text = zoom, enabled = open, width = 52.dp) { app.menu("Zoom", zoomMenu(app)) }
        BarButton("Zoom in", text = "+", enabled = open, width = 34.dp) { app.doc(app.current)?.view?.zoomBy(1.2f) }
    }
}

@Composable
fun FindBar(app: InkApp) {
    val ink = LocalInk.current
    var case by remember { mutableStateOf(false) }
    var word by remember { mutableStateOf(false) }
    val focus = remember { FocusRequester() }
    val shape = RoundedCornerShape(14.dp)
    fun search() = app.link.send("find", "query" to app.findText, "case" to case, "word" to word)
    LaunchedEffect(Unit) { focus.requestFocus() }
    LaunchedEffect(app.findText, case, word) {
        delay(200)      // wait for a pause in typing, as on the desktop
        search()
    }
    Row(
        Modifier.padding(8.dp).widthIn(max = 560.dp).fillMaxWidth().clip(shape).background(ink.dialog)
            .border(1.dp, ink.borderStrong, shape).padding(horizontal = 6.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Field(app.findText, { app.findText = it }, Modifier.weight(1f).focusRequester(focus), "Search in document",
            options = KeyboardOptions(imeAction = ImeAction.Search),
            actions = KeyboardActions(onSearch = { app.link.send("find", "step" to 1) }))
        BarButton("Match case", text = "Aa", on = case, width = 34.dp) { case = !case }
        BarButton("Whole words only", text = "W", on = word, width = 32.dp) { word = !word }
        BarButton("Previous match", text = "‹", width = 30.dp) { app.link.send("find", "step" to -1) }
        BarButton("Next match", text = "›", width = 30.dp) { app.link.send("find", "step" to 1) }
        Words(app.findCount, Modifier.defaultMinSize(minWidth = 34.dp), ink.muted, 12.sp, lines = 1)
        BarButton("Close search", text = "×", width = 30.dp) { app.closeFind() }
    }
}

/** Selected text or a selected answer: the desktop's right-click menu, one tap away. */
@Composable
fun SelectionChip(app: InkApp, more: () -> Unit) {
    val ink = LocalInk.current
    val shape = RoundedCornerShape(12.dp)
    Row(Modifier.padding(8.dp).clip(shape).background(ink.dialog).border(1.dp, ink.borderStrong, shape),
        verticalAlignment = Alignment.CenterVertically) {
        if (app.answerSelected) {
            fun key(name: String) = app.link.send("key", "key" to name)
            BarButton("Edit", text = "Edit") { key("Return") }
            BarButton("Smaller", text = "A−") { key("BracketLeft") }
            BarButton("Larger", text = "A+") { key("BracketRight") }
            BarButton("Delete", text = "Delete") { key("Delete") }
        } else {
            BarButton("Copy", text = "Copy") { app.command("copy") }
            BarButton("Mark or edit the selection", text = "More…") { more() }
        }
        Spacer(Modifier.width(4.dp))
        BarButton("Clear the selection", text = "×") { app.link.send("key", "key" to "Escape") }
    }
}
