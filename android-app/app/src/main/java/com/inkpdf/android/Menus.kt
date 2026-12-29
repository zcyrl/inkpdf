package com.inkpdf.android

import java.io.File
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import org.json.JSONArray

/** One line of a menu. Without a title it is a separator. */
class Entry(val title: String, val keys: List<String> = emptyList(), val checked: Boolean? = null,
            val enabled: Boolean = true, val children: List<Entry>? = null, val icon: String? = null,
            val action: (() -> Unit)? = null)

private val LINE = Entry("")

private fun menu(title: String, vararg children: Entry) = Entry(title, children = children.toList())

/** Every entry that does something, with the menu it is in. */
fun leaves(entries: List<Entry>, group: String = ""): List<Pair<Entry, String>> = entries.flatMap { entry ->
    if (entry.children != null) leaves(entry.children, group.ifEmpty { entry.title })
    else if (entry.action != null) listOf(entry to group) else emptyList()
}

/** The desktop's menu (``MainWindow._build_menus``), entry by entry. */
fun appMenu(app: InkApp): List<Entry> {
    val status = app.status
    fun run(title: String, name: String, vararg keys: String, value: Any? = null, checked: Boolean? = null) =
        Entry(title, keys.toList(), checked) { app.command(name, value) }

    fun mode(title: String, id: String) = run(title, "mode", value = id, checked = status.optString("mode") == id)
    fun colors(title: String, id: String, vararg keys: String) =
        run(title, "colors", *keys, value = id, checked = status.optString("colors", "normal") == id)

    val recent = app.recent().map { path -> Entry(File(path).name) { app.openRecent(path) } }
    val tab = app.tabs.find { it.id == app.current }
    return listOf(
        menu("File",
            Entry("Open…", listOf("Ctrl+O")) { app.host?.pickPdf() },
            Entry("Open recent", children = recent.ifEmpty { listOf(Entry("No recent files", enabled = false)) }),
            LINE,
            run("Save", "save", "Ctrl+S"),
            run("Save a copy…", "save_copy", "Ctrl+Shift+S"),
            run("Export flattened PDF…", "save_copy", "Ctrl+Shift+E"),
            run("Export pages as PNG…", "export_png"),
            run("Export answers only…", "export_answers"),
            run("Print…", "print", "Ctrl+P"),
            LINE,
            run("Document properties…", "properties"),
            LINE,
            Entry("Close tab", listOf("Ctrl+W"), enabled = tab != null) { tab?.let(app::close) },
            Entry("Next tab", listOf("Ctrl+Tab"), enabled = app.tabs.size > 1) { app.step(1) },
            Entry("Previous tab", listOf("Ctrl+Shift+Tab"), enabled = app.tabs.size > 1) { app.step(-1) },
            Entry("Quit", listOf("Ctrl+Q")) { app.host?.leave() }),
        menu("Edit",
            run("Undo", "undo", "Ctrl+Z"),
            run("Redo", "redo", "Ctrl+Shift+Z", "Ctrl+Y"),
            LINE,
            run("Copy", "copy", "Ctrl+C"),
            run("Select all text", "select_all", "Ctrl+A"),
            run("Find…", "find", "Ctrl+F")),
        menu("Page",
            run("Insert blank page…", "insert_page", "Ctrl+Shift+N"),
            run("Delete current page…", "delete_page")),
        menu("View",
            mode("Continuous", "continuous"),
            mode("Single page", "single"),
            mode("Two pages", "two"),
            mode("Book view", "book"),
            LINE,
            Entry("Zoom in", listOf("Ctrl+=")) { app.doc(app.current)?.view?.zoomBy(1.2f) },
            Entry("Zoom out", listOf("Ctrl+-")) { app.doc(app.current)?.view?.zoomBy(1 / 1.2f) },
            run("Actual size", "zoom", "Ctrl+0", value = 1),
            run("Fit width", "fit", "Ctrl+1", value = "width", checked = status.text("fit") == "width"),
            run("Fit page", "fit", "Ctrl+2", value = "page", checked = status.text("fit") == "page"),
            run("Rotate view clockwise", "rotate", "Ctrl+Shift+R"),
            run("Reset view rotation", "rotate", value = 0),
            LINE,
            colors("Normal colors", "normal"),
            colors("Invert page colors", "invert", "Ctrl+Shift+I"),
            colors("Sepia / paper", "sepia"),
            LINE,
            Entry("Sidebar", listOf("F9"), app.panelOpen) { app.togglePanel() },
            Entry("Fullscreen", listOf("F11"), app.fullscreen) { app.fullscreen = !app.fullscreen },
            Entry("Presentation", listOf("F5"), app.presenting) { app.present(!app.presenting) },
            Entry("Reading ruler", checked = app.settings.optBoolean("reading_ruler")) {
                app.setting("reading_ruler", !app.settings.optBoolean("reading_ruler"))
            },
            run("Show detected answer lines", "debug", "Ctrl+Shift+L", "F12"),
            Entry("Theme", children = themeMenu(app))),
        Entry("Tools", children = toolEntries(app) + listOf(
            Entry("Shapes", children = shapeMenu(app)),
            LINE,
            run("Free text…", "tool", value = "freetext"),
            run("Quick stamp", "tool", value = "stamp"),
            LINE,
            Entry("Handwriting style…") { app.sheet = Sheet.InkStyle },
            run("Fill form fields…", "fill_forms"),
            run("OCR current page…", "ocr"),
            run("Show written answers", "answers", checked = status.optBoolean("answers", true)),
            run("Clear my answers…", "clear_answers"),
            run("Scan answer blocks", "scan_questions"),
            run("Exam timer…", "timer", "Ctrl+T"),
            run("Word count…", "word_count"),
            Entry("Open mark scheme side by side…", listOf("Ctrl+Shift+M")) { chooseSplit(app) },
            run("Snapshot region to clipboard", "snapshot"))),
        menu("Go",
            run("Back", "back", "Alt+Left"),
            run("Forward", "forward", "Alt+Right"),
            LINE,
            Entry("Previous page", listOf("Ctrl+Up")) { app.turn(-1) },
            Entry("Next page", listOf("Ctrl+Down")) { app.turn(1) },
            Entry("Go to page…", listOf("Ctrl+G")) { goToPage(app) }),
        menu("Help",
            Entry("Settings…") { app.sheet = Sheet.Settings },
            Entry("Command palette…", listOf("Ctrl+K", "Ctrl+Shift+P")) { app.sheet = Sheet.Palette },
            Entry("Keyboard shortcuts", listOf("F1")) { app.sheet = Sheet.Shortcuts },
            Entry("About InkPDF") {
                app.sheet = Sheet.Notice("About InkPDF", "A fast PDF reader with direct handwriting and " +
                    "style-matched text editing.\n\nThe Android edition runs the same code as the desktop app.")
            }),
    )
}

fun InkApp.step(by: Int) {
    val at = tabs.indexOfFirst { it.id == current }
    if (at >= 0) select(tabs[(at + by + tabs.size) % tabs.size])
}

fun InkApp.turn(by: Int) {
    val doc = doc(current) ?: return
    doc.view?.jump(doc.current + by)
}

fun goToPage(app: InkApp) {
    val pages = app.status.optInt("pages")
    if (pages < 1) return
    app.sheet = Sheet.Number("Go to page", "Page (1–$pages)", app.status.optInt("page") + 1.0,
        1.0..pages.toDouble(), 0) { app.command("goto", it.toInt() - 1) }
}

fun themeMenu(app: InkApp) = app.themes.map { theme ->
    Entry(theme.name, checked = theme.id == app.theme.id) { app.setting("theme", theme.id) }
}

private fun toolEntries(app: InkApp): List<Entry> {
    val tools = app.hello.optJSONArray("tools") ?: JSONArray()
    return List(tools.length()) { index ->
        val row = tools.getJSONArray(index)
        val name = row.getString(0)
        Entry(row.getString(1), listOf(row.getString(2)), app.tool == name, icon = row.getString(3)) {
            app.command("tool", name)
        }
    }
}

fun shapeMenu(app: InkApp) = listOf("Line" to "line", "Arrow" to "arrow", "Rectangle" to "rect",
    "Ellipse" to "ellipse").map { (title, name) ->
    Entry(title, checked = app.tool == name) { app.command("tool", name) }
}

fun highlightMenu(app: InkApp) = listOf("Yellow highlight" to "#ffe028", "Green highlight" to "#78eb78",
    "Pink highlight" to "#ff78be", "Blue highlight" to "#5ab4ff", "Orange highlight" to "#ffa03c")
    .map { (title, color) ->
        Entry(title, checked = app.settings.optString("highlight_color").equals(color, true), icon = color) {
            app.command("highlight_color", color)
        }
    } + LINE + listOf("Underline tool" to "underline", "Strikeout tool" to "strikeout", "Squiggly tool" to "squiggly")
    .map { (title, name) -> Entry(title, checked = app.tool == name) { app.command("tool", name) } }

fun penMenu(app: InkApp) = listOf("Black ink" to "#141418", "Cobalt blue" to "#1a3fb5",
    "Crimson red" to "#dc3232", "Forest green" to "#15803d").map { (title, color) ->
        Entry(title, checked = app.settings.optString("pen_color").equals(color, true), icon = color) {
            app.command("pen_color", color)
        }
    } + Entry("Custom pen color…") { app.command("pick_pen") } + LINE +
    listOf("Fine (1.0 pt)" to 1.0, "Normal (2.0 pt)" to 2.0, "Medium (3.5 pt)" to 3.5, "Bold (5.5 pt)" to 5.5)
        .map { (title, width) ->
            Entry(title, checked = app.settings.optDouble("pen_width") == width) { app.command("pen_width", width) }
        }

fun stampMenu(app: InkApp): List<Entry> {
    val stamps = app.hello.optJSONArray("stamps") ?: JSONArray()
    return List(stamps.length()) { index ->
        val row = stamps.getJSONArray(index)
        Entry(row.getString(0)) { app.command("stamp", row.getInt(1)) }
    }
}

fun shadingMenu(app: InkApp) = listOf("No background" to "", "Paper whiteout (mask underlying print)" to "#ffffff",
    "Soft yellow" to "#fff3a3", "Mint green" to "#d1fae5", "Sky blue" to "#dbeafe", "Rose pink" to "#fce7f3")
    .map { (title, color) ->
        Entry(title, checked = app.format.optString("highlight") == color, icon = color.ifEmpty { null }) {
            app.command("shading", color)
        }
    } + LINE + Entry("Custom shading color…") { app.command("pick_shading") }

fun alignMenu(app: InkApp) = listOf("left", "center", "right").map { mode ->
    Entry("Align ${mode.replaceFirstChar(Char::uppercase)}", checked = app.format.optString("align") == mode,
        icon = "align_$mode") { app.command("align", mode) }
}

fun spacingMenu(app: InkApp) = listOf(1.0 to "1×", 1.15 to "1.15×", 1.5 to "1.5×", 2.0 to "2×")
    .map { (value, label) ->
        Entry("$label spacing", checked = app.format.optDouble("line_spacing", 1.0) == value) {
            app.command("spacing", value)
        }
    }

fun caseMenu(app: InkApp) = listOf("Sentence case" to "sentence", "lowercase" to "lower", "UPPERCASE" to "upper",
    "Capitalize Each Word" to "title", "tOGGLE cASE" to "toggle").map { (title, mode) ->
    Entry(title) { app.command("case", mode) }
}

fun symbolMenu(app: InkApp): List<Entry> {
    fun insert(text: String) = Entry(text) { app.link.send("symbol", "text" to text) }
    val today = LocalDate.now()
    val dates = listOf("yyyy-MM-dd", "dd MMM yyyy", "dd/MM/yyyy").map {
        insert(today.format(DateTimeFormatter.ofPattern(it, Locale.ENGLISH)))
    }
    return listOf(Entry("Date", children = dates), LINE) + listOf(
        "Math & Science" to "± × ÷ ≈ ≠ ≤ ≥ ∞ √ ∑ ∫ Δ π Ω μ θ λ °",
        "Arrows & Logic" to "→ ← ↑ ↓ ↔ ⇒ ⇔ ∴ ∵",
        "Marks & Scripts" to "✓ ✗ ★ • — … ⁰ ¹ ² ³ ₀ ₁ ₂ ₃",
    ).map { (title, symbols) -> Entry(title, children = symbols.split(" ").map(::insert)) }
}

fun zoomMenu(app: InkApp) = listOf(50, 75, 100, 125, 150, 200, 300).map { percent ->
    Entry("$percent%") { app.command("zoom", percent / 100.0) }
} + LINE + Entry("Fit width") { app.command("fit", "width") } + Entry("Fit page") { app.command("fit", "page") }

/** The second document can be one that is open already, or a new one. */
fun chooseSplit(app: InkApp) {
    if (app.splitDoc != null) {
        app.splitDoc = null
        return
    }
    if (app.current == null) {
        app.flash = Flash("Open a document first")
        return
    }
    val others = app.tabs.filter { it.id != app.current && it.ready }
    if (others.isEmpty()) app.split(null) else {
        app.sheet = Sheet.Menu("Side by side with…", others.map { tab -> Entry(tab.title) { app.split(tab) } } +
            LINE + Entry("Open another PDF…") { app.split(null) })
    }
}
