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
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.editor.HandwritingFonts
import com.inkpdf.android.pdf.hexToRgb
import com.inkpdf.android.theme.InkTheme
import com.inkpdf.android.tools.HIGHLIGHT_COLORS
import com.inkpdf.android.tools.INK_PRESETS
import com.inkpdf.android.tools.PEN_COLORS
import com.inkpdf.android.tools.PEN_WIDTHS
import com.inkpdf.android.tools.STAMP_KINDS
import com.inkpdf.android.tools.TEXT_HIGHLIGHT_CHOICES
import com.inkpdf.android.tools.Tool
import com.inkpdf.android.ui.icons.InkIcon
import com.inkpdf.android.viewmodel.ColorPickerRequest
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.viewmodel.Sheet

@Composable
fun InkIconButton(
    name: String,
    theme: InkTheme,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    selected: Boolean = false,
    contentDescription: String? = null,
) {
    Box(
        modifier
            .size(40.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(if (selected) theme.accentSoft else Color.Transparent)
            .then(if (selected) Modifier.border(1.dp, theme.accentSoftBorder, RoundedCornerShape(8.dp)) else Modifier)
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        InkIcon(
            name,
            color = if (!enabled) theme.muted.copy(alpha = 0.5f)
            else if (selected) theme.accent else theme.text,
            modifier = Modifier.size(21.dp),
        )
    }
}

@Composable
fun BarSeparator(theme: InkTheme) {
    Box(
        Modifier
            .width(1.dp)
            .height(22.dp)
            .background(theme.border)
    )
}

/** Top header: the desktop header bar, reflowed for a phone width. */
@Composable
fun HeaderBar(vm: MainViewModel) {
    val theme = vm.theme
    val doc = vm.focusedDoc
    var themeMenuOpen by remember { mutableStateOf(false) }
    var overflowOpen by remember { mutableStateOf(false) }
    Row(
        Modifier
            .fillMaxWidth()
            .background(theme.chrome)
            .padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        InkIconButton("menu", theme, onClick = { vm.sheet = Sheet.AppMenu })
        InkIconButton("sidebar", theme, onClick = { vm.toggleSidebar() }, selected = vm.sidebarOpen)
        InkIconButton("undo", theme, enabled = doc?.undo?.canUndo == true,
            onClick = { doc?.let { vm.undo(it) } })
        InkIconButton("redo", theme, enabled = doc?.undo?.canRedo == true,
            onClick = { doc?.let { vm.redo(it) } })
        Box(Modifier.weight(1f), contentAlignment = Alignment.Center) {
            Text(
                text = if (doc == null) "InkPDF" else doc.displayName + if (doc.isDirty) " •" else "",
                style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = theme.text),
                maxLines = 1, overflow = TextOverflow.Ellipsis,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(horizontal = 4.dp),
            )
        }
        InkIconButton("find", theme, enabled = doc != null, selected = vm.findVisible,
            onClick = { vm.findVisible = !vm.findVisible })
        Box {
            InkIconButton("theme", theme, onClick = { themeMenuOpen = true })
            DropdownMenu(expanded = themeMenuOpen, onDismissRequest = { themeMenuOpen = false }) {
                com.inkpdf.android.theme.THEMES.values.forEach { t ->
                    DropdownMenuItem(
                        text = { Text(t.name) },
                        onClick = { vm.applyThemeChoice(t.id); themeMenuOpen = false },
                        trailingIcon = if (t.id == vm.settings.theme) {
                            { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                        } else null,
                    )
                }
            }
        }
        Box {
            InkIconButton("more", theme, onClick = { overflowOpen = true })
            DropdownMenu(expanded = overflowOpen, onDismissRequest = { overflowOpen = false }) {
                DropdownMenuItem(text = { Text("Open…") }, leadingIcon = { InkIcon("open", theme.text, Modifier.size(20.dp)) },
                    onClick = { vm.requestOpenFile?.invoke(); overflowOpen = false })
                DropdownMenuItem(text = { Text("Save") }, leadingIcon = { InkIcon("save", theme.text, Modifier.size(20.dp)) },
                    onClick = { doc?.let { vm.saveCurrentRequest() }; overflowOpen = false })
                DropdownMenuItem(text = { Text("Exam timer") }, leadingIcon = { InkIcon("timer", theme.text, Modifier.size(20.dp)) },
                    onClick = { vm.sheet = Sheet.Timer; overflowOpen = false })
                DropdownMenuItem(text = { Text("Mark scheme side by side…") }, leadingIcon = { InkIcon("split", theme.text, Modifier.size(20.dp)) },
                    onClick = { vm.requestMarkScheme?.invoke(); overflowOpen = false })
                DropdownMenuItem(
                    text = { Text(if (doc?.showAnswers != false) "Hide written answers" else "Show written answers") },
                    leadingIcon = { InkIcon(if (doc?.showAnswers != false) "eye_off" else "eye", theme.text, Modifier.size(20.dp)) },
                    onClick = { doc?.let { vm.toggleAnswers(it) }; overflowOpen = false })
                DropdownMenuItem(text = { Text("Command palette…") }, leadingIcon = { InkIcon("command", theme.text, Modifier.size(20.dp)) },
                    onClick = { vm.sheet = Sheet.CommandPalette; overflowOpen = false })
                DropdownMenuItem(text = { Text("Presentation") }, leadingIcon = { InkIcon("fullscreen", theme.text, Modifier.size(20.dp)) },
                    onClick = { vm.togglePresentation(doc); overflowOpen = false })
                DropdownMenuItem(text = { Text("Settings…") }, leadingIcon = { InkIcon("settings", theme.text, Modifier.size(20.dp)) },
                    onClick = { vm.sheet = Sheet.Settings; overflowOpen = false })
            }
        }
    }
    Box(Modifier.fillMaxWidth().height(1.dp).background(theme.border))
}

/** The centred tool pill from the desktop header, as a scrollable phone row. */
@Composable
fun ToolPillRow(vm: MainViewModel) {
    val theme = vm.theme
    val doc = vm.focusedDoc ?: return
    var highlightMenu by remember { mutableStateOf(false) }
    var penMenu by remember { mutableStateOf(false) }
    var shapesMenu by remember { mutableStateOf(false) }
    var stampMenu by remember { mutableStateOf(false) }
    Row(
        Modifier
            .fillMaxWidth()
            .background(theme.chrome)
            .horizontalScroll(rememberScrollState())
            .padding(horizontal = 6.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Surface(
            shape = RoundedCornerShape(999.dp),
            color = theme.chromeHover,
            border = androidx.compose.foundation.BorderStroke(1.dp, theme.glassEdge),
        ) {
            Row(Modifier.padding(horizontal = 4.dp, vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                for (tool in Tool.pillTools) {
                    Box {
                        InkIconButton(tool.icon, theme,
                            selected = doc.tool == tool,
                            onClick = { vm.setTool(doc, tool) })
                        if (tool == Tool.HIGHLIGHT) {
                            Box(
                                Modifier
                                    .align(Alignment.BottomEnd)
                                    .offset(x = (-2).dp, y = (-2).dp)
                                    .size(16.dp)
                                    .clip(CircleShape)
                                    .clickable { highlightMenu = true },
                                contentAlignment = Alignment.Center,
                            ) {
                                InkIcon("chevron_down", theme.muted, Modifier.size(12.dp))
                            }
                            DropdownMenu(expanded = highlightMenu, onDismissRequest = { highlightMenu = false }) {
                                HIGHLIGHT_COLORS.forEach { (label, hex) ->
                                    DropdownMenuItem(
                                        text = { Text(label) },
                                        onClick = {
                                            vm.setHighlightColor(hex)
                                            vm.setTool(doc, Tool.HIGHLIGHT)
                                            highlightMenu = false
                                        },
                                        leadingIcon = {
                                            Box(Modifier.size(18.dp).clip(CircleShape).background(Color(android.graphics.Color.parseColor(hex))))
                                        },
                                        trailingIcon = if (vm.settings.highlightColor.equals(hex, true)) {
                                            { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                                        } else null,
                                    )
                                }
                                DropdownMenuItem(text = { Text("Underline tool (U)") },
                                    onClick = { vm.setTool(doc, Tool.UNDERLINE); highlightMenu = false })
                                DropdownMenuItem(text = { Text("Strikeout tool (X)") },
                                    onClick = { vm.setTool(doc, Tool.STRIKEOUT); highlightMenu = false })
                                DropdownMenuItem(text = { Text("Squiggly tool") },
                                    onClick = { vm.setTool(doc, Tool.SQUIGGLY); highlightMenu = false })
                            }
                        }
                        if (tool == Tool.DRAW) {
                            Box(
                                Modifier
                                    .align(Alignment.BottomEnd)
                                    .offset(x = (-2).dp, y = (-2).dp)
                                    .size(16.dp)
                                    .clip(CircleShape)
                                    .clickable { penMenu = true },
                                contentAlignment = Alignment.Center,
                            ) {
                                InkIcon("chevron_down", theme.muted, Modifier.size(12.dp))
                            }
                            DropdownMenu(expanded = penMenu, onDismissRequest = { penMenu = false }) {
                                PEN_COLORS.forEach { (label, hex) ->
                                    DropdownMenuItem(
                                        text = { Text(label) },
                                        onClick = {
                                            vm.setPenColor(hex); vm.setTool(doc, Tool.DRAW); penMenu = false
                                        },
                                        leadingIcon = {
                                            Box(Modifier.size(18.dp).clip(CircleShape).background(Color(android.graphics.Color.parseColor(hex))))
                                        },
                                        trailingIcon = if (vm.settings.penColor.equals(hex, true)) {
                                            { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                                        } else null,
                                    )
                                }
                                DropdownMenuItem(text = { Text("Custom pen color…") },
                                    onClick = {
                                        penMenu = false
                                        vm.colorPicker = ColorPickerRequest("Pen color", vm.settings.penColor) { hex ->
                                            vm.setPenColor(hex); vm.setTool(doc, Tool.DRAW)
                                        }
                                    })
                                PEN_WIDTHS.forEach { (label, w) ->
                                    DropdownMenuItem(
                                        text = { Text(label) },
                                        onClick = { vm.setPenWidth(w); penMenu = false },
                                        trailingIcon = if (vm.settings.penWidth == w) {
                                            { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                                        } else null,
                                    )
                                }
                            }
                        }
                    }
                }
                BarSeparator(theme)
                Box {
                    InkIconButton("shapes", theme, selected = doc.tool in listOf(Tool.LINE, Tool.ARROW, Tool.RECT, Tool.ELLIPSE),
                        onClick = { shapesMenu = true })
                    DropdownMenu(expanded = shapesMenu, onDismissRequest = { shapesMenu = false }) {
                        listOf("Line" to Tool.LINE, "Arrow" to Tool.ARROW, "Rectangle" to Tool.RECT, "Ellipse" to Tool.ELLIPSE)
                            .forEach { (label, t) ->
                                DropdownMenuItem(text = { Text(label) },
                                    onClick = { vm.setTool(doc, t); shapesMenu = false },
                                    trailingIcon = if (doc.tool == t) {
                                        { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                                    } else null)
                            }
                    }
                }
                Box {
                    InkIconButton("stamp", theme, selected = doc.tool == Tool.STAMP,
                        onClick = { stampMenu = true })
                    DropdownMenu(expanded = stampMenu, onDismissRequest = { stampMenu = false }) {
                        STAMP_KINDS.forEach { kind ->
                            DropdownMenuItem(
                                text = { Text(kind.label) },
                                onClick = {
                                    vm.setStampKind(kind.code); vm.setTool(doc, Tool.STAMP); stampMenu = false
                                },
                                leadingIcon = {
                                    Box(Modifier.size(18.dp).clip(CircleShape)
                                        .background(Color(android.graphics.Color.parseColor(kind.colorHex))))
                                },
                                trailingIcon = if (vm.settings.stampKind == kind.code) {
                                    { InkIcon("check", theme.accent, Modifier.size(18.dp)) }
                                } else null,
                            )
                        }
                    }
                }
            }
        }
    }
}

/** Floating oval document tabs (desktop tab bar, phone-sized). */
@Composable
fun TabsRow(vm: MainViewModel) {
    val theme = vm.theme
    if (vm.tabs.isEmpty()) return
    LazyRow(
        Modifier
            .fillMaxWidth()
            .background(Color.Transparent)
            .padding(horizontal = 8.dp, vertical = 3.dp),
    ) {
        itemsIndexed(vm.tabs) { index, doc ->
            val selected = index == vm.activeTabIndex
            Surface(
                shape = RoundedCornerShape(999.dp),
                color = if (selected) theme.tabActive else theme.tabIdle,
                border = androidx.compose.foundation.BorderStroke(
                    1.dp, if (selected) theme.accentSoftBorder else theme.border),
                modifier = Modifier
                    .padding(end = 6.dp)
                    .clickable { vm.selectTab(index) },
            ) {
                Row(
                    Modifier.padding(start = 12.dp, end = 4.dp, top = 5.dp, bottom = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        doc.displayName,
                        style = TextStyle(
                            fontSize = 12.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            color = if (selected) theme.text else theme.muted,
                        ),
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.width(110.dp),
                    )
                    Box(
                        Modifier
                            .size(20.dp)
                            .clip(CircleShape)
                            .clickable { vm.closeTab(index) },
                        contentAlignment = Alignment.Center,
                    ) {
                        InkIcon("close", theme.muted, Modifier.size(13.dp))
                    }
                }
            }
        }
        item {
            Surface(
                shape = RoundedCornerShape(999.dp),
                color = theme.tabIdle,
                border = androidx.compose.foundation.BorderStroke(1.dp, theme.border),
                modifier = Modifier.clickable { vm.requestOpenFile?.invoke() },
            ) {
                Box(Modifier.padding(horizontal = 10.dp, vertical = 7.dp)) {
                    InkIcon("plus", theme.muted, Modifier.size(16.dp))
                }
            }
        }
    }
}

/** Bottom status bar: status text | word count, mode | ‹ page › − zoom +. */
@Composable
fun StatusBar(vm: MainViewModel) {
    val theme = vm.theme
    val doc = vm.focusedDoc
    var zoomMenu by remember { mutableStateOf(false) }
    Column {
        Box(Modifier.fillMaxWidth().height(1.dp).background(theme.border))
        Row(
            Modifier
                .fillMaxWidth()
                .background(theme.chrome)
                .padding(horizontal = 6.dp, vertical = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val statusText = vm.message ?: doc?.let {
                "${it.tool.label} · ${it.pageMode.label.lowercase()}"
            } ?: "No document"
            Text(
                statusText,
                style = TextStyle(fontSize = 12.sp, color = theme.muted),
                maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            val pdfWords = doc?.wordsCache?.values?.sumOf { it.size } ?: 0
            if (pdfWords > 0) {
                Text(
                    "$pdfWords w",
                    style = TextStyle(fontSize = 12.sp, color = theme.muted),
                    modifier = Modifier
                        .clip(RoundedCornerShape(7.dp))
                        .clickable { vm.sheet = Sheet.WordCount }
                        .padding(horizontal = 6.dp, vertical = 6.dp),
                )
            }
            if (doc != null) {
                IconButton(onClick = { vm.previousPage(doc) }, modifier = Modifier.size(36.dp)) {
                    InkIcon("chevron_left", theme.text, Modifier.size(20.dp))
                }
                Text(
                    "${doc.currentPage + 1} / ${maxOf(1, doc.pageCount)}",
                    style = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.Medium, color = theme.text),
                    modifier = Modifier
                        .width(64.dp)
                        .clip(RoundedCornerShape(7.dp))
                        .clickable { vm.sheet = Sheet.GotoPage }
                        .padding(vertical = 8.dp),
                    textAlign = TextAlign.Center,
                )
                IconButton(onClick = { vm.nextPage(doc) }, modifier = Modifier.size(36.dp)) {
                    InkIcon("chevron_right", theme.text, Modifier.size(20.dp))
                }
                IconButton(onClick = { vm.zoomOut(doc) }, modifier = Modifier.size(36.dp)) {
                    InkIcon("minus", theme.text, Modifier.size(18.dp))
                }
                Box {
                    Text(
                        "${vm.zoomPercent(doc)}%",
                        style = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.Medium, color = theme.text),
                        modifier = Modifier
                            .width(52.dp)
                            .clip(RoundedCornerShape(7.dp))
                            .clickable { zoomMenu = true }
                            .padding(vertical = 8.dp),
                        textAlign = TextAlign.Center,
                    )
                    DropdownMenu(expanded = zoomMenu, onDismissRequest = { zoomMenu = false }) {
                        listOf(25, 50, 75, 100, 125, 150, 200, 300, 400).forEach { pct ->
                            DropdownMenuItem(
                                text = { Text("$pct%") },
                                onClick = { vm.setZoomPreset(doc, pct); zoomMenu = false },
                            )
                        }
                        DropdownMenuItem(text = { Text("Fit width") },
                            onClick = { vm.fitWidth(doc); zoomMenu = false })
                        DropdownMenuItem(text = { Text("Fit page") },
                            onClick = { vm.fitPage(doc); zoomMenu = false })
                        DropdownMenuItem(text = { Text("Actual size") },
                            onClick = { vm.zoomReset(doc); zoomMenu = false })
                    }
                }
                IconButton(onClick = { vm.zoomIn(doc) }, modifier = Modifier.size(36.dp)) {
                    InkIcon("plus", theme.text, Modifier.size(18.dp))
                }
            }
        }
    }
}

/** Find bar — bottom-anchored on phones so it sits above the keyboard. */
@Composable
fun FindBar(vm: MainViewModel) {
    val theme = vm.theme
    val doc = vm.focusedDoc ?: return
    var query by remember(doc.id, vm.findQueryRequest) { mutableStateOf(vm.findQueryRequest ?: doc.searchQuery) }
    val total = doc.searchHits.size
    val current = if (total == 0) 0 else doc.searchIndex + 1
    Surface(
        shape = RoundedCornerShape(14.dp),
        color = theme.panel,
        border = androidx.compose.foundation.BorderStroke(1.dp, theme.borderStrong),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 6.dp),
    ) {
        Row(
            Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            BasicTextField(
                value = query,
                onValueChange = { query = it },
                textStyle = TextStyle(fontSize = 15.sp, color = theme.text),
                cursorBrush = SolidColor(theme.accent),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Text, imeAction = androidx.compose.ui.text.input.ImeAction.Next),
                keyboardActions = KeyboardActions(onNext = { if (query.isNotBlank()) vm.runSearch(doc, query, vm.findCase, vm.findWhole) }),
                singleLine = true,
                modifier = Modifier.weight(1f),
                decorationBox = { inner ->
                    Box {
                        if (query.isEmpty()) {
                            Text("Search in document", style = TextStyle(fontSize = 15.sp, color = theme.muted))
                        }
                        inner()
                    }
                },
            )
            ToggleChip("Aa", vm.findCase, theme) {
                vm.findCase = !vm.findCase
                if (query.isNotBlank()) vm.runSearch(doc, query, vm.findCase, vm.findWhole)
            }
            ToggleChip("W", vm.findWhole, theme) {
                vm.findWhole = !vm.findWhole
                if (query.isNotBlank()) vm.runSearch(doc, query, vm.findCase, vm.findWhole)
            }
            IconButton(onClick = { vm.searchPrevious(doc) }, Modifier.size(36.dp)) {
                InkIcon("chevron_left", theme.text, Modifier.size(20.dp))
            }
            Text(
                "$current/$total",
                style = TextStyle(fontSize = 12.sp, color = theme.muted),
                modifier = ModifierNowWidth(),
                textAlign = TextAlign.Center,
            )
            IconButton(onClick = { vm.searchNext(doc) }, Modifier.size(36.dp)) {
                InkIcon("chevron_right", theme.text, Modifier.size(20.dp))
            }
            IconButton(onClick = {
                vm.findVisible = false
                doc.searchHits = emptyList(); doc.searchIndex = -1
            }, Modifier.size(36.dp)) {
                InkIcon("close", theme.text, Modifier.size(18.dp))
            }
            // search as the user types (debounced by the field's IME; Enter/Next runs too)
            LaunchedEffectSearch(vm, doc, query)
        }
    }
}

@Composable
private fun ModifierNowWidth(): Modifier = Modifier.width(48.dp)

@Composable
private fun ToggleChip(label: String, checked: Boolean, theme: InkTheme, onClick: () -> Unit) {
    Box(
        Modifier
            .size(36.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(if (checked) theme.accentSoft else Color.Transparent)
            .then(if (checked) Modifier.border(1.dp, theme.accentSoftBorder, RoundedCornerShape(8.dp)) else Modifier)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            label,
            style = TextStyle(
                fontSize = 13.sp,
                fontWeight = if (checked) FontWeight.Bold else FontWeight.Medium,
                color = if (checked) theme.accent else theme.text,
            ),
        )
    }
}

/** Debounced live search mirroring the desktop 200 ms FindBar timer. */
@Composable
private fun LaunchedEffectSearch(vm: MainViewModel, doc: com.inkpdf.android.viewmodel.DocumentState, query: String) {
    androidx.compose.runtime.LaunchedEffect(query, vm.findCase, vm.findWhole, doc.id) {
        if (query.isBlank()) return@LaunchedEffect
        kotlinx.coroutines.delay(220)
        vm.runSearch(doc, query, vm.findCase, vm.findWhole)
    }
}

fun MainViewModel.saveCurrentRequest() {
    val doc = focusedDoc ?: activeDoc ?: return
    flash("Saving…")
    saveSidecar(doc)
    val dest = doc.destUriString
    if (dest != null) {
        copyWorkingTo(android.net.Uri.parse(dest))
    } else {
        (requestSave ?: requestSaveCopy)?.invoke()
    }
}

/** Desktop ink presets (used by the format bar swatches). */
val FORMAT_INK_SWATCHES = INK_PRESETS
