package com.inkpdf.android.pdf

/**
 * Geometry model shared by the engine, ops applicator and UI.
 * All GUI geometry is in PDF points, y grows DOWNWARD, in "page display
 * space" (after page rotation) — exactly like the desktop app.
 */
data class PageInfo(
    val index: Int,
    val userW: Float,   // crop-box width  (PDF user space)
    val userH: Float,   // crop-box height (PDF user space)
    val cropX: Float = 0f,
    val cropY: Float = 0f,
    val rotation: Int = 0, // 0/90/180/270 clockwise
) {
    val displayW: Float get() = if (rotation == 90 || rotation == 270) userH else userW
    val displayH: Float get() = if (rotation == 90 || rotation == 270) userW else userH

    /** PDF user space (x right, y UP from crop bottom) -> display (x right, y DOWN). */
    fun userToDisplay(ux: Float, uy: Float): Pair<Float, Float> = when (rotation) {
        90 -> uy to ux
        180 -> (userW - ux) to uy
        270 -> (userH - uy) to (userW - ux)
        else -> ux to (userH - uy)
    }

    /** Display (x right, y DOWN) -> PDF user space (x right, y UP from crop bottom). */
    fun displayToUser(dx: Float, dy: Float): Pair<Float, Float> = when (rotation) {
        90 -> dy to dx
        180 -> (userW - dx) to dy
        270 -> (userW - dy) to (userH - dx)
        else -> dx to (userH - dy)
    }

    fun displayRectToUserRect(x: Float, y: Float, w: Float, h: Float): FloatArray {
        // Convert both corners and rebuild an axis-aligned user-space rect.
        val (x1, y1) = displayToUser(x, y)
        val (x2, y2) = displayToUser(x + w, y + h)
        return floatArrayOf(minOf(x1, x2), minOf(y1, y2), kotlin.math.abs(x2 - x1), kotlin.math.abs(y2 - y1))
    }
}

data class Pt(val x: Float, val y: Float)

data class RectPt(val x0: Float, val y0: Float, val x1: Float, val y1: Float) {
    val width get() = x1 - x0
    val height get() = y1 - y0
    fun contains(x: Float, y: Float, pad: Float = 0f) =
        x >= x0 - pad && x <= x1 + pad && y >= y0 - pad && y <= y1 + pad
    fun union(o: RectPt) = RectPt(minOf(x0, o.x0), minOf(y0, o.y0), maxOf(x1, o.x1), maxOf(y1, o.y1))
    fun inflated(p: Float) = RectPt(x0 - p, y0 - p, x1 + p, y1 + p)
    fun toFloatArray() = floatArrayOf(x0, y0, x1, y1)
    companion object {
        fun of(x: Float, y: Float, w: Float, h: Float) = RectPt(x, y, x + w, y + h)
    }
}

data class Word(
    val text: String,
    val page: Int,
    val rect: RectPt,
    val baseline: Pt,
    val fontName: String,
    val fontSize: Float,
)

data class TextSpan(
    val text: String,
    val fontName: String,
    val size: Float,
    val rect: RectPt,
    val origin: Pt,       // baseline start, display space
    val bold: Boolean,
    val italic: Boolean,
    val mono: Boolean,
    val serif: Boolean,
)

data class TextLineInfo(
    val text: String,
    val page: Int,
    val rect: RectPt,
    val spans: List<TextSpan>,
    val baselineY: Float,
)

data class OutlineEntry(val level: Int, val title: String, val page: Int)

data class LinkRect(
    val page: Int,
    val rect: RectPt,
    val uri: String? = null,
    val destPage: Int? = null,
)

data class AnnotEntry(
    val id: String,           // op id for session annots, "orig:<n>" for base-PDF annots
    val page: Int,
    val subtype: String,      // Highlight/Underline/StrikeOut/Squiggly/Text/FreeText/Ink/Line/Rect/Ellipse/Stamp/...
    val rect: RectPt,
    val text: String = "",    // contents snippet for the Notes list
    val colorHex: String = "#ffe028",
    val quads: List<RectPt> = emptyList(),
    val p1: Pt? = null,
    val p2: Pt? = null,
    val arrow: Boolean = false,
    val strokes: List<List<Pt>> = emptyList(),
    val isSession: Boolean = false,
)

data class SearchHit(
    val page: Int,
    val rects: List<RectPt>,
    val snippet: String,
    val number: Int,
)

data class FormFieldInfo(
    val name: String,
    val type: String,         // Text | CheckBox | RadioButton | ComboBox | ListBox
    val value: Any?,          // String | Boolean
    val choices: List<String> = emptyList(),
    val page: Int = 0,
)

data class DocMetadata(
    val title: String = "",
    val author: String = "",
    val creator: String = "",
    val producer: String = "",
    val keywords: String = "",
    val pageCount: Int = 0,
    val encrypted: Boolean = false,
    val fileSizeBytes: Long = 0,
)

fun stripSubsetPrefix(name: String): String {
    val clean = name.substringBefore('+')
    return clean.substringAfter(',').ifBlank { clean }
}

fun fontFlags(fontName: String): Triple<Boolean, Boolean, Boolean> {
    // returns (bold, italic, mono/serif encoded separately by caller)
    val low = fontName.lowercase()
    val bold = "bold" in low || "black" in low || "heavy" in low || "semibold" in low || "-bd" in low || "demibold" in low
    val italic = "italic" in low || "oblique" in low || "it" == low.takeLast(2)
    val mono = listOf("courier", "mono", "consol", "code", "typewriter").any { it in low }
    return Triple(bold, italic, mono)
}

fun isSerifFont(fontName: String): Boolean {
    val low = fontName.lowercase()
    return listOf("times", "serif", "georgia", "garamond", "book", "roman", "libre", "playfair", "merriweather").any { it in low }
}
