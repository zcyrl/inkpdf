package com.inkpdf.android.ui.chrome

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.editor.HandwritingFonts
import com.inkpdf.android.theme.InkTheme
import com.inkpdf.android.theme.THEMES
import com.inkpdf.android.tools.*
import com.inkpdf.android.ui.icons.InkIcon
import com.inkpdf.android.viewmodel.DocumentState
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.viewmodel.Sheet
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * The ☰ app menu as a phone bottom sheet — same groups/items as the desktop
 * Menu (File / Edit / Page / View+Theme / Tools+Shapes / Go / Help), with
 * submenus flattened into sections because phone sheets don't nest menus well.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppMenuSheet(vm: MainViewModel) {
    val theme = vm.theme
    val doc = vm.activeDoc
    ModalBottomSheet(
        onDismissRequest = { vm.sheet = Sheet.None },
        containerColor = theme.panel,
        shape = RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp),
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(bottom = 24.dp)
                .imePadding(),
        ) {
            SheetTitle("Menu", theme)
            section("File", theme) {
                MenuRow("open", "Open…", theme) { vm.sheet = Sheet.None; vm.requestOpenFile?.invoke() }
                // recent files
                Text("Open recent", style = labelStyle(theme), modifier = Modifier.padding(16.dp, 4.dp))
                if (vm.settings.lastFiles.isEmpty()) {
                    Text("No recent files", style = TextStyle(fontSize = 13.sp, color = theme.muted),
                        modifier = Modifier.padding(horizontal = 16.dp, vertical = 2.dp))
                } else {
                    vm.settings.lastFiles.take(8).forEach { recent ->
                        MenuRow(null, recent.name, theme, subtitle = "Recent") {
                            vm.sheet = Sheet.None; vm.reopenRecent(recent)
                        }
                    }
                }
                MenuRow("save", "Save", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.saveCurrentRequest() }
                }
                MenuRow(null, "Save a copy…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; vm.requestSaveCopy?.invoke()
                }
                MenuRow(null, "Export flattened PDF…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; vm.requestExportFlattened?.invoke()
                }
                MenuRow(null, "Export pages as PNG…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; vm.requestExportPng?.invoke()
                }
                MenuRow(null, "Export answers only…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; vm.requestExportAnswers?.invoke()
                }
                MenuRow(null, "Print…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; vm.requestPrint?.invoke()
                }
                MenuRow(null, "Document properties…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.Properties
                }
                MenuRow(null, "Close tab", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None
                    vm.activeTabIndex.takeIf { it >= 0 }?.let { vm.closeTab(it) }
                }
            }
            section("Edit", theme) {
                MenuRow("undo", "Undo", theme, enabled = doc?.undo?.canUndo == true) {
                    vm.sheet = Sheet.None; doc?.let { vm.undo(it) }
                }
                MenuRow("redo", "Redo", theme, enabled = doc?.undo?.canRedo == true) {
                    vm.sheet = Sheet.None; doc?.let { vm.redo(it) }
                }
                MenuRow(null, "Copy selection", theme, enabled = doc?.selection != null) {
                    vm.sheet = Sheet.None
                    // clipboard copy happens in MainScreen (needs ClipboardManager there);
                    // selection bar handles it — here just close + hint
                    vm.flash("Use Copy in the selection bar above the keyboard")
                }
                MenuRow(null, "Find…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; vm.findVisible = true
                }
            }
            section("Page", theme) {
                MenuRow(null, "Insert blank page…", theme, enabled = doc != null) {
                    if (doc != null) vm.sheet = Sheet.InsertPage(doc.currentPage, "after")
                }
                MenuRow(null, "Delete current page…", theme, enabled = doc != null && doc.pageCount > 1) {
                    vm.sheet = Sheet.Confirm("Delete page",
                        "Delete page ${doc?.currentPage?.plus(1)} from this document?\n\nCtrl+Z restores it.", "Delete") {
                        vm.sheet = Sheet.None
                        doc?.let { vm.deletePages(it, listOf(it.currentPage)) }
                    }
                }
            }
            section("View", theme) {
                if (doc != null) {
                    PageMode.entries.forEach { mode ->
                        MenuRow(null, mode.label, theme, checked = doc.pageMode == mode) {
                            vm.setPageMode(doc, mode); vm.sheet = Sheet.None
                        }
                    }
                }
                MenuRow(null, "Zoom in", theme, enabled = doc != null) { vm.sheet = Sheet.None; doc?.let { vm.zoomIn(it) } }
                MenuRow(null, "Zoom out", theme, enabled = doc != null) { vm.sheet = Sheet.None; doc?.let { vm.zoomOut(it) } }
                MenuRow(null, "Actual size", theme, enabled = doc != null) { vm.sheet = Sheet.None; doc?.let { vm.zoomReset(it) } }
                MenuRow(null, "Fit width", theme, enabled = doc != null, checked = (doc?.zoomFactor ?: 0f) == 1f) {
                    vm.sheet = Sheet.None; doc?.let { vm.fitWidth(it) }
                }
                MenuRow(null, "Fit page", theme, enabled = doc != null) { vm.sheet = Sheet.None; doc?.let { vm.fitPage(it) } }
                MenuRow(null, "Rotate view clockwise", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.rotateView(it) }
                }
                MenuRow(null, "Reset view rotation", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.resetViewRotation(it) }
                }
                if (doc != null) {
                    ColorMode.entries.forEach { mode ->
                        MenuRow(null, mode.label, theme, checked = doc.colorMode == mode) {
                            vm.setColorMode(doc, mode); vm.sheet = Sheet.None
                        }
                    }
                }
                MenuRow("sidebar", "Sidebar", theme, checked = vm.sidebarOpen) { vm.toggleSidebar(); vm.sheet = Sheet.None }
                MenuRow("fullscreen", "Fullscreen", theme, checked = vm.fullscreenUi) {
                    vm.toggleFullscreen(); vm.sheet = Sheet.None
                }
                MenuRow(null, "Presentation", theme, checked = vm.presentation) {
                    vm.togglePresentation(doc); vm.sheet = Sheet.None
                }
                MenuRow(null, "Reading ruler", theme, checked = doc?.rulerVisible == true) {
                    if (doc != null) doc.rulerVisible = !doc.rulerVisible
                    vm.sheet = Sheet.None
                }
                MenuRow(null, "Show detected answer lines", theme, checked = doc?.debugLines == true) {
                    if (doc != null) doc.debugLines = !doc.debugLines
                    vm.sheet = Sheet.None
                }
                Text("Theme", style = labelStyle(theme), modifier = Modifier.padding(16.dp, 8.dp))
                THEMES.values.forEach { t ->
                    MenuRow(null, t.name, theme, checked = vm.settings.theme == t.id) {
                        vm.applyThemeChoice(t.id); vm.sheet = Sheet.None
                    }
                }
            }
            section("Tools", theme) {
                if (doc != null) {
                    Tool.pillTools.forEach { tool ->
                        MenuRow(tool.icon, tool.label, theme, checked = doc.tool == tool, shortcut = tool.shortcutLabel.ifEmpty { null }) {
                            vm.setTool(doc, tool); vm.sheet = Sheet.None
                        }
                    }
                    Text("Shapes", style = labelStyle(theme), modifier = Modifier.padding(16.dp, 6.dp))
                    listOf(Tool.LINE, Tool.ARROW, Tool.RECT, Tool.ELLIPSE).forEach { t ->
                        MenuRow("shapes", t.label, theme, checked = doc.tool == t) {
                            vm.setTool(doc, t); vm.sheet = Sheet.None
                        }
                    }
                }
                MenuRow("write", "Free text…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.setTool(it, Tool.FREETEXT) }
                }
                MenuRow("marks", "Quick stamp", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.setTool(it, Tool.STAMP) }
                }
                MenuRow("ink", "Handwriting style…", theme) { vm.sheet = Sheet.InkStyle }
                MenuRow(null, "Fill form fields…", theme, enabled = doc != null) { vm.sheet = Sheet.FormFiller }
                MenuRow(null, "OCR current page…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.requestOcr(it) }
                }
                MenuRow("eye", if (doc?.showAnswers != false) "Show written answers" else "Show written answers",
                    theme, enabled = doc != null, checked = doc?.showAnswers == true) {
                    vm.sheet = Sheet.None; doc?.let { vm.toggleAnswers(it) }
                }
                MenuRow(null, "Clear my answers…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.clearAnswers(it) }
                }
                MenuRow("blocks", "Scan answer blocks", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.scanQuestions(it) }
                }
                MenuRow("timer", "Exam timer…", theme) { vm.sheet = Sheet.Timer }
                MenuRow(null, "Word count…", theme, enabled = doc != null) { vm.sheet = Sheet.WordCount }
                MenuRow("split", "Open mark scheme side by side…", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; vm.requestMarkScheme?.invoke()
                }
                MenuRow("select", "Snapshot region to clipboard", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None
                    vm.snapshotArmed = true
                    vm.flash("Drag a region of the page to snapshot it")
                }
            }
            section("Go", theme) {
                MenuRow(null, "Back", theme, enabled = doc != null && doc.historyBack.isNotEmpty()) {
                    vm.sheet = Sheet.None; doc?.historyGo(true)
                }
                MenuRow(null, "Forward", theme, enabled = doc != null && doc.historyForward.isNotEmpty()) {
                    vm.sheet = Sheet.None; doc?.historyGo(false)
                }
                MenuRow(null, "Previous page", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.previousPage(it) }
                }
                MenuRow(null, "Next page", theme, enabled = doc != null) {
                    vm.sheet = Sheet.None; doc?.let { vm.nextPage(it) }
                }
                MenuRow(null, "Go to page…", theme, enabled = doc != null) { vm.sheet = Sheet.GotoPage }
            }
            section("Help", theme) {
                MenuRow("settings", "Settings…", theme) { vm.sheet = Sheet.Settings }
                MenuRow("command", "Command palette…", theme) { vm.sheet = Sheet.CommandPalette }
                MenuRow(null, "Gestures & shortcuts", theme) { vm.sheet = Sheet.ShortcutsHelp }
                MenuRow(null, "About InkPDF", theme) { vm.sheet = Sheet.About }
            }
        }
    }
}

fun labelStyle(theme: InkTheme) = TextStyle(
    fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = theme.muted,
)

@Composable
fun SheetTitle(title: String, theme: InkTheme) {
    Text(
        title,
        style = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = theme.text),
        modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp),
    )
}

@Composable
private fun ColumnScope.section(
    title: String,
    theme: InkTheme,
    content: @Composable ColumnScope.() -> Unit,
) {
    Text(title, style = labelStyle(theme), modifier = Modifier.padding(start = 16.dp, top = 16.dp, bottom = 4.dp))
    content()
}

@Composable
fun MenuRow(
    icon: String?,
    label: String,
    theme: InkTheme,
    enabled: Boolean = true,
    checked: Boolean = false,
    shortcut: String? = null,
    subtitle: String? = null,
    onClick: () -> Unit,
) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 11.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            InkIcon(icon, if (enabled) theme.text else theme.muted.copy(alpha = 0.5f), Modifier.size(21.dp))
            Spacer(Modifier.width(14.dp))
        } else {
            Spacer(Modifier.width(35.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(
                label,
                style = TextStyle(
                    fontSize = 15.sp,
                    color = if (enabled) theme.text else theme.muted.copy(alpha = 0.6f),
                    fontWeight = if (checked) FontWeight.SemiBold else FontWeight.Normal,
                ),
                maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
            if (subtitle != null) {
                Text(subtitle, style = TextStyle(fontSize = 11.sp, color = theme.muted))
            }
        }
        if (shortcut != null) {
            Text(shortcut, style = TextStyle(fontSize = 12.sp, color = theme.muted),
                modifier = Modifier.padding(end = 8.dp))
        }
        if (checked) InkIcon("check", theme.accent, Modifier.size(19.dp))
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun InkStyleSheet(vm: MainViewModel) {
    val theme = vm.theme
    val context = LocalContext.current
    val style = vm.writingStyle
    ModalBottomSheet(
        onDismissRequest = { vm.sheet = Sheet.None },
        containerColor = theme.panel,
        shape = RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp),
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .fillMaxHeight(0.85f)
                .imePadding()
                .padding(horizontal = 16.dp, vertical = 8.dp),
        ) {
            Text("Handwriting style", style = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = theme.text))
            Spacer(Modifier.height(10.dp))
            // live preview — same sample line as the desktop InkMenu
            Box(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(6.dp))
                    .background(Color(0xFFF7F6F2))
                    .padding(10.dp),
            ) {
                Text(
                    "The quick brown fox jumps",
                    style = TextStyle(
                        fontSize = 24.sp,
                        fontFamily = FontFamily(HandwritingFonts.typeface(context, style.fontAsset, style.bold, style.italic)),
                        color = Color(android.graphics.Color.parseColor(style.colorHex)),
                    ),
                )
            }
            Spacer(Modifier.height(10.dp))
            Text("Writing font", style = labelStyle(theme))
            LazyColumn(Modifier.weight(1f).fillMaxWidth()) {
                items(HandwritingFonts.fonts, key = { it.second }) { (family, asset) ->
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .background(if (style.fontAsset == asset) theme.accentSoft else Color.Transparent)
                            .clickable { vm.updateWritingStyle { it.fontAsset = asset } }
                            .padding(horizontal = 10.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            family,
                            style = TextStyle(
                                fontSize = 16.sp,
                                fontFamily = FontFamily(HandwritingFonts.typeface(context, asset)),
                                color = theme.text,
                            ),
                            modifier = Modifier.weight(1f),
                        )
                        if (style.fontAsset == asset) InkIcon("check", theme.accent, Modifier.size(18.dp))
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            Text("Ink", style = labelStyle(theme))
            Spacer(Modifier.height(6.dp))
            Row(Modifier.horizontalScroll(rememberScrollState())) {
                INK_PRESETS.forEach { (name, hex) ->
                    Box(
                        Modifier
                            .clip(RoundedCornerShape(5.dp))
                            .background(Color(android.graphics.Color.parseColor(hex)))
                            .clickable { vm.updateWritingStyle { it.colorHex = hex } }
                            .padding(horizontal = 12.dp, vertical = 9.dp),
                    ) {
                        Text(name, style = TextStyle(fontSize = 13.sp, color = Color.White))
                    }
                    Spacer(Modifier.width(6.dp))
                }
                Box(
                    Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
                        .background(theme.card)
                        .clickable {
                            vm.colorPicker = com.inkpdf.android.viewmodel.ColorPickerRequest("Ink color", style.colorHex) { hex ->
                                vm.updateWritingStyle { it.colorHex = hex }
                            }
                        }
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                ) {
                    Text("Custom…", style = TextStyle(fontSize = 13.sp, color = theme.text))
                }
            }
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Size (pt)", style = TextStyle(fontSize = 14.sp, color = theme.text))
                Spacer(Modifier.width(12.dp))
                Slider(
                    value = style.sizePt,
                    onValueChange = { vm.updateWritingStyle { s -> s.sizePt = it } },
                    valueRange = 6f..72f,
                    modifier = Modifier.weight(1f),
                )
                Text("%.1f".format(style.sizePt), style = TextStyle(fontSize = 14.sp, color = theme.text),
                    modifier = Modifier.width(48.dp))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(
                    checked = vm.settings.handwritingPersistSize,
                    onCheckedChange = { checked ->
                        vm.settings.handwritingPersistSize = checked
                        vm.persistSettings()
                    },
                )
                Text("Keep size", style = TextStyle(fontSize = 14.sp, color = theme.text))
                Spacer(Modifier.width(20.dp))
                Checkbox(
                    checked = style.realism,
                    onCheckedChange = { checked -> vm.updateWritingStyle { it.realism = checked } },
                )
                Text("Realism jitter", style = TextStyle(fontSize = 14.sp, color = theme.text))
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SymbolsSheet(vm: MainViewModel, doc: DocumentState, onPicked: () -> Unit) {
    val theme = vm.theme
    val context = LocalContext.current
    ModalBottomSheet(
        onDismissRequest = onPicked,
        containerColor = theme.panel,
        shape = RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp),
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .imePadding()
                .padding(horizontal = 16.dp, vertical = 8.dp),
        ) {
            Text("Insert symbol", style = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = theme.text))
            Spacer(Modifier.height(8.dp))
            Text("Date", style = labelStyle(theme))
            val today = LocalDate.now()
            val dates = listOf(
                today.format(DateTimeFormatter.ofPattern("yyyy-MM-dd", Locale.US)),
                today.format(DateTimeFormatter.ofPattern("dd MMM yyyy", Locale.US)),
                today.format(DateTimeFormatter.ofPattern("dd/MM/yyyy", Locale.US)),
            )
            Row(Modifier.horizontalScroll(rememberScrollState())) {
                dates.forEach { label ->
                    Box(
                        Modifier
                            .clip(RoundedCornerShape(8.dp))
                            .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
                            .background(theme.card)
                            .clickable { insertSymbol(vm, doc, label, context); onPicked() }
                            .padding(horizontal = 12.dp, vertical = 9.dp),
                    ) { Text(label, style = TextStyle(fontSize = 13.sp, color = theme.text)) }
                    Spacer(Modifier.width(6.dp))
                }
            }
            SYMBOL_CATEGORIES.forEach { (title, syms) ->
                Spacer(Modifier.height(12.dp))
                Text(title, style = labelStyle(theme))
                Spacer(Modifier.height(6.dp))
                // symbol grid, 6 per row
                syms.chunked(6).forEach { rowSyms ->
                    Row {
                        rowSyms.forEach { sym ->
                            Box(
                                Modifier
                                    .size(44.dp)
                                    .clip(RoundedCornerShape(8.dp))
                                    .clickable { insertSymbol(vm, doc, sym, context); onPicked() },
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(sym, style = TextStyle(fontSize = 20.sp, color = theme.text))
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.height(20.dp))
        }
    }
}
