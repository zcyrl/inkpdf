package com.inkpdf.android

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.io.File
import java.util.Locale
import org.json.JSONObject

/**
 * Everything that opens over the page comes up from the bottom, in reach of a
 * thumb. With ``keep`` a tap beside it does not throw away what was typed.
 */
@Composable
fun SheetFrame(close: () -> Unit, scroll: Boolean = true, keep: Boolean = false, content: @Composable ColumnScope.() -> Unit) {
    val ink = LocalInk.current
    val quiet = remember { MutableInteractionSource() }
    Box(
        Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.38f))
            .clickable(quiet, null) { if (!keep) close() }
            .statusBarsPadding(),
        contentAlignment = Alignment.BottomCenter,
    ) {
        BoxWithConstraints(contentAlignment = Alignment.BottomCenter) {
            val shape = RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp)
            Column(
                Modifier.widthIn(max = 600.dp).fillMaxWidth().heightIn(max = maxHeight * 0.92f).clip(shape)
                    .background(ink.dialog).border(1.dp, ink.borderStrong, shape)
                    .clickable(quiet, null) {}      // taps between the controls stay here
                    .windowInsetsPadding(WindowInsets.ime.union(WindowInsets.navigationBars))
                    .then(if (scroll) Modifier.verticalScroll(rememberScrollState()) else Modifier)
                    .padding(horizontal = 14.dp, vertical = 12.dp),
                content = content)
        }
    }
}

@Composable
private fun Title(text: String) = Words(text, Modifier.padding(4.dp, 2.dp, 4.dp, 10.dp), size = 16.sp,
    weight = FontWeight.SemiBold)

@Composable
private fun Buttons(yes: String, close: () -> Unit, enabled: Boolean = true, no: String = "Cancel", done: () -> Unit) =
    Row(Modifier.fillMaxWidth().padding(top = 14.dp), Arrangement.spacedBy(8.dp, Alignment.End)) {
        PushButton(no, click = close)
        PushButton(yes, main = true, enabled = enabled, click = done)
    }

// -- menus ----------------------------------------------------------------
@Composable
fun MenuSheet(title: String, entries: List<Entry>, close: () -> Unit, pick: (Entry) -> Unit) {
    val ink = LocalInk.current
    val path = remember(entries) { mutableStateListOf<Entry>() }
    val shown = path.lastOrNull()?.children ?: entries
    BackHandler(path.isNotEmpty()) { path.removeAt(path.lastIndex) }
    SheetFrame(close, scroll = false) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (path.isNotEmpty()) BarButton("Back", text = "‹") { path.removeAt(path.lastIndex) }
            Words(path.lastOrNull()?.title ?: title, Modifier.padding(8.dp, 6.dp), size = 16.sp,
                weight = FontWeight.SemiBold)
        }
        // Every level starts at its own top.
        LazyColumn(state = key(path.size) { rememberLazyListState() }) {
            items(shown) { entry ->
                if (entry.title.isEmpty()) {
                    Box(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 5.dp).height(1.dp)
                        .background(ink.border))
                } else Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).alpha(if (entry.enabled) 1f else 0.45f)
                        .background(if (entry.checked == true) ink.accentSoft else Color.Transparent)
                        .clickable(enabled = entry.enabled) {
                            if (entry.children != null) path.add(entry) else pick(entry)
                        }.padding(horizontal = 10.dp, vertical = 12.dp),
                    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
                ) {
                    val icon = entry.icon
                    when {
                        icon == null || icon == "font" -> {}
                        icon.startsWith("#") -> Box(Modifier.size(18.dp).clip(CircleShape).background(hex(icon))
                            .border(1.dp, ink.borderStrong, CircleShape))
                        else -> Icon(icon, size = 18.dp)
                    }
                    val face = if (icon == "font") LocalFaces.current[entry.title]?.let(::FontFamily) else null
                    Words(entry.title, Modifier.weight(1f), size = if (icon == "font") 19.sp else 15.sp,
                        style = TextStyle(fontFamily = face))
                    if (entry.checked == true) Words("✓", color = ink.accent, weight = FontWeight.Bold)
                    if (entry.children != null) Words("›", color = ink.muted, size = 18.sp)
                }
            }
        }
    }
}

val LocalFaces = androidx.compose.runtime.staticCompositionLocalOf<Map<String, android.graphics.Typeface>> { emptyMap() }

/** A context menu from the engine: entries are answered by their number. */
private fun entries(items: org.json.JSONArray, reply: (Int) -> Unit): List<Entry> = items.objects().map { item ->
    val inner = item.optJSONArray("items")
    when {
        item.optBoolean("separator") -> Entry("")
        inner != null -> Entry(item.getString("text"), children = entries(inner, reply))
        else -> Entry(item.getString("text"), checked = if (item.isNull("checked")) null else item.getBoolean("checked"),
            enabled = item.optBoolean("enabled", true)) { reply(item.getInt("id")) }
    }
}

// -- questions from the engine --------------------------------------------
@Composable
fun AskSheet(app: InkApp, ask: JSONObject) {
    val cancel = { app.reply(null) }
    when (ask.getString("kind")) {
        "menu" -> {
            val items = remember(ask) { entries(ask.getJSONArray("items"), app::reply) }
            MenuSheet("Actions", items, cancel) { it.action?.invoke() }
        }
        "confirm" -> SheetFrame(cancel) {
            Title(ask.getString("title"))
            Words(ask.getString("text"), Modifier.padding(horizontal = 4.dp))
            Buttons("Yes", { app.reply(false) }, no = "No") { app.reply(true) }
        }
        "text" -> TextSheet(ask, cancel, app::reply)
        "number" -> NumberSheet(ask.getString("title"), ask.getString("label"), ask.getDouble("value"),
            ask.getDouble("min")..ask.getDouble("max"), ask.optInt("decimals", 1), cancel, app::reply)
        "color" -> ColorSheet(ask.getString("title"), ask.getString("color"), cancel, app::reply)
        "form" -> FormSheet(ask, cancel, app::reply)
        "insert_page" -> InsertPageSheet(ask, cancel, app::reply)
    }
}

@Composable
private fun TextSheet(ask: JSONObject, cancel: () -> Unit, done: (String) -> Unit) = SheetFrame(cancel, keep = true) {
    var text by remember(ask) { mutableStateOf(ask.optString("text")) }
    val secret = ask.optBoolean("secret")
    val multi = ask.optBoolean("multiline")
    val focus = remember { FocusRequester() }
    LaunchedEffect(ask) { focus.requestFocus() }
    Title(ask.getString("title"))
    Words(ask.getString("label"), Modifier.padding(4.dp, 0.dp, 4.dp, 8.dp), LocalInk.current.muted)
    Field(text, { text = it }, Modifier.fillMaxWidth().focusRequester(focus), single = !multi,
        options = KeyboardOptions(keyboardType = if (secret) KeyboardType.Password else KeyboardType.Text,
            imeAction = if (multi) ImeAction.Default else ImeAction.Done),
        actions = KeyboardActions(onDone = { done(text) }),
        look = if (secret) PasswordVisualTransformation() else VisualTransformation.None)
    Buttons("OK", cancel) { done(text) }
}

@Composable
fun NumberSheet(title: String, label: String, value: Double, range: ClosedRange<Double>, decimals: Int,
                cancel: () -> Unit, done: (Double) -> Unit) = SheetFrame(cancel) {
    fun show(number: Double) = String.format(Locale.ROOT, "%.${decimals}f", number)
    var text by remember { mutableStateOf(show(value)) }
    val number = text.replace(',', '.').toDoubleOrNull()?.takeIf { it in range }
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    Title(title)
    Words(label, Modifier.padding(4.dp, 0.dp, 4.dp, 8.dp), LocalInk.current.muted)
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
        fun step(by: Int) { text = show(((number ?: value) + by).coerceIn(range)) }
        PushButton("−") { step(-1) }
        Field(text, { text = it }, Modifier.weight(1f).focusRequester(focus),
            options = KeyboardOptions(keyboardType = if (decimals > 0) KeyboardType.Decimal else KeyboardType.Number,
                imeAction = ImeAction.Done), actions = KeyboardActions(onDone = { number?.let(done) }))
        PushButton("+") { step(1) }
    }
    if (number == null) Words("Enter a number from ${show(range.start)} to ${show(range.endInclusive)}",
        Modifier.padding(4.dp, 8.dp), LocalInk.current.muted, 12.sp)
    Buttons("OK", cancel, enabled = number != null) { number?.let(done) }
}

@Composable
fun ColorSheet(title: String, start: String, cancel: () -> Unit, done: (String) -> Unit) = SheetFrame(cancel) {
    val ink = LocalInk.current
    val first = remember { FloatArray(3).also { android.graphics.Color.colorToHSV(parseColor(start) ?: 0, it) } }
    var hue by remember { mutableFloatStateOf(first[0]) }
    var strength by remember { mutableFloatStateOf(first[1]) }
    var light by remember { mutableFloatStateOf(first[2]) }
    val color = Color.hsv(hue.coerceIn(0f, 360f), strength, light)
    val code = "#%06x".format(color.toArgb() and 0xFFFFFF)
    var typed by remember { mutableStateOf<String?>(null) }
    fun take(value: Int) {
        val hsv = FloatArray(3).also { android.graphics.Color.colorToHSV(value, it) }
        hue = hsv[0]; strength = hsv[1]; light = hsv[2]
    }
    Title(title)
    val square = Modifier.fillMaxWidth().height(170.dp).clip(RoundedCornerShape(10.dp))
    fun at(spot: Offset, size: Size) {
        strength = (spot.x / size.width).coerceIn(0f, 1f)
        light = 1 - (spot.y / size.height).coerceIn(0f, 1f)
        typed = null
    }
    Canvas(square.pointerInput(Unit) { detectTapGestures { at(it, Size(size.width.toFloat(), size.height.toFloat())) } }
        .pointerInput(Unit) {
            detectDragGestures { change, _ ->
                change.consume()
                at(change.position, Size(size.width.toFloat(), size.height.toFloat()))
            }
        }) {
        drawRect(Brush.horizontalGradient(listOf(Color.White, Color.hsv(hue.coerceIn(0f, 360f), 1f, 1f))))
        drawRect(Brush.verticalGradient(listOf(Color.Transparent, Color.Black)))
        val spot = Offset(strength * size.width, (1 - light) * size.height)
        drawCircle(Color.Black, 9.dp.toPx(), spot, style = Stroke(3.dp.toPx()))
        drawCircle(Color.White, 9.dp.toPx(), spot, style = Stroke(1.5.dp.toPx()))
    }
    fun turn(x: Float, width: Int) {
        hue = (x / width).coerceIn(0f, 1f) * 360f
        typed = null
    }
    Canvas(Modifier.padding(vertical = 12.dp).fillMaxWidth().height(28.dp).clip(RoundedCornerShape(8.dp))
        .pointerInput(Unit) { detectTapGestures { turn(it.x, size.width) } }
        .pointerInput(Unit) { detectDragGestures { change, _ -> change.consume(); turn(change.position.x, size.width) } }) {
        // Between these seven the colours run in straight lines, so more would add nothing.
        drawRect(Brush.horizontalGradient(List(7) { Color.hsv(it * 60f % 360f, 1f, 1f) }))
        val x = hue / 360f * size.width
        drawRect(Color.White, Offset(x - 3.dp.toPx(), 0f), Size(6.dp.toPx(), size.height), style = Stroke(2.dp.toPx()))
    }
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
        Box(Modifier.size(42.dp).clip(RoundedCornerShape(8.dp)).background(color)
            .border(1.dp, ink.borderStrong, RoundedCornerShape(8.dp)))
        Field(typed ?: code, { text ->
            typed = text
            parseColor(if (text.startsWith("#")) text else "#$text")?.let(::take)
        }, Modifier.weight(1f))
        for (preset in listOf("#1a3fb5", "#111114", "#c81e1e", "#15803d", "#ffe028")) {
            Swatch(hex(preset), code == preset, preset) { typed = null; take(parseColor(preset)!!) }
        }
    }
    Buttons("OK", cancel) { done(code) }
}

@Composable
private fun FormSheet(ask: JSONObject, cancel: () -> Unit, done: (Any?) -> Unit) = SheetFrame(cancel, keep = true) {
    val fields = remember(ask) { ask.getJSONArray("fields").objects() }
    val values = remember(ask) {
        mutableStateMapOf<String, Any>().apply {
            for (field in fields) {
                val value = field.text("value").orEmpty()
                val choices = field.optJSONArray("choices")
                put(field.text("name") ?: "field", when (field.text("type")) {
                    "CheckBox", "RadioButton" -> value.isNotEmpty() && value.lowercase() !in setOf("off", "false", "0")
                    "ComboBox", "ListBox" -> value.ifEmpty { choices?.optString(0).orEmpty() }
                    else -> value
                })
            }
        }
    }
    Title("Fill form fields")
    if (fields.isEmpty()) Words("This page has no form fields.")
    for (field in fields) {
        val name = field.text("name") ?: "field"
        when (val value = values[name]) {
            is Boolean -> Tick(name, value) { values[name] = it }
            else -> {
                Words("$name  (${field.text("type") ?: "Text"})", Modifier.padding(4.dp, 8.dp, 4.dp, 4.dp),
                    LocalInk.current.muted, 13.sp)
                val choices = field.optJSONArray("choices")
                if (choices != null && choices.length() > 0) {
                    Choice(List(choices.length()) { choices.getString(it) to choices.getString(it) }, value.toString()) {
                        values[name] = it
                    }
                } else Field(value.toString(), { values[name] = it }, Modifier.fillMaxWidth())
            }
        }
    }
    Buttons("OK", cancel) { done(values.toMap()) }
}

// -- sheets of the app itself ---------------------------------------------
@Composable
fun AppSheet(app: InkApp, sheet: Sheet) {
    val close = { app.sheet = null }
    when (sheet) {
        is Sheet.Menu -> MenuSheet(sheet.title, sheet.entries, close) {
            close()
            it.action?.invoke()
        }
        is Sheet.Notice -> SheetFrame(close) {
            Title(sheet.title)
            Words(sheet.text, Modifier.padding(horizontal = 4.dp))
            Row(Modifier.fillMaxWidth().padding(top = 14.dp), Arrangement.End) {
                PushButton("OK", main = true, click = close)
            }
        }
        is Sheet.Number -> NumberSheet(sheet.title, sheet.label, sheet.value, sheet.range, sheet.decimals, close) {
            close()
            sheet.done(it)
        }
        Sheet.Palette -> PaletteSheet(app, close)
        Sheet.Settings -> SettingsSheet(app, close)
        Sheet.Shortcuts -> ShortcutSheet(app, close)
        Sheet.InkStyle -> InkSheet(app, close)
    }
}

/** How well a query fits, or null: whole words first, then letters in order. */
fun score(query: String, text: String): Double? {
    val wanted = query.trim().lowercase()
    val here = text.lowercase()
    if (wanted.isEmpty()) return 0.0
    val at = here.indexOf(wanted)
    if (at >= 0) return 100.0 - at + if (at == 0 || !here[at - 1].isLetterOrDigit()) 20 else 0
    var from = 0
    var gaps = 0
    for (letter in wanted) {
        val next = here.indexOf(letter, from)
        if (next < 0) return null
        gaps += next - from
        from = next + 1
    }
    return 40.0 - gaps
}

@Composable
private fun PaletteSheet(app: InkApp, close: () -> Unit) = SheetFrame(close, scroll = false) {
    val ink = LocalInk.current
    var query by remember { mutableStateOf("") }
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    val all = remember {
        leaves(appMenu(app)).filter { it.first.enabled }.distinctBy { it.first.title }
    }
    val pages = app.status.optInt("pages")
    val found = remember(query) {
        val page = query.trim().toIntOrNull()?.takeIf { pages > 0 }?.coerceIn(1, pages)
        val go = if (page == null) emptyList() else
            listOf(Entry("Go to page $page") { app.command("goto", page - 1) } to "Navigate")
        go + all.mapNotNull { row ->
            val title = score(query, row.first.title)?.plus(5)
            val group = score(query, "${row.first.title} ${row.second}")
            (title ?: group)?.let { row to it }
        }.sortedByDescending { it.second }.map { it.first }.take(60)
    }
    fun run(entry: Entry) {
        close()
        entry.action?.invoke()
    }
    Field(query, { query = it }, Modifier.fillMaxWidth().focusRequester(focus), "Type a command, a page number, or a file name…",
        options = KeyboardOptions(imeAction = ImeAction.Go),
        actions = KeyboardActions(onGo = { found.firstOrNull()?.let { run(it.first) } }))
    LazyColumn(Modifier.fillMaxWidth().padding(top = 8.dp).height(380.dp)) {
        items(found) { (entry, group) ->
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable { run(entry) }
                .padding(horizontal = 10.dp, vertical = 12.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
                Words(entry.title.removeSuffix("…"), Modifier.weight(1f), size = 15.sp, lines = 1)
                Words(group, color = ink.muted, size = 12.sp)
            }
        }
    }
}

@Composable
private fun SettingsSheet(app: InkApp, close: () -> Unit) = SheetFrame(close) {
    val values = app.settings
    Title("InkPDF settings")
    FormRow("Theme") { Choice(app.themes.map { it.name to it.id }, app.theme.id) { app.setting("theme", it) } }
    FormRow("Default page layout") {
        Choice(listOf("continuous", "single", "two", "book").map { it to it }, values.optString("page_mode")) {
            app.setting("page_mode", it)
            app.command("mode", it)
        }
    }
    FormRow("Default zoom") {
        Choice(listOf("fit-width", "fit-page", "actual").map { it to it }, values.optString("default_zoom")) {
            app.setting("default_zoom", it)
        }
    }
    for ((name, label) in listOf("vim_keys" to "Enable vim keys (j/k/gg/G)",
        "reading_ruler" to "Reading ruler / line focus", "show_answers" to "Show written answers when opening",
        "synced_scroll" to "Sync split-view scrolling", "dehyphenate_copy" to "Join hyphenated line breaks when copying",
        "handwriting_persist_size" to "Keep handwriting size between sessions",
        "handwriting_realism" to "Handwriting realism jitter")) {
        Tick(label, values.optBoolean(name)) { app.setting(name, it) }
    }
    val minutes = values.optInt("timer_minutes", 105)
    FormRow("Exam timer length") {
        fun set(value: Int) = app.setting("timer_minutes", value.coerceIn(1, 600))
        Stepper("$minutes min", less = { set(minutes - 5) }, more = { set(minutes + 5) }) { app.timer.askLength() }
    }
    val cache = values.optInt("cache_mb", 512)
    FormRow("Render cache budget") {
        fun set(value: Int) = app.setting("cache_mb", value.coerceIn(64, 4096))
        Stepper("$cache MB", less = { set(cache - 64) }, more = { set(cache + 64) })
    }
    Row(Modifier.fillMaxWidth().padding(top = 14.dp), Arrangement.End) { PushButton("Done", main = true, click = close) }
}

@Composable
private fun InkSheet(app: InkApp, close: () -> Unit) = SheetFrame(close) {
    val format = app.format
    val path = File(format.optString("font"))
    val family = app.fonts.find { File(it.second) == path }?.first
    Title("Handwriting style")
    Box(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(Color(0xFFF7F6F2)).padding(10.dp)) {
        Words("The quick brown fox jumps", color = hex(format.optString("color", "#1a3fb5")), size = 25.sp, lines = 1,
            style = TextStyle(fontFamily = app.typefaces[family]?.let(::FontFamily)))
    }
    Words("Writing font", Modifier.padding(4.dp, 12.dp, 4.dp, 4.dp), LocalInk.current.muted, 13.sp)
    val ink = LocalInk.current
    LazyColumn(Modifier.fillMaxWidth().height(210.dp)) {
        items(app.fonts) { (name, file) ->
            Box(Modifier.fillMaxWidth().clip(RoundedCornerShape(7.dp))
                .background(if (name == family) ink.accentSoft else Color.Transparent)
                .clickable { app.command("font", file) }.padding(10.dp)) {
                Words(name, size = 19.sp, lines = 1, style = TextStyle(fontFamily = app.typefaces[name]?.let(::FontFamily)))
            }
        }
    }
    Words("Ink", Modifier.padding(4.dp, 12.dp, 4.dp, 4.dp), LocalInk.current.muted, 13.sp)
    val color = format.optString("color").lowercase()
    Row(verticalAlignment = Alignment.CenterVertically) {
        val inks = app.hello.optJSONArray("inks")
        for (index in 0 until (inks?.length() ?: 0)) {
            val value = inks!!.getJSONArray(index).run { getString(1) }.lowercase()
            Swatch(hex(value), color == value, inks.getJSONArray(index).getString(0), size = 30.dp) { app.command("ink", value) }
        }
        PushButton("Custom…") { app.command("pick_ink") }
    }
    Row(Modifier.padding(top = 10.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        Words("Size (pt)")
        Stepper(points(format.optDouble("size", 14.0)), less = { app.command("size_step", -1.0) },
            more = { app.command("size_step", 1.0) }) { askSize(app) }
        Tick("Keep size", app.settings.optBoolean("handwriting_persist_size")) { app.setting("handwriting_persist_size", it) }
    }
    Tick("Realism jitter", app.settings.optBoolean("handwriting_realism")) { app.command("realism", it) }
}

private val TOUCHES = listOf(
    "Two fingers" to "Scroll and zoom, with any tool",
    "One finger" to "Scroll; draw or mark with the pen, marker, eraser and shapes",
    "Tap a line (Write)" to "Start writing there, or re-open an answer",
    "Tap your writing (Select)" to "Select it; drag to move, double-tap to edit",
    "Hold on text (Select)" to "Select words; keep dragging for more",
    "Hold on a drawing (Select)" to "Drag to move it, or let go for its menu",
    "Double-tap (Scroll)" to "Zoom in, and back to the page width",
    "Tap the pen or marker again" to "Colours and widths",
    "Hold a thumbnail" to "Insert, delete or select pages",
)

private val WRITING = listOf(
    "Enter" to "Next answer line", "Tab / Shift+Tab" to "Next / previous question block",
    "Esc" to "Finish this answer, stay in Write (Esc again: Select)",
    "Ctrl+Z / Ctrl+Shift+Z" to "Undo / redo inside the answer", "Ctrl+Backspace" to "Delete the previous word",
    "Ctrl+B / Ctrl+I / Ctrl+U" to "Bold / italic / underline", "Ctrl+[ / Ctrl+]" to "Smaller / larger handwriting",
    "Alt+1 … Alt+5" to "Switch ink colour", "Ctrl+Shift+L" to "Bullet list",
)

private val READING = listOf(
    "← / →" to "Previous / next page", "↑ / ↓ / Space" to "Scroll", "Home / End" to "First / last page",
    "Ctrl+scroll" to "Zoom around the cursor",
)

@Composable
private fun ShortcutSheet(app: InkApp, close: () -> Unit) = SheetFrame(close, scroll = false) {
    val ink = LocalInk.current
    var filter by remember { mutableStateOf("") }
    val sections = remember {
        listOf("Touch" to TOUCHES, "Writing answers (keyboard)" to WRITING, "Reading (keyboard)" to READING) +
            leaves(appMenu(app)).filter { it.first.keys.isNotEmpty() }.groupBy { it.second }
                .map { (group, rows) -> group to rows.map { it.first.keys.joinToString("  /  ") to it.first.title } }
    }
    Title("Gestures and keyboard shortcuts")
    Field(filter, { filter = it }, Modifier.fillMaxWidth(), "Filter shortcuts…")
    LazyColumn(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        for ((title, rows) in sections) {
            val shown = rows.filter { (key, text) -> filter.isBlank() || "$key $text".contains(filter.trim(), true) }
            if (shown.isEmpty()) continue
            item { Words(title, Modifier.padding(4.dp, 10.dp, 4.dp, 4.dp), ink.accent, weight = FontWeight.SemiBold) }
            items(shown) { (key, text) ->
                Row(Modifier.fillMaxWidth().padding(4.dp, 5.dp), Arrangement.spacedBy(10.dp)) {
                    Words(key, Modifier.weight(0.42f), size = 13.sp, weight = FontWeight.Medium)
                    Words(text, Modifier.weight(0.58f), ink.muted, 13.sp)
                }
            }
        }
    }
}
