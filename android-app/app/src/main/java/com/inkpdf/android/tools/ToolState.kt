package com.inkpdf.android.tools

/**
 * Tools, exactly the desktop TOOL_ACTIONS set (label + former PC key shown in
 * menus/help; on a phone the keys are replaced by the tool pill and, when a
 * physical keyboard is attached, still work).
 */
enum class Tool(
    val id: String,
    val label: String,
    val shortcutLabel: String,
    val icon: String,
) {
    SCROLL("scroll", "Scroll", "C", "scroll"),
    SELECT("select", "Select", "S", "select"),
    HIGHLIGHT("highlight", "Highlight", "H", "highlight"),
    UNDERLINE("underline", "Underline", "U", "highlight"),
    STRIKEOUT("strikeout", "Strikeout", "X", "highlight"),
    SQUIGGLY("squiggly", "Squiggly", "", "highlight"),
    DRAW("draw", "Draw", "D", "draw"),
    NOTE("note", "Note", "N", "note"),
    WRITE("write", "Write", "W", "write"),
    EDIT("edit", "Edit text", "E", "edit"),
    EYEDROPPER("eyedropper", "Eyedropper", "I", "eyedropper"),
    ERASER("eraser", "Eraser", "G", "eraser"),
    LINE("line", "Line", "", "shapes"),
    ARROW("arrow", "Arrow", "", "shapes"),
    RECT("rect", "Rectangle", "", "shapes"),
    ELLIPSE("ellipse", "Ellipse", "", "shapes"),
    FREETEXT("freetext", "Free text", "", "write"),
    STAMP("stamp", "Stamp", "", "marks");

    val isTextTool get() = this == WRITE || this == EDIT
    val isMarkup get() = this == HIGHLIGHT || this == UNDERLINE || this == STRIKEOUT || this == SQUIGGLY

    companion object {
        fun fromId(id: String): Tool = entries.firstOrNull { it.id == id } ?: SELECT

        /** The nine tools in the centred header pill, in PC order. */
        val pillTools = listOf(SCROLL, SELECT, HIGHLIGHT, DRAW, NOTE, WRITE, EDIT, EYEDROPPER, ERASER)
    }
}

enum class PageMode(val id: String, val label: String) {
    CONTINUOUS("continuous", "Continuous"),
    SINGLE("single", "Single page"),
    TWO("two", "Two pages"),
    BOOK("book", "Book view");

    companion object {
        fun fromId(id: String): PageMode = entries.firstOrNull { it.id == id } ?: CONTINUOUS
    }
}

enum class ColorMode(val id: String, val label: String) {
    NORMAL("normal", "Normal colors"),
    INVERT("invert", "Invert page colors"),
    SEPIA("sepia", "Sepia / paper");

    companion object {
        fun fromId(id: String): ColorMode = entries.firstOrNull { it.id == id } ?: NORMAL
    }
}

/** Approved stamps (label, PC MuPDF stamp code kept for sidecar compat, colour). */
data class StampKind(val label: String, val code: Int, val colorHex: String)

val STAMP_KINDS = listOf(
    StampKind("Approved", 0, "#15803d"),
    StampKind("Draft", 13, "#1a3fb5"),
    StampKind("Confidential", 2, "#c81e1e"),
    StampKind("Final", 6, "#15803d"),
    StampKind("For Comment", 7, "#b4640f"),
    StampKind("Not Approved", 9, "#c81e1e"),
)

/** Highlight palette from the desktop tool menus. */
val HIGHLIGHT_COLORS = listOf(
    "Yellow highlight" to "#ffe028",
    "Green highlight" to "#78eb78",
    "Pink highlight" to "#ff78be",
    "Blue highlight" to "#5ab4ff",
    "Orange highlight" to "#ffa03c",
)

/** Pen palette / widths from the desktop Draw menu. */
val PEN_COLORS = listOf(
    "Black ink" to "#141418",
    "Cobalt blue" to "#1a3fb5",
    "Crimson red" to "#dc3232",
    "Forest green" to "#15803d",
)
val PEN_WIDTHS = listOf(
    "Fine (1.0 pt)" to 1.0f,
    "Normal (2.0 pt)" to 2.0f,
    "Medium (3.5 pt)" to 3.5f,
    "Bold (5.5 pt)" to 5.5f,
)

/** Ink presets from the desktop Ink popover / toolbar swatches (Alt+1..5 on PC). */
val INK_PRESETS = listOf(
    "Blue" to "#1a3fb5",
    "Black" to "#111114",
    "Pencil" to "#55565c",
    "Red" to "#c81e1e",
    "Green" to "#15803d",
)

/** Text background shading menu from the desktop toolbar. */
val TEXT_HIGHLIGHT_CHOICES = listOf(
    "No background" to "",
    "Paper whiteout (mask underlying print)" to "#ffffff",
    "Soft yellow" to "#fff3a3",
    "Mint green" to "#d1fae5",
    "Sky blue" to "#dbeafe",
    "Rose pink" to "#fce7f3",
)

/** Symbol insert menu categories from the desktop toolbar (dates are added live). */
val SYMBOL_CATEGORIES = listOf(
    "Math & Science" to listOf("±", "×", "÷", "≈", "≠", "≤", "≥", "∞", "√", "∑", "∫", "Δ", "π", "Ω", "μ", "θ", "λ", "°"),
    "Arrows & Logic" to listOf("→", "←", "↑", "↓", "↔", "⇒", "⇔", "∴", "∵"),
    "Marks & Scripts" to listOf("✓", "✗", "★", "•", "—", "…", "⁰", "¹", "²", "³", "₀", "₁", "₂", "₃"),
)

val ZOOM_PRESETS = listOf(25, 50, 75, 100, 125, 150, 200, 300, 400)
