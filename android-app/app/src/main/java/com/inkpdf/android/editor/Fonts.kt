package com.inkpdf.android.editor

import android.content.Context
import android.graphics.Paint
import android.graphics.Typeface
import com.inkpdf.android.session.InkSettings

/**
 * Bundled handwriting fonts (same list/order as desktop `fonts_ui.py`).
 * On PC these are file paths; here they are asset file names under
 * `assets/handwriting/`. Typefaces are registered from assets for the
 * on-screen preview; the same TTFs are embedded into the PDF on save via
 * PDFBox `PDType0Font.load`.
 */
object HandwritingFonts {

    val fonts: List<Pair<String, String>> = listOf(
        "Kalam" to "Kalam-Regular.ttf",
        "Caveat" to "Caveat-Variable.ttf",
        "Patrick Hand" to "PatrickHand-Regular.ttf",
        "Indie Flower" to "IndieFlower-Regular.ttf",
        "Architects Daughter" to "ArchitectsDaughter-Regular.ttf",
        "Handlee" to "Handlee-Regular.ttf",
        "Gochi Hand" to "GochiHand-Regular.ttf",
        "Short Stack" to "ShortStack-Regular.ttf",
        "Comic Neue" to "ComicNeue-Regular.ttf",
        "Courgette" to "Courgette-Regular.ttf",
        "Dancing Script" to "DancingScript-Regular.ttf",
        "Homemade Apple" to "HomemadeApple-Regular.ttf",
        "Permanent Marker" to "PermanentMarker-Regular.ttf",
    )

    private val typefaceCache = mutableMapOf<String, Typeface>()

    fun typeface(context: Context, assetFile: String, bold: Boolean = false, italic: Boolean = false): Typeface {
        val key = "$assetFile|$bold|$italic"
        typefaceCache[key]?.let { return it }
        val base = try {
            Typeface.createFromAsset(context.assets, "handwriting/$assetFile")
        } catch (_: Exception) {
            Typeface.DEFAULT
        }
        val style = when {
            bold && italic -> Typeface.BOLD_ITALIC
            bold -> Typeface.BOLD
            italic -> Typeface.ITALIC
            else -> Typeface.NORMAL
        }
        val styled = if (style == Typeface.NORMAL) base else Typeface.create(base, style)
        typefaceCache[key] = styled
        return styled
    }

    fun familyFor(assetFile: String): String =
        fonts.firstOrNull { it.second == assetFile }?.first ?: assetFile.removeSuffix("-Regular.ttf")

    fun assetForFamily(family: String): String? =
        fonts.firstOrNull { it.first.equals(family, ignoreCase = true) }?.second

    fun indexOfAsset(assetFile: String): Int =
        fonts.indexOfFirst { it.second == assetFile }.coerceAtLeast(0)

    /**
     * Advance width of [text] in PDF points at [sizePt], using a shared Paint
     * (the Android counterpart of Qt `horizontalAdvance` at 100px, scaled).
     */
    fun measurePt(context: Context, assetFile: String, text: String, sizePt: Float, bold: Boolean, italic: Boolean): Float {
        if (text.isEmpty()) return 0f
        val paint = Paint().apply {
            typeface = typeface(context, assetFile, bold, italic)
            textSize = 100f * sizePt / 14f // scale-invariant: measured at 100pt-equivalent then ratioed below
            // simpler: measure at exactly sizePt*10 px and divide by 10
            textSize = sizePt * 10f
        }
        return paint.measureText(text) / 10f
    }
}

/** Live handwriting style (mirrors the Settings handwriting_* fields). */
data class WritingStyle(
    var fontAsset: String = InkSettings.DEFAULT_FONT_ASSET,
    var colorHex: String = "#1a3fb5",
    var sizePt: Float = 14f,
    var realism: Boolean = false,
    var bold: Boolean = false,
    var italic: Boolean = false,
    var underline: Boolean = false,
    var strikeout: Boolean = false,
    var highlightHex: String = "",
    var align: String = "left",
    var lineSpacing: Float = 1f,
) {
    val family: String get() = HandwritingFonts.familyFor(fontAsset)

    companion object {
        fun fromSettings(s: InkSettings) = WritingStyle(
            fontAsset = s.handwritingFont.ifBlank { InkSettings.DEFAULT_FONT_ASSET },
            colorHex = s.handwritingColor,
            sizePt = if (s.handwritingSize > 0f) s.handwritingSize else 14f,
            realism = s.handwritingRealism,
            bold = s.handwritingBold,
            italic = s.handwritingItalic,
            underline = s.handwritingUnderline,
            strikeout = s.handwritingStrikeout,
            highlightHex = s.handwritingHighlight,
            align = s.handwritingAlign,
            lineSpacing = s.handwritingLineSpacing,
        )
    }

    fun applyToSettings(s: InkSettings) {
        s.handwritingFont = fontAsset
        s.handwritingColor = colorHex
        if (s.handwritingPersistSize) s.handwritingSize = sizePt
        s.handwritingRealism = realism
        s.handwritingBold = bold
        s.handwritingItalic = italic
        s.handwritingUnderline = underline
        s.handwritingStrikeout = strikeout
        s.handwritingHighlight = highlightHex
        s.handwritingAlign = align
        s.handwritingLineSpacing = lineSpacing
    }
}
