package com.inkpdf.android

import android.graphics.Bitmap
import android.graphics.Color
import org.json.JSONArray
import org.json.JSONObject

/** One row of writing with the exact position of every letter. */
class Line(json: JSONObject) {
    val text: String = json.optString("text")
    val x = json.getDouble("x").toFloat()
    val y = json.getDouble("y").toFloat()
    val size = json.optDouble("size", 12.0).toFloat()
    val family: String = json.optString("font_family")
    val color = rgb(json.optJSONArray("color"), 0xFF000000.toInt(), json.optDouble("opacity", 1.0))
    val bold = json.optBoolean("bold")
    val italic = json.optBoolean("italic")
    val underline = json.optBoolean("underline")
    val strikeout = json.optBoolean("strikeout")
    val highlight: String = json.text("highlight").orEmpty()
    /** Start of each letter, then the end of the last one. */
    val edges = json.getJSONArray("xs").floats()
    val width get() = edges.lastOrNull() ?: 0f
}

class Stroke(json: JSONObject) {
    val points = json.getJSONArray("points").boxes()
    val color = rgb(json.optJSONArray("color"), 0xFF000000.toInt())
    val width = json.optDouble("width", 1.5).toFloat()
}

class Shape(json: JSONObject) {
    val kind: String = json.optString("kind", "rect")
    val rect: FloatArray? = json.optJSONArray("rect")?.floats()
    val color = rgb(json.optJSONArray("color"), 0xFFFFDC00.toInt())
    val opacity = json.optDouble("opacity", 0.35).toFloat()
    val width = json.optDouble("width", 1.5).toFloat()
}

fun rgb(json: JSONArray?, fallback: Int, opacity: Double = 1.0): Int {
    if (json == null || json.length() < 3) return fallback
    return Color.argb((255 * opacity).toInt().coerceIn(0, 255),
        json.getDouble(0).toInt().coerceIn(0, 255), json.getDouble(1).toInt().coerceIn(0, 255),
        json.getDouble(2).toInt().coerceIn(0, 255))
}

/** A page's picture and everything drawn on top of it. */
class Page(val width: Float, val height: Float) {
    var image: Bitmap? = null
    var imageScale = 0f
    var imageVersion = -1
    var tile: Bitmap? = null
    var tileClip: FloatArray? = null
    var tileScale = 0f
    var tileVersion = -1
    /** Goes up whenever the page's content changes. */
    var version = 0
    var imageToken = 0
    var tileToken = 0

    var lines = emptyList<Line>()
    var committed = emptyList<Line>()
    /** The committed rows are not in the page's content yet. */
    private var waiting = false
    var caret: FloatArray? = null
    var strokes = emptyList<Stroke>()
    var shapes = emptyList<Shape>()
    var selections = emptyList<FloatArray>()
    var selected = emptyList<FloatArray>()
    var hits = emptyList<FloatArray>()
    var activeHit: FloatArray? = null
    var writeBox: FloatArray? = null
    var debug = emptyList<FloatArray>()

    fun update(json: JSONObject) {
        if (json.has("lines")) lines = json.getJSONArray("lines").objects().map(::Line)
        if (json.has("caret")) caret = json.optJSONArray("caret")?.floats()
        if (json.has("strokes")) strokes = json.getJSONArray("strokes").objects().map(::Stroke)
        if (json.has("shapes")) shapes = json.getJSONArray("shapes").objects().map(::Shape)
        if (json.has("selections")) selections = json.optJSONArray("selections").boxes()
        if (json.has("selected")) selected = json.optJSONArray("selected").boxes()
        if (json.has("hits")) hits = json.optJSONArray("hits").boxes()
        if (json.has("active_hit")) activeHit = json.optJSONArray("active_hit")?.floats()
        if (json.has("write_box")) writeBox = json.optJSONArray("write_box")?.floats()
        if (json.has("debug")) debug = json.optJSONArray("debug").boxes()
        if (json.has("committed")) {
            committed = json.getJSONArray("committed").objects().map(::Line)
            waiting = committed.isNotEmpty()
        }
    }

    fun invalidate() {
        version++
        waiting = false
    }

    /** A picture arrived that was asked for at ``rendered``. */
    fun shows(rendered: Int) {
        if (rendered == version && !waiting) committed = emptyList()
    }

    val bytes: Long get() = (image?.byteCount?.toLong() ?: 0L) + (tile?.byteCount?.toLong() ?: 0L)

    fun adopt(old: Page) {
        image = old.image
        imageScale = old.imageScale
        version = old.version + 1
    }

    fun forget() {
        image = null
        tile = null
        tileClip = null
        imageVersion = -1
        tileVersion = -1
    }

    /** Is this point on the text being written, with room for a finger? */
    fun onWriting(x: Float, y: Float, slack: Float): Boolean {
        val mark = caret
        if (mark != null && x > mark[0] - slack && x < mark[0] + slack
            && y > mark[1] - slack && y < mark[2] + slack) return true
        return lines.any {
            x > it.x - slack && x < it.x + it.width + slack && y > it.y - it.size - slack / 2
                && y < it.y + it.size * 0.4f + slack / 2
        }
    }

    fun onWriteBox(x: Float, y: Float, slack: Float): Boolean {
        val box = writeBox ?: return false
        return x > box[0] - slack && x < box[2] + slack && y > box[1] - slack && y < box[3] + slack
    }
}

/** One open document as the screen knows it. Survives switching tabs. */
class Doc(val id: String) {
    var pages = emptyList<Page>()
    var sizes = emptyList<FloatArray>()
    var mode = "continuous"
    var colors = "normal"
    var rotation = 0
    var zoom = 1f
    var fit: String? = "width"
    var current = 0
    var scrollX = 0f
    var scrollY = 0f
    /** Set by the view that shows this document. */
    var view: DocView? = null
    /** Commands that arrived before a view was there to carry them out. */
    val waiting = ArrayList<JSONObject>()

    fun page(index: Int): Page? = pages.getOrNull(index)

    /** The part of a view event that changes the document itself. */
    fun take(event: JSONObject) {
        when (event.getString("do")) {
            "pages" -> event.put("fresh", setPages(event.getJSONArray("sizes")))
            "color" -> {
                if (colors != event.getString("mode")) pages.forEach { it.version++ }
                colors = event.getString("mode")
            }
            "invalidate" -> {
                val list = event.optJSONArray("pages")
                if (list == null) pages.forEach { it.invalidate() }
                else for (i in 0 until list.length()) page(list.getInt(i))?.invalidate()
            }
        }
    }

    /** Takes over a page list. Returns false if the layout stays the same. */
    private fun setPages(json: JSONArray): Boolean {
        val fresh = json.boxes()
        val same = fresh.size == sizes.size && fresh.indices.all { fresh[it].contentEquals(sizes[it]) }
        val old = pages
        sizes = fresh
        // The engine starts over with empty overlays, so these do too. The old
        // pictures stay until the new ones are ready.
        pages = fresh.mapIndexed { index, size -> Page(size[0], size[1]).apply { if (same) adopt(old[index]) } }
        return !same
    }
}
