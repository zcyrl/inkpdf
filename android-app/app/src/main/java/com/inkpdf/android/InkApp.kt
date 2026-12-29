package com.inkpdf.android

import android.app.Application
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Typeface
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.KeyEvent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.core.content.FileProvider
import java.io.File
import java.nio.ByteBuffer
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import kotlin.math.abs
import org.json.JSONArray
import org.json.JSONObject

class InkApplication : Application() {
    /** Lives as long as the process, so turning the phone loses nothing. */
    val ink by lazy { InkApp(this) }
}

/** What only an activity can do. */
interface Host {
    fun pickPdf()
    fun createFile(name: String)
    fun pickFolder()
    fun print(path: String, name: String)
    fun leave()
}

class Tab(json: JSONObject) {
    val id: String = json.getString("id")
    val title: String = json.optString("title")
    val path: String = json.optString("path")
    val dirty = json.optBoolean("dirty")
    val ready = json.optBoolean("ready")
}

/** What covers the screen: opened here, not asked for by the engine. */
sealed interface Sheet {
    class Menu(val title: String, val entries: List<Entry>) : Sheet
    class Notice(val title: String, val text: String) : Sheet
    data object Palette : Sheet
    data object Settings : Sheet
    data object Shortcuts : Sheet
    data object InkStyle : Sheet
    class Number(val title: String, val label: String, val value: Double, val range: ClosedRange<Double>,
                 val decimals: Int, val done: (Double) -> Unit) : Sheet
}

class Flash(val text: String)

class SearchHit(val page: Int, val snippet: String, val number: Int)

/** The state of the whole app, kept up to date by the engine's events. */
class InkApp(private val context: Application) : EngineListener {
    val link = EngineLink(createEngine(context))
    private val files = Files(context)
    private val main = Handler(Looper.getMainLooper())
    private val disk = Executors.newSingleThreadExecutor { Thread(it, "inkpdf-files") }
    private val prefs = context.getSharedPreferences("app", Context.MODE_PRIVATE)
    var host: Host? = null

    private var typingState: JSONObject? = null
    /** The keyboard link of the page view on screen. */
    var writer: Typing? = null
        set(value) {
            field = value
            typingState?.let { value?.update(it) }
        }

    var ready by mutableStateOf(false); private set
    var problem by mutableStateOf<String?>(null); private set
    var themes by mutableStateOf(listOf(InkTheme(null))); private set
    var theme by mutableStateOf(InkTheme(null)); private set
    var settings by mutableStateOf(JSONObject()); private set
    var status by mutableStateOf(JSONObject()); private set
    var format by mutableStateOf(JSONObject()); private set
    var tabs by mutableStateOf(emptyList<Tab>()); private set
    var current by mutableStateOf<String?>(null); private set
    var hello by mutableStateOf(JSONObject()); private set
    /** Family and file of every writing font. */
    var fonts by mutableStateOf(emptyList<Pair<String, String>>()); private set
    val typefaces = HashMap<String, Typeface>()

    // side panel
    var panelOpen by mutableStateOf(false)
    var section by mutableStateOf(0); private set
    var pageCount by mutableStateOf(0); private set
    val thumbnails = mutableStateMapOf<Int, ImageBitmap>()
    var outline by mutableStateOf<JSONObject?>(null); private set
    var outlineLoading by mutableStateOf(false); private set
    var bookmarks by mutableStateOf(emptyList<JSONObject>()); private set
    var annotations by mutableStateOf(emptyList<JSONObject>()); private set
    var questions by mutableStateOf(emptyList<JSONObject>()); private set
    val hits = mutableStateListOf<SearchHit>()
    var hitRow by mutableStateOf(-1); private set

    var findOpen by mutableStateOf(false); private set
    var findText by mutableStateOf("")
    var findCount by mutableStateOf("0/0"); private set

    var sheet by mutableStateOf<Sheet?>(null)
    /** The engine's open question; its thread waits for ``reply``. */
    var ask by mutableStateOf<JSONObject?>(null); private set
    var flash by mutableStateOf<Flash?>(null)
    val timer = ExamTimer(this)
    var fullscreen by mutableStateOf(false)
    var presenting by mutableStateOf(false); private set
    var splitDoc by mutableStateOf<String?>(null)
    /** The document to go back to once the second one has opened. */
    private var splitFrom: String? = null

    private val docs = HashMap<String, Doc>()

    val tool: String get() = status.optString("tool", "select")
    val typing: Boolean get() = status.optBoolean("typing")
    val answerSelected: Boolean get() = status.text("selected_write") != null
    val paper: Int get() = theme.paper.toArgb()

    init {
        link.start(this, context.filesDir.canonicalPath, context.cacheDir.canonicalPath) { error ->
            main.post { problem = error.message ?: error.toString() }
        }
    }

    // -- to the engine ----------------------------------------------------
    fun command(name: String, value: Any? = null) = link.send("command", "name" to name, "value" to value)

    fun panel(what: String, value: Any? = null) = link.send("panel", "what" to what, "value" to value)

    fun setting(name: String, value: Any?) = link.send("setting", "name" to name, "value" to value)

    fun reply(value: Any?) {
        val open = ask ?: return
        ask = null
        link.send("reply", "id" to open.getInt("id"), "value" to value)
    }

    fun select(tab: Tab) {
        if (tab.id == splitDoc) splitDoc = null
        link.send("tab", "id" to tab.id)
    }

    fun close(tab: Tab) = link.send("tab", "id" to tab.id, "close" to true)

    fun doc(id: String?): Doc? = id?.let(docs::get)

    // -- pictures ---------------------------------------------------------
    private class Order(val doc: String, val page: Int, val version: Int, val scale: Float,
                        val clip: FloatArray?, val since: Long)

    private val orders = ConcurrentHashMap<Int, Order>()
    private var token = 0

    fun askPicture(doc: Doc, page: Int, scale: Float, clip: FloatArray?, visible: Boolean): Int {
        token++
        orders[token] = Order(doc.id, page, doc.pages[page].version, scale, clip, SystemClock.uptimeMillis())
        link.send("render", "doc" to doc.id, "page" to page, "scale" to scale, "clip" to clip?.toList(),
            "token" to token, "visible" to visible)
        return token
    }

    /** Still on its way? Lost ones are asked for again after a while. */
    fun awaited(token: Int): Boolean {
        val order = orders[token] ?: return false
        return SystemClock.uptimeMillis() - order.since < 20_000
    }

    private fun bitmap(json: JSONObject, pixels: ByteArray): Bitmap {
        val bitmap = Bitmap.createBitmap(json.getInt("width"), json.getInt("height"), Bitmap.Config.ARGB_8888)
        bitmap.copyPixelsFromBuffer(ByteBuffer.wrap(pixels))
        return bitmap
    }

    private fun pictureArrived(json: JSONObject, picture: Bitmap) {
        val order = orders.remove(json.getInt("token")) ?: return
        val doc = docs[order.doc] ?: return
        val page = doc.page(order.page) ?: return
        if (order.clip == null) {
            page.image = picture
            page.imageScale = order.scale
            page.imageVersion = order.version
        } else {
            page.tile = picture
            page.tileClip = order.clip
            page.tileScale = order.scale
            page.tileVersion = order.version
        }
        page.shows(order.version)
        doc.view?.pictureChanged(retry = false)
    }

    // -- from the engine --------------------------------------------------
    override fun onEvent(json: String, blob: ByteArray?) {
        try {
            val event = JSONObject(json)
            // Pictures and fonts are prepared here, off the main thread.
            val picture = if (blob != null) bitmap(event, blob) else null
            val face = if (event.getString("type") == "font") {
                runCatching { Typeface.createFromFile(event.getString("path")) }.getOrNull()
            } else null
            main.post {
                try {
                    receive(event, picture, face)
                } catch (error: Exception) {
                    Log.e("InkPDF", "Could not handle ${event.optString("type")}", error)
                }
            }
        } catch (error: Exception) {
            Log.e("InkPDF", "Bad event", error)
        }
    }

    private fun receive(event: JSONObject, picture: Bitmap?, face: Typeface?) {
        when (event.getString("type")) {
            "hello" -> welcome(event)
            "font" -> if (face != null) typefaces[event.getString("family")] = face
            "settings" -> {
                settings = event.getJSONObject("values")
                theme = themes.find { it.id == settings.optString("theme") } ?: themes.first()
            }
            "tabs" -> tabsChanged(event)
            "status" -> status = event
            "format" -> format = event
            "typing" -> {
                typingState = event
                writer?.update(event)
            }
            "page" -> {
                val doc = docs[event.getString("doc")] ?: return
                doc.page(event.getInt("page"))?.update(event)
                doc.view?.invalidate()
            }
            "view" -> {
                val doc = docs.getOrPut(event.getString("doc")) { Doc(event.getString("doc")) }
                doc.take(event)
                doc.view?.perform(event) ?: doc.waiting.add(event)
            }
            "rendered" -> if (picture != null) pictureArrived(event, picture)
            "render_dropped" -> {
                val doc = docs[event.getString("doc")] ?: return
                val page = event.getInt("page")
                orders.entries.removeAll { it.value.doc == doc.id && it.value.page == page }
                doc.view?.pictureChanged(retry = true)
            }
            "thumbnail" -> if (picture != null) {
                val page = event.getInt("page")
                thumbnails[page] = picture.asImageBitmap()
                // Half a megabyte each: a long book must not fill the memory.
                if (thumbnails.size > 120) thumbnails.keys.maxByOrNull { abs(it - page) }?.let(thumbnails::remove)
            }
            "panel" -> panelChanged(event)
            "find" -> {
                findOpen = event.getBoolean("open")
                event.text("text")?.takeIf { it.isNotEmpty() }?.let { findText = it }
            }
            "find_count" -> findCount =
                if (event.getInt("total") > 0) "${event.getInt("current")}/${event.getInt("total")}" else "0/0"
            "ask" -> asked(event)
            "notice" -> sheet = Sheet.Notice(event.getString("title"), event.getString("text"))
            "flash" -> flash = Flash(event.getString("text"))
            "clipboard" -> clipboard().setPrimaryClip(ClipData.newPlainText("InkPDF", event.getString("text")))
            "clipboard_image" -> if (picture != null) copyImage(picture)
            "open_url" -> openLink(event.getString("url"))
            "saved" -> saved(event)
            "print" -> host?.print(event.getString("path"), event.getString("name"))
            "timer" -> timer.toggle(event.getInt("minutes"))
            "properties" -> sheet = properties(event)
            else -> Log.w("InkPDF", "Unknown event ${event.getString("type")}")
        }
    }

    private fun welcome(event: JSONObject) {
        val all = event.getJSONObject("themes")
        themes = all.keys().asSequence().map { InkTheme(all.getJSONObject(it)) }.toList()
        fonts = event.getJSONArray("fonts").let { list ->
            List(list.length()) { list.getJSONArray(it).run { getString(0) to getString(1) } }
        }
        hello = event
        ready = true
    }

    private fun tabsChanged(event: JSONObject) {
        tabs = event.getJSONArray("rows").objects().map(::Tab)
        val ids = tabs.map { it.id }.toSet()
        docs.keys.retainAll(ids)
        for (id in ids) docs.getOrPut(id) { Doc(id) }
        val next = event.text("current")
        if (next != current) {
            current = next
            thumbnails.clear()
        }
        if (splitDoc !in ids || splitDoc == current) splitDoc = null
        val back = splitFrom
        val shown = tabs.find { it.id == current }
        if (back != null && shown != null && shown.id != back && shown.ready) {
            splitFrom = null
            if (back in ids) {
                splitDoc = shown.id
                link.send("tab", "id" to back)
            }
        }
        if (tabs.isEmpty()) {
            findOpen = false
            panelOpen = false
            if (presenting) present(false)
        }
        prefs.edit().putString("open", JSONArray(tabs.map { it.path }).toString())
            .putString("current", shown?.path).apply()
    }

    private fun panelChanged(event: JSONObject) {
        when (event.getString("what")) {
            "pages" -> {
                pageCount = event.getInt("count")
                thumbnails.clear()
            }
            "section" -> section = event.getInt("index")
            "toggle" -> togglePanel()
            "outline_loading" -> outlineLoading = event.getBoolean("loading")
            "outline" -> {
                outline = event
                outlineLoading = false
            }
            "bookmarks" -> bookmarks = event.getJSONArray("rows").objects()
            "annotations" -> annotations = event.getJSONArray("rows").objects()
            "questions" -> questions = event.getJSONArray("rows").objects()
            "search_clear" -> {
                hits.clear()
                hitRow = -1
            }
            "search_hit" -> hits.add(SearchHit(event.getInt("page"), event.getString("snippet"), event.getInt("number")))
            "search_row" -> hitRow = event.getInt("row")
        }
    }

    private fun asked(event: JSONObject) {
        ask = event
        val host = host
        when (event.getString("kind")) {
            "save_file" -> if (host != null) host.createFile(event.getString("name")) else reply(null)
            "folder" -> if (host != null) host.pickFolder() else reply(null)
            "menu", "confirm", "text", "number", "color", "form", "insert_page" -> {}
            else -> reply(null)      // never leave the engine waiting
        }
    }

    private fun properties(event: JSONObject): Sheet {
        val meta = event.optJSONObject("meta") ?: JSONObject()
        val rows = listOf("File" to File(event.getString("path")).name,
            "Title" to meta.text("title"), "Author" to meta.text("author"), "Subject" to meta.text("subject"),
            "Keywords" to meta.text("keywords"), "Creator" to meta.text("creator"),
            "Producer" to meta.text("producer"), "Pages" to event.getInt("pages").toString(),
            "Encrypted" to if (event.optBoolean("encrypted")) "Yes" else "No")
        return Sheet.Notice("Document properties", rows.joinToString("\n") { (name, value) -> "$name: ${value.orEmpty()}" })
    }

    // -- side panel, find, windows ----------------------------------------
    fun togglePanel() {
        panelOpen = !panelOpen && tabs.isNotEmpty()
        if (panelOpen) pickSection(section)
    }

    /** The engine scans the outline and answer blocks when they are first looked at. */
    fun pickSection(index: Int) {
        section = index
        panel("section", index)
    }

    /** The desktop's right-click menu, for the text that is selected. */
    fun selectionMenu() {
        val doc = doc(current) ?: return
        val page = doc.pages.indexOfFirst { it.selected.isNotEmpty() }
        val box = doc.page(page)?.selected?.first() ?: return
        link.send("pointer", "phase" to "menu", "page" to page, "x" to (box[0] + box[2]) / 2,
            "y" to (box[1] + box[3]) / 2)
    }

    fun closeFind() = link.send("find", "close" to true)

    fun present(on: Boolean) {
        if (on == presenting) return
        val before = prefs.getString("mode", "continuous")
        if (on) prefs.edit().putString("mode", status.optString("mode", "continuous")).apply()
        presenting = on
        panelOpen = false
        val doc = doc(current) ?: return
        // Only the view changes: the page layout chosen for reading stays.
        for (event in listOf(JSONObject().put("do", "mode").put("mode", if (on) "single" else before),
            JSONObject().put("do", "fit").put("mode", if (on) "page" else "width"))) doc.view?.perform(event)
    }

    /** Taps turn pages while presenting. Returns true if the tap is used up. */
    fun tapped(across: Float): Boolean {
        if (!presenting) return false
        val doc = doc(current) ?: return true
        doc.view?.jump(doc.current + if (across < 0.3f) -1 else 1)
        return true
    }

    fun split(tab: Tab?) {
        if (tab != null) splitDoc = tab.id else {
            splitFrom = current
            host?.pickPdf()
        }
    }

    private var synced = 0L

    /** Keeps both halves of a split screen on the same page, if wanted. */
    fun pageShown(doc: Doc) {
        val other = splitDoc?.let(docs::get) ?: return
        val from = docs[current] ?: return
        val now = SystemClock.uptimeMillis()
        if (!settings.optBoolean("synced_scroll") || now - synced < 400) return
        val target = if (doc === from) other else from
        val page = doc.current.coerceAtMost(target.sizes.lastIndex)
        if (page >= 0 && target.current != page) {
            synced = now
            target.view?.jump(page)
        }
    }

    // -- files ------------------------------------------------------------
    private fun openPaths() = tabs.map { it.path }.toSet()

    private fun openWith(find: (Set<String>) -> File) {
        val open = openPaths()
        disk.execute {
            try {
                link.send("open", "path" to find(open).path)
            } catch (error: Exception) {
                Log.w("InkPDF", "Could not open", error)
                main.post { sheet = Sheet.Notice("Open PDF", "Could not open:\n${error.message}") }
            }
        }
    }

    fun open(uri: Uri) = openWith { files.import(uri, it) }

    fun openRecent(path: String) = openWith { files.reopen(path, it) }

    fun pickCancelled() {
        splitFrom = null
    }

    fun recent(): List<String> {
        val list = settings.optJSONArray("last_files") ?: return emptyList()
        val open = openPaths()
        return List(list.length()) { list.getString(it) }.filter { it !in open && File(it).exists() }
    }

    /** Android ended the app in the background: bring its documents back. */
    fun restore() {
        val list = JSONArray(prefs.getString("open", "[]"))
        val paths = List(list.length()) { list.getString(it) }.filter { File(it).exists() }
        val last = prefs.getString("current", null)
        for (path in paths.filter { it != last } + paths.filter { it == last }) openRecent(path)
    }

    /** The person chose where to save; the engine writes a private file first. */
    fun savePlaceChosen(uri: Uri?, folder: Boolean) {
        if (uri == null) {
            reply(null)
            return
        }
        disk.execute {
            val path = runCatching { files.reserve(uri, folder) }.getOrNull()
            main.post { reply(path) }
        }
    }

    private fun saved(event: JSONObject) {
        val path = event.getString("path")
        disk.execute {
            try {
                if (!files.deliver(path) && !event.getBoolean("copy")) files.writeBack(path)
            } catch (error: Exception) {
                Log.w("InkPDF", "Could not write", error)
                main.post {
                    sheet = Sheet.Notice("Save", "Android did not let InkPDF change the original file:\n" +
                        "${error.message}\n\nYour work is safe inside the app. Use Menu › File › Save a copy… " +
                        "to put it where you want.")
                }
            }
        }
    }

    // -- phone ------------------------------------------------------------
    private fun clipboard() = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager

    fun clipboardText(): String = clipboard().primaryClip?.takeIf { it.itemCount > 0 }
        ?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()

    private fun copyImage(picture: Bitmap) = disk.execute {
        val file = File(File(context.cacheDir, "share").apply { mkdirs() }, "page.png")
        file.outputStream().use { picture.compress(Bitmap.CompressFormat.PNG, 100, it) }
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
        main.post { clipboard().setPrimaryClip(ClipData.newUri(context.contentResolver, "InkPDF", uri)) }
    }

    private fun openLink(url: String) {
        val uri = Uri.parse(url)
        // A PDF may contain anything; only ordinary links leave the app.
        if (uri.scheme?.lowercase() !in setOf("http", "https", "mailto")) {
            flash = Flash("This link cannot be opened: $url")
            return
        }
        try {
            context.startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (_: Exception) {
            flash = Flash("No app can open $url")
        }
    }

    /** Runs the menu entry with this key, on a real keyboard. */
    fun shortcut(event: KeyEvent, typing: Boolean): Boolean {
        val plain = !event.isCtrlPressed && !event.isAltPressed
        val name = when (event.keyCode) {
            in KeyEvent.KEYCODE_F1..KeyEvent.KEYCODE_F12 -> "F${event.keyCode - KeyEvent.KEYCODE_F1 + 1}"
            in KeyEvent.KEYCODE_A..KeyEvent.KEYCODE_Z -> ('A' + event.keyCode - KeyEvent.KEYCODE_A).toString()
            in KeyEvent.KEYCODE_0..KeyEvent.KEYCODE_9 -> ('0' + event.keyCode - KeyEvent.KEYCODE_0).toString()
            KeyEvent.KEYCODE_EQUALS, KeyEvent.KEYCODE_PLUS -> "="
            KeyEvent.KEYCODE_MINUS -> "-"
            KeyEvent.KEYCODE_DPAD_UP -> "Up"
            KeyEvent.KEYCODE_DPAD_DOWN -> "Down"
            KeyEvent.KEYCODE_DPAD_LEFT -> "Left"
            KeyEvent.KEYCODE_DPAD_RIGHT -> "Right"
            KeyEvent.KEYCODE_TAB -> "Tab"
            else -> return false
        }
        if (plain && (name.length > 1 && !name.startsWith("F") || typing && name.length == 1)) return false
        val key = buildString {
            if (event.isCtrlPressed) append("Ctrl+")
            if (event.isAltPressed) append("Alt+")
            if (event.isShiftPressed) append("Shift+")
            append(name)
        }
        if (typing && key in TEXT_KEYS) return false
        val entry = leaves(appMenu(this)).find { key in it.first.keys } ?: return false
        entry.first.action?.invoke()
        return true
    }

    private companion object {
        /** These mean something else while text is being written. */
        val TEXT_KEYS = setOf("Ctrl+C", "Ctrl+A", "Ctrl+Z", "Ctrl+Shift+Z", "Ctrl+Y", "Ctrl+Shift+L",
            "Ctrl+Up", "Ctrl+Down", "Ctrl+B", "Ctrl+I", "Ctrl+U")
    }
}
