package com.inkpdf.android.theme

import androidx.compose.ui.graphics.Color

/**
 * One complete UI palette — tokens ported 1:1 from the desktop
 * `inkipdf/ui_theme.py` (same ids, names and rgba values). New themes are data.
 */
data class InkTheme(
    val id: String,
    val name: String,
    val dark: Boolean,
    val window: Color,
    val dialogBg: Color,
    val chrome: Color,
    val chromeFade: Color,
    val chromeHover: Color,
    val chromeActive: Color,
    val panel: Color,
    val card: Color,
    val border: Color,
    val borderStrong: Color,
    val glassEdge: Color,
    val text: Color,
    val muted: Color,
    val tabIdle: Color,
    val tabHover: Color,
    val tabActive: Color,
    val accent: Color,
    val accentText: Color,
    val accentSoft: Color,
    val accentSoftBorder: Color,
    val canvas: Color,
    val pagePlaceholder: Color,
    val thumb: Color,
    val thumbText: Color,
    val timerBg: Color,
    val timerBorder: Color,
    val timerText: Color,
)

/** Parse `#RRGGBB`, `#AARRGGBB` or CSS `rgba(r,g,b,a)` the same way the PC app does. */
fun parseColor(value: String): Color {
    val v = value.trim()
    if (v.startsWith("rgba")) {
        val parts = v.substringAfter("(").substringBefore(")").split(",").map { it.trim() }
        val r = parts[0].toInt(); val g = parts[1].toInt(); val b = parts[2].toInt()
        val a = if (parts.size > 3) {
            val raw = parts[3]
            if (raw.contains(".")) (raw.toFloat() * 255f).toInt() else raw.toInt()
        } else 255
        return Color(r, g, b, a.coerceIn(0, 255))
    }
    if (v.startsWith("#")) {
        val hex = v.substring(1)
        return when (hex.length) {
            6 -> Color(
                hex.substring(0, 2).toInt(16),
                hex.substring(2, 4).toInt(16),
                hex.substring(4, 6).toInt(16),
            )
            8 -> Color(
                hex.substring(2, 4).toInt(16),
                hex.substring(4, 6).toInt(16),
                hex.substring(6, 8).toInt(16),
                hex.substring(0, 2).toInt(16),
            )
            else -> Color.Black
        }
    }
    return Color.Black
}

private fun t(
    id: String, name: String, dark: Boolean,
    window: String, dialogBg: String, chrome: String, chromeFade: String,
    chromeHover: String, chromeActive: String, panel: String, card: String,
    border: String, borderStrong: String, glassEdge: String, text: String, muted: String,
    tabIdle: String, tabHover: String, tabActive: String,
    accent: String, accentText: String, accentSoft: String, accentSoftBorder: String,
    canvas: String, pagePlaceholder: String, thumb: String, thumbText: String,
    timerBg: String, timerBorder: String, timerText: String,
) = InkTheme(
    id, name, dark,
    parseColor(window), parseColor(dialogBg), parseColor(chrome), parseColor(chromeFade),
    parseColor(chromeHover), parseColor(chromeActive), parseColor(panel), parseColor(card),
    parseColor(border), parseColor(borderStrong), parseColor(glassEdge), parseColor(text),
    parseColor(muted), parseColor(tabIdle), parseColor(tabHover), parseColor(tabActive),
    parseColor(accent), parseColor(accentText), parseColor(accentSoft), parseColor(accentSoftBorder),
    parseColor(canvas), parseColor(pagePlaceholder), parseColor(thumb), parseColor(thumbText),
    parseColor(timerBg), parseColor(timerBorder), parseColor(timerText),
)

val LIGHT_MOCHA = t(
    "light-mocha", "Light Mocha", false,
    "rgba(245,242,234,212)", "#f5f2ea", "rgba(241,237,227,202)", "rgba(241,237,227,156)",
    "rgba(154,107,47,26)", "rgba(154,107,47,46)", "rgba(245,242,234,218)", "rgba(255,253,248,224)",
    "rgba(160,146,124,62)", "rgba(140,126,104,110)", "rgba(255,255,255,175)", "#363026", "#746a5a",
    "rgba(255,253,248,122)", "rgba(255,253,248,182)", "rgba(255,253,248,242)",
    "#9a6b2f", "#fff8ec", "rgba(154,107,47,38)", "rgba(154,107,47,118)",
    "rgba(232,226,211,186)", "#faf8f2", "#e3dcca", "#8b8070",
    "rgba(58,49,37,228)", "#5c5140", "#f4ecdc",
)

val LIGHT = t(
    "light", "Light", false,
    "rgba(250,251,253,214)", "#ffffff", "rgba(247,248,250,202)", "rgba(247,248,250,154)",
    "rgba(53,87,165,22)", "rgba(53,87,165,42)", "rgba(247,248,250,218)", "rgba(255,255,255,228)",
    "rgba(140,146,160,62)", "rgba(130,136,150,110)", "rgba(255,255,255,195)", "#2c2c30", "#72737e",
    "rgba(255,255,255,120)", "rgba(255,255,255,182)", "rgba(255,255,255,242)",
    "#3557a5", "#ffffff", "rgba(53,87,165,34)", "rgba(53,87,165,115)",
    "rgba(230,231,234,184)", "#fafafa", "#e4e4e6", "#8a8a92",
    "rgba(44,44,52,228)", "#4a4a56", "#f2f2f6",
)

val DARK_MOCHA = t(
    "dark-mocha", "Dark Mocha", true,
    "rgba(34,29,24,214)", "#26211c", "rgba(38,33,28,218)", "rgba(38,33,28,182)",
    "rgba(237,228,212,26)", "rgba(237,228,212,46)", "rgba(42,37,32,220)", "rgba(58,51,43,222)",
    "rgba(237,228,212,38)", "rgba(237,228,212,68)", "rgba(255,244,226,40)", "#ede4d4", "#b8ab96",
    "rgba(28,24,20,148)", "rgba(56,49,41,188)", "rgba(74,65,55,238)",
    "#c89b5e", "#241d14", "rgba(200,155,94,48)", "rgba(200,155,94,130)",
    "rgba(26,22,18,178)", "#f7f4ec", "#352f28", "#a39681",
    "rgba(21,18,14,228)", "#4a4132", "#ede4d4",
)

val DARK = t(
    "dark", "Dark", true,
    "rgba(24,25,31,212)", "#1a1b20", "rgba(26,28,36,218)", "rgba(26,28,36,182)",
    "rgba(255,255,255,24)", "rgba(255,255,255,44)", "rgba(30,31,38,220)", "rgba(44,46,56,222)",
    "rgba(255,255,255,34)", "rgba(255,255,255,64)", "rgba(255,255,255,40)", "#e8e8ee", "#aaaab8",
    "rgba(18,19,25,148)", "rgba(42,44,56,188)", "rgba(58,62,76,238)",
    "#5b86ea", "#ffffff", "rgba(91,134,234,50)", "rgba(91,134,234,136)",
    "rgba(18,19,24,176)", "#faf9f6", "#2a2b33", "#9a9aa8",
    "rgba(18,19,23,228)", "#3d3f4c", "#e8e8ee",
)

val NORD = t(
    "nord", "Nord", true,
    "rgba(44,50,62,214)", "#2e3440", "rgba(46,53,66,218)", "rgba(46,53,66,182)",
    "rgba(236,239,244,26)", "rgba(236,239,244,44)", "rgba(47,54,67,220)", "rgba(62,71,88,222)",
    "rgba(236,239,244,34)", "rgba(236,239,244,62)", "rgba(236,239,244,40)", "#eceff4", "#b5bfd0",
    "rgba(35,40,50,148)", "rgba(56,65,81,188)", "rgba(72,82,102,238)",
    "#81a1c1", "#2e3440", "rgba(129,161,193,52)", "rgba(129,161,193,136)",
    "rgba(37,42,52,180)", "#fafbfc", "#3a4252", "#a9b4c5",
    "rgba(36,42,51,228)", "#4e586a", "#eceff4",
)

val SEPIA_PAPER = t(
    "sepia-paper", "Sepia Paper", false,
    "rgba(244,236,219,212)", "#f4ecdb", "rgba(236,223,198,204)", "rgba(236,223,198,156)",
    "rgba(176,95,46,24)", "rgba(176,95,46,42)", "rgba(244,236,219,218)", "rgba(252,247,236,224)",
    "rgba(165,144,108,64)", "rgba(155,134,98,112)", "rgba(255,251,242,175)", "#453823", "#7f6f51",
    "rgba(252,247,236,120)", "rgba(252,247,236,180)", "rgba(252,247,236,240)",
    "#b05f2e", "#fff6ea", "rgba(176,95,46,36)", "rgba(176,95,46,118)",
    "rgba(227,213,184,186)", "#faf6ea", "#e2d3b4", "#8f7f5f",
    "rgba(61,47,29,228)", "#6b5838", "#f7efdd",
)

val THEMES: Map<String, InkTheme> = listOf(
    LIGHT_MOCHA, LIGHT, DARK_MOCHA, DARK, NORD, SEPIA_PAPER,
).associateBy { it.id }

fun getTheme(id: String): InkTheme = THEMES[id] ?: LIGHT_MOCHA

/** Compose MaterialTheme colour scheme derived from an InkTheme (dialogs, menus). */
fun inkColorScheme(theme: InkTheme): androidx.compose.material3.ColorScheme {
    val dark = theme.dark
    return androidx.compose.material3.darkColorScheme(
        primary = theme.accent, onPrimary = theme.accentText,
        background = theme.dialogBg, onBackground = theme.text,
        surface = theme.panel, onSurface = theme.text,
        surfaceVariant = theme.card, onSurfaceVariant = theme.muted,
        outline = theme.borderStrong,
        error = Color(0xFFD64545), onError = Color.White,
    ).let { if (dark) it else it }
}
