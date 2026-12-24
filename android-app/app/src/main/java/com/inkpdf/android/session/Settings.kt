package com.inkpdf.android.session

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONObject

/**
 * Persistent settings — every field of the desktop `Settings` dataclass
 * (settings.toml there, SharedPreferences JSON here; same defaults).
 */
data class InkSettings(
    var theme: String = "light-mocha",
    var invertColors: Boolean = false,
    var sepia: Boolean = false,
    var vimKeys: Boolean = false,
    var pageMode: String = "continuous",
    var zoom: Float = 1f,
    var sidebarVisible: Boolean = true,
    var lastFiles: MutableList<RecentFile> = mutableListOf(),
    var positions: MutableMap<String, Position> = mutableMapOf(),
    // handwriting_font: on PC an absolute TTF path; on Android the bundled asset file name.
    var handwritingFont: String = DEFAULT_FONT_ASSET,
    var handwritingColor: String = "#1a3fb5",
    var handwritingSize: Float = 14f,
    var handwritingRealism: Boolean = false,
    var handwritingPersistSize: Boolean = true,
    var handwritingBold: Boolean = false,
    var handwritingItalic: Boolean = false,
    var handwritingUnderline: Boolean = false,
    var handwritingStrikeout: Boolean = false,
    var handwritingHighlight: String = "",
    var handwritingAlign: String = "left",
    var handwritingLineSpacing: Float = 1f,
    var penColor: String = "#141418",
    var penWidth: Float = 2f,
    var highlightColor: String = "#ffe028",
    var stampKind: Int = 0,
    var defaultZoom: String = "fit-width",
    var cacheMb: Int = 512,
    var timerMinutes: Int = 105,
    var syncedScroll: Boolean = true,
    var showAnswers: Boolean = true,
    var readingRuler: Boolean = false,
    var dehyphenateCopy: Boolean = false,
    var recentLimit: Int = 15,
    var insertPageDefaults: JSONObject = JSONObject(),
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("theme", theme); put("invertColors", invertColors); put("sepia", sepia)
        put("vimKeys", vimKeys); put("pageMode", pageMode); put("zoom", zoom.toDouble())
        put("sidebarVisible", sidebarVisible)
        put("lastFiles", JSONArray().apply { lastFiles.forEach { put(it.toJson()) } })
        put("positions", JSONObject().apply {
            positions.forEach { (k, v) -> put(k, v.toJson()) }
        })
        put("handwritingFont", handwritingFont); put("handwritingColor", handwritingColor)
        put("handwritingSize", handwritingSize.toDouble()); put("handwritingRealism", handwritingRealism)
        put("handwritingPersistSize", handwritingPersistSize); put("handwritingBold", handwritingBold)
        put("handwritingItalic", handwritingItalic); put("handwritingUnderline", handwritingUnderline)
        put("handwritingStrikeout", handwritingStrikeout); put("handwritingHighlight", handwritingHighlight)
        put("handwritingAlign", handwritingAlign); put("handwritingLineSpacing", handwritingLineSpacing.toDouble())
        put("penColor", penColor); put("penWidth", penWidth.toDouble()); put("highlightColor", highlightColor)
        put("stampKind", stampKind); put("defaultZoom", defaultZoom); put("cacheMb", cacheMb)
        put("timerMinutes", timerMinutes); put("syncedScroll", syncedScroll); put("showAnswers", showAnswers)
        put("readingRuler", readingRuler); put("dehyphenateCopy", dehyphenateCopy)
        put("recentLimit", recentLimit); put("insertPageDefaults", insertPageDefaults)
    }

    companion object {
        const val DEFAULT_FONT_ASSET = "Kalam-Regular.ttf"

        fun fromJson(raw: JSONObject?): InkSettings {
            val s = InkSettings()
            if (raw == null) return s
            s.theme = raw.optString("theme", s.theme)
            s.invertColors = raw.optBoolean("invertColors", false)
            s.sepia = raw.optBoolean("sepia", false)
            s.vimKeys = raw.optBoolean("vimKeys", false)
            s.pageMode = raw.optString("pageMode", s.pageMode)
            s.zoom = raw.optDouble("zoom", 1.0).toFloat()
            s.sidebarVisible = raw.optBoolean("sidebarVisible", true)
            raw.optJSONArray("lastFiles")?.let { a ->
                s.lastFiles = (0 until a.length()).mapNotNull { RecentFile.fromJson(a.optJSONObject(it)) }.toMutableList()
            }
            raw.optJSONObject("positions")?.let { o ->
                val m = mutableMapOf<String, Position>()
                o.keys().forEach { k -> Position.fromJson(o.optJSONObject(k))?.let { m[k] = it } }
                s.positions = m
            }
            s.handwritingFont = raw.optString("handwritingFont", DEFAULT_FONT_ASSET).ifBlank { DEFAULT_FONT_ASSET }
            s.handwritingColor = raw.optString("handwritingColor", s.handwritingColor)
            s.handwritingSize = raw.optDouble("handwritingSize", 14.0).toFloat()
            if (s.handwritingSize <= 0f) { s.handwritingSize = 14f; s.handwritingPersistSize = true }
            s.handwritingRealism = raw.optBoolean("handwritingRealism", false)
            s.handwritingPersistSize = raw.optBoolean("handwritingPersistSize", true)
            s.handwritingBold = raw.optBoolean("handwritingBold", false)
            s.handwritingItalic = raw.optBoolean("handwritingItalic", false)
            s.handwritingUnderline = raw.optBoolean("handwritingUnderline", false)
            s.handwritingStrikeout = raw.optBoolean("handwritingStrikeout", false)
            s.handwritingHighlight = raw.optString("handwritingHighlight", "")
            s.handwritingAlign = raw.optString("handwritingAlign", "left")
            s.handwritingLineSpacing = raw.optDouble("handwritingLineSpacing", 1.0).toFloat()
            s.penColor = raw.optString("penColor", s.penColor)
            s.penWidth = raw.optDouble("penWidth", 2.0).toFloat()
            s.highlightColor = raw.optString("highlightColor", s.highlightColor)
            s.stampKind = raw.optInt("stampKind", 0)
            s.defaultZoom = raw.optString("defaultZoom", "fit-width")
            s.cacheMb = raw.optInt("cacheMb", 512)
            s.timerMinutes = raw.optInt("timerMinutes", 105)
            s.syncedScroll = raw.optBoolean("syncedScroll", true)
            s.showAnswers = raw.optBoolean("showAnswers", true)
            s.readingRuler = raw.optBoolean("readingRuler", false)
            s.dehyphenateCopy = raw.optBoolean("dehyphenateCopy", false)
            s.recentLimit = raw.optInt("recentLimit", 15)
            s.insertPageDefaults = raw.optJSONObject("insertPageDefaults") ?: JSONObject()
            return s
        }
    }

    fun rememberPosition(key: String, page: Int, zoom: Float, mode: String) {
        positions[key] = Position(page, zoom, mode)
        if (positions.size > 200) {
            positions.keys.toList().drop(positions.size - 200).forEach { positions.remove(it) }
        }
    }

    fun rememberFile(file: RecentFile) {
        lastFiles.removeAll { it.key == file.key }
        lastFiles.add(0, file)
        while (lastFiles.size > recentLimit) lastFiles.removeAt(lastFiles.lastIndex)
    }
}

data class RecentFile(val key: String, val uri: String, val name: String) {
    fun toJson() = JSONObject().apply { put("key", key); put("uri", uri); put("name", name) }
    companion object {
        fun fromJson(o: JSONObject?): RecentFile? {
            if (o == null) return null
            val uri = o.optString("uri"); if (uri.isBlank()) return null
            return RecentFile(o.optString("key", uri), uri, o.optString("name", "PDF"))
        }
    }
}

data class Position(val page: Int, val zoom: Float, val mode: String) {
    fun toJson() = JSONObject().apply {
        put("page", page); put("zoom", zoom.toDouble()); put("mode", mode)
    }
    companion object {
        fun fromJson(o: JSONObject?): Position? = o?.let {
            Position(it.optInt("page", 0), it.optDouble("zoom", 1.0).toFloat(), it.optString("mode", "continuous"))
        }
    }
}

object SettingsStore {
    private const val PREFS = "inkpdf_settings"
    private const val KEY = "settings_json"

    fun load(context: Context): InkSettings {
        val raw = prefs(context).getString(KEY, null)
        return try {
            InkSettings.fromJson(raw?.let { JSONObject(it) })
        } catch (_: Exception) {
            InkSettings()
        }
    }

    fun save(context: Context, settings: InkSettings) {
        prefs(context).edit().putString(KEY, settings.toJson().toString()).apply()
    }

    private fun prefs(context: Context): SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
