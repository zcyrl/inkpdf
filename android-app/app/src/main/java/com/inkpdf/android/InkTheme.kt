package com.inkpdf.android

import androidx.compose.ui.graphics.Color
import org.json.JSONObject

/** One desktop palette (inkipdf/ui_theme.py), sent by the engine. */
class InkTheme(values: JSONObject?) {
    private val values = values ?: JSONObject()

    /** The fallbacks are Light Mocha, for the moment before the engine answers. */
    private fun color(name: String, fallback: Long): Color =
        values.text(name)?.let(::parseColor)?.let { Color(it) } ?: Color(fallback)

    val id = this.values.optString("id", "light-mocha")
    val name: String = this.values.optString("name", "Light Mocha")
    val dark = this.values.optBoolean("dark")
    val dialog = color("dialog_bg", 0xFFF5F2EA)
    val chrome = color("chrome", 0xCAF1EDE3)
    val hover = color("chrome_hover", 0x1A9A6B2F)
    val pressed = color("chrome_active", 0x2E9A6B2F)
    val panel = color("panel", 0xDAF5F2EA)
    val card = color("card", 0xE0FFFDF8)
    val border = color("border", 0x3EA0927C)
    val borderStrong = color("border_strong", 0x6E8C7E68)
    val glassEdge = color("glass_edge", 0xAFFFFFFF)
    val text = color("text", 0xFF363026)
    val muted = color("muted", 0xFF746A5A)
    val tabIdle = color("tab_idle", 0x7AFFFDF8)
    val tabActive = color("tab_active", 0xF2FFFDF8)
    val accent = color("accent", 0xFF9A6B2F)
    val accentText = color("accent_text", 0xFFFFF8EC)
    val accentSoft = color("accent_soft", 0x269A6B2F)
    val accentSoftBorder = color("accent_soft_border", 0x769A6B2F)
    val canvas = color("canvas", 0xBAE8E2D3)
    val paper = color("page_placeholder", 0xFFFAF8F2)
    val thumb = color("thumb", 0xFFE3DCCA)
    val thumbText = color("thumb_text", 0xFF8B8070)
    val timerBack = color("timer_bg", 0xE43A3125)
    val timerBorder = color("timer_border", 0xFF6B5D48)
    val timerText = color("timer_text", 0xFFF7F1E5)
}
