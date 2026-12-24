package com.inkpdf.android.ui.chrome

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.editor.HandwritingFonts
import com.inkpdf.android.tools.TEXT_HIGHLIGHT_CHOICES
import com.inkpdf.android.tools.Tool
import com.inkpdf.android.ui.icons.InkIcon
import com.inkpdf.android.viewmodel.ColorPickerRequest
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.viewmodel.Sheet
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Writing-format row (desktop second toolbar row): shown only in Write/Edit. */
@Composable
fun FormatBar(vm: MainViewModel, onSymbols: () -> Unit) {
    val theme = vm.theme
    val doc = vm.focusedDoc ?: return
    val context = LocalContext.current
    val style = vm.writingStyle
    val session = doc.writeSession
    var fontMenu by remember { mutableStateOf(false) }
    var alignMenu by remember { mutableStateOf(false) }
    var spacingMenu by remember { mutableStateOf(false) }
    var caseMenu by remember { mutableStateOf(false) }
    var shadingMenu by remember { mutableStateOf(false) }
    var symbolsMenu by remember { mutableStateOf(false) }

    fun requireSession(): Boolean {
        if (session == null && doc.editSession == null) {
            vm.flash("Tap a line in Write mode to type")
            return false
        }
        return true
    }

    Column {
        Box(Modifier.fillMaxWidth().height(1.dp).background(theme.border))
        Row(
            Modifier
                .fillMaxWidth()
                .background(theme.chrome)
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 6.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            // font combo
            Box {
                Surface(
                    shape = RoundedCornerShape(8.dp), color = theme.card,
                    border = androidx.compose.foundation.BorderStroke(1.dp, theme.borderStrong),
                    modifier = Modifier.clickable { fontMenu = true },
                ) {
                    Row(
                        Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            style.family,
                            style = TextStyle(
                                fontSize = 14.sp,
                                fontFamily = FontFamily(HandwritingFonts.typeface(context, style.fontAsset)),
                                color = theme.text,
                            ),
                            modifier = Modifier.width(96.dp),
                            maxLines = 1,
                        )
                        InkIcon("chevron_down", theme.muted, Modifier.size(16.dp))
                    }
                }
                DropdownMenu(expanded = fontMenu, onDismissRequest = { fontMenu = false }) {
                    HandwritingFonts.fonts.forEach { (family, asset) ->
                        DropdownMenuItem(
                            text = {
                                Text(
                                    family,
                                    style = TextStyle(
                                        fontSize = 16.sp,
                                        fontFamily = FontFamily(HandwritingFonts.typeface(context, asset)),
                                        color = theme.text,
                                    ),
                                )
                            },
                            onClick = {
                                vm.updateWritingStyle { it.fontAsset = asset }
                                fontMenu = false
                            },
                            trailingIcon = if (style.fontAsset == asset) {
                                { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                            } else null,
                        )
                    }
                }
            }
            Spacer(Modifier.width(6.dp))
            // A- size A+
            SmallTextButton("A−", theme) {
                vm.updateWritingStyle { it.sizePt = (it.sizePt - 1f).coerceIn(6f, 72f) }
            }
            var sizeText by remember(style.sizePt) { mutableStateOf("%.1f".format(style.sizePt)) }
            BasicTextField(
                value = sizeText,
                onValueChange = { v ->
                    sizeText = v
                    v.toFloatOrNull()?.let { vm.updateWritingStyle { s -> s.sizePt = it.coerceIn(6f, 72f) } }
                },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                keyboardActions = KeyboardActions(onDone = { sizeText = "%.1f".format(vm.writingStyle.sizePt) }),
                singleLine = true,
                textStyle = TextStyle(fontSize = 14.sp, color = theme.text, textAlign = TextAlign.Center),
                cursorBrush = SolidColor(theme.accent),
                modifier = Modifier
                    .width(52.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(theme.card)
                    .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
                    .padding(vertical = 7.dp, horizontal = 4.dp),
            )
            Text("pt", style = TextStyle(fontSize = 11.sp, color = theme.muted), modifier = Modifier.padding(end = 2.dp))
            SmallTextButton("A+", theme) {
                vm.updateWritingStyle { it.sizePt = (it.sizePt + 1f).coerceIn(6f, 72f) }
            }
            Spacer(Modifier.width(4.dp))
            // B I U S
            FormatToggle("bold", theme, style.bold) { vm.updateWritingStyle { it.bold = !it.bold } }
            FormatToggle("italic", theme, style.italic) { vm.updateWritingStyle { it.italic = !it.italic } }
            FormatToggle("underline", theme, style.underline) { vm.updateWritingStyle { it.underline = !it.underline } }
            FormatToggle("strikeout", theme, style.strikeout) { vm.updateWritingStyle { it.strikeout = !it.strikeout } }
            Spacer(Modifier.width(4.dp))
            // ink swatches
            FORMAT_INK_SWATCHES.forEach { (name, hex) ->
                val selected = style.colorHex.equals(hex, true)
                Box(
                    Modifier
                        .size(24.dp)
                        .clip(CircleShape)
                        .background(Color(android.graphics.Color.parseColor(hex)))
                        .border(if (selected) 2.dp else 1.dp, if (selected) theme.accent else theme.borderStrong, CircleShape)
                        .clickable { vm.updateWritingStyle { it.colorHex = hex } },
                    contentAlignment = Alignment.Center,
                ) { }
                Spacer(Modifier.width(4.dp))
            }
            SmallTextButton("+", theme) {
                vm.colorPicker = ColorPickerRequest("Ink color", style.colorHex) { hex ->
                    vm.updateWritingStyle { it.colorHex = hex }
                }
            }
            Spacer(Modifier.width(4.dp))
            // text highlight / whiteout shading
            Box {
                InkIconButton("highlight_fill", theme, onClick = { shadingMenu = true }, selected = style.highlightHex.isNotEmpty())
                DropdownMenu(expanded = shadingMenu, onDismissRequest = { shadingMenu = false }) {
                    TEXT_HIGHLIGHT_CHOICES.forEach { (label, hex) ->
                        DropdownMenuItem(
                            text = { Text(label) },
                            onClick = {
                                vm.updateWritingStyle { it.highlightHex = hex }
                                shadingMenu = false
                            },
                            leadingIcon = if (hex.isNotEmpty()) {
                                { Box(Modifier.size(18.dp).clip(CircleShape).background(Color(android.graphics.Color.parseColor(hex)))) }
                            } else null,
                            trailingIcon = if (style.highlightHex == hex) {
                                { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                            } else null,
                        )
                    }
                    DropdownMenuItem(text = { Text("Custom shading color…") },
                        onClick = {
                            shadingMenu = false
                            vm.colorPicker = ColorPickerRequest("Shading color", style.highlightHex.ifEmpty { "#ffffff" }) { hex ->
                                vm.updateWritingStyle { it.highlightHex = hex }
                            }
                        })
                }
            }
            // ink details sheet
            InkIconButton("ink", theme, onClick = { vm.sheet = Sheet.InkStyle })
            BarSeparator(theme)
            // alignment
            Box {
                InkIconButton("align_${style.align}", theme, onClick = { alignMenu = true })
                DropdownMenu(expanded = alignMenu, onDismissRequest = { alignMenu = false }) {
                    listOf("Align Left" to "left", "Align Center" to "center", "Align Right" to "right").forEach { (label, mode) ->
                        DropdownMenuItem(text = { Text(label) },
                            onClick = { vm.updateWritingStyle { it.align = mode }; alignMenu = false },
                            trailingIcon = if (style.align == mode) { { InkIcon("check", theme.accent, Modifier.size(18.dp)) } } else null)
                    }
                }
            }
            // line spacing
            Box {
                InkIconButton("line_spacing", theme, onClick = { spacingMenu = true })
                DropdownMenu(expanded = spacingMenu, onDismissRequest = { spacingMenu = false }) {
                    listOf(1.0f, 1.15f, 1.5f, 2.0f).forEach { mult ->
                        DropdownMenuItem(text = { Text("${"%.2g".format(mult)}× spacing") },
                            onClick = { vm.updateWritingStyle { it.lineSpacing = mult }; spacingMenu = false },
                            trailingIcon = if (style.lineSpacing == mult) { { InkIcon("check", theme.accent, Modifier.size(18.dp)) } } else null)
                    }
                }
            }
            InkIconButton("bullet_list", theme, onClick = {
                if (requireSession()) session?.applyListMode("bullet")?.also { session.layout(context) }
            })
            InkIconButton("number_list", theme, onClick = {
                if (requireSession()) session?.applyListMode("number")?.also { session.layout(context) }
            })
            // case
            Box {
                SmallTextButton("Aa", theme) { caseMenu = true }
                DropdownMenu(expanded = caseMenu, onDismissRequest = { caseMenu = false }) {
                    listOf(
                        "Sentence case" to "sentence", "lowercase" to "lower", "UPPERCASE" to "upper",
                        "Capitalize Each Word" to "title", "tOGGLE cASE" to "toggle",
                    ).forEach { (label, mode) ->
                        DropdownMenuItem(text = { Text(label) },
                            onClick = {
                                if (requireSession()) session?.applyCase(mode)?.also { session.layout(context) }
                                caseMenu = false
                            })
                    }
                }
            }
            InkIconButton("clear_format", theme, onClick = {
                vm.updateWritingStyle {
                    it.bold = false; it.italic = false; it.underline = false
                    it.strikeout = false; it.highlightHex = ""; it.align = "left"; it.lineSpacing = 1f
                }
                vm.flash("Formatting cleared")
            })
            // symbol insert (date + categories) — phone sheet instead of nested menus
            Box {
                InkIconButton("symbol", theme, onClick = { symbolsMenu = true })
                DropdownMenu(expanded = symbolsMenu, onDismissRequest = { symbolsMenu = false }) {
                    val today = LocalDate.now()
                    listOf(
                        today.format(DateTimeFormatter.ofPattern("yyyy-MM-dd", Locale.US)),
                        today.format(DateTimeFormatter.ofPattern("dd MMM yyyy", Locale.US)),
                        today.format(DateTimeFormatter.ofPattern("dd/MM/yyyy", Locale.US)),
                    ).forEach { label ->
                        DropdownMenuItem(text = { Text(label) },
                            onClick = { insertSymbol(vm, doc, label, context); symbolsMenu = false })
                    }
                    DropdownMenuItem(text = { Text("More symbols…") },
                        onClick = { symbolsMenu = false; onSymbols() })
                }
            }
            // phone replacements for Tab / Esc / Enter with no physical keyboard
            if (session != null) {
                SmallTextButton("⤓ Next", theme) {
                    session.jumpBlock(context, forward = true, tapX = 0f, tapY = 0f)
                }
                DoneButton(theme) { vm.endWriteSession(doc, commit = true) }
            }
            if (doc.editSession != null) {
                SmallTextButton("✕", theme) {
                    doc.editSession = null
                    vm.flash("Edit cancelled")
                }
                DoneButton(theme) { vm.commitEditSession(doc) }
            }
        }
    }
}

@Composable
private fun SmallTextButton(label: String, theme: com.inkpdf.android.theme.InkTheme, onClick: () -> Unit) {
    Box(
        Modifier
            .height(36.dp)
            .clip(RoundedCornerShape(8.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 8.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(label, style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = theme.text))
    }
}

@Composable
private fun FormatToggle(iconName: String, theme: com.inkpdf.android.theme.InkTheme, checked: Boolean, onClick: () -> Unit) {
    Box(
        Modifier
            .size(36.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(if (checked) theme.accentSoft else Color.Transparent)
            .then(if (checked) Modifier.border(1.dp, theme.accentSoftBorder, RoundedCornerShape(8.dp)) else Modifier)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        InkIcon(iconName, if (checked) theme.accent else theme.text, Modifier.size(19.dp))
    }
}

@Composable
private fun DoneButton(theme: com.inkpdf.android.theme.InkTheme, onClick: () -> Unit) {
    Spacer(Modifier.width(6.dp))
    Box(
        Modifier
            .height(36.dp)
            .clip(RoundedCornerShape(999.dp))
            .background(theme.accent)
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp),
        contentAlignment = Alignment.Center,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            InkIcon("check", theme.accentText, Modifier.size(16.dp))
            Spacer(Modifier.width(4.dp))
            Text("Done", style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = theme.accentText))
        }
    }
}

fun insertSymbol(
    vm: MainViewModel,
    doc: com.inkpdf.android.viewmodel.DocumentState,
    text: String,
    context: android.content.Context,
) {
    val session = doc.writeSession
    if (session != null) {
        session.insert(context, text)
        return
    }
    // PC behaviour: copy to clipboard when not typing
    val ctx = vm.getApplication<android.app.Application>()
    val clipboard = ctx.getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
    clipboard.setPrimaryClip(android.content.ClipData.newPlainText("InkPDF symbol", text))
    vm.flash("Copied '$text' to clipboard (click a line in Write mode to insert directly)")
}
