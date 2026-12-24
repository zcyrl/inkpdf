package com.inkpdf.android.ui.dialogs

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
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.pdf.DocMetadata
import com.inkpdf.android.theme.InkTheme
import com.inkpdf.android.tools.PageMode
import com.inkpdf.android.tools.Tool
import com.inkpdf.android.ui.icons.InkIcon
import com.inkpdf.android.viewmodel.DocumentState
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.ui.chrome.saveCurrentRequest
import com.inkpdf.android.viewmodel.Sheet

@Composable
private fun DialogField(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    theme: InkTheme,
    keyboardType: KeyboardType = KeyboardType.Text,
    password: Boolean = false,
    singleLine: Boolean = true,
    onDone: (() -> Unit)? = null,
) {
    BasicTextField(
        value = value,
        onValueChange = onValueChange,
        singleLine = singleLine,
        visualTransformation = if (password) PasswordVisualTransformation() else androidx.compose.ui.text.input.VisualTransformation.None,
        textStyle = TextStyle(fontSize = 15.sp, color = theme.text),
        cursorBrush = SolidColor(theme.accent),
        keyboardOptions = KeyboardOptions(keyboardType = keyboardType, imeAction = androidx.compose.ui.text.input.ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { onDone?.invoke() }),
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(theme.card)
            .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
            .padding(horizontal = 12.dp, vertical = 11.dp),
        decorationBox = { inner ->
            Box {
                if (value.isEmpty()) {
                    Text(placeholder, style = TextStyle(fontSize = 15.sp, color = theme.muted))
                }
                inner()
            }
        },
    )
}

@Composable
fun GotoPageDialog(vm: MainViewModel, doc: DocumentState, onDismiss: () -> Unit) {
    val theme = vm.theme
    var text by remember(doc.id) { mutableStateOf((doc.currentPage + 1).toString()) }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Go to page", color = theme.text) },
        text = {
            Column {
                Text("Page (1–${doc.pageCount}):", style = TextStyle(fontSize = 13.sp, color = theme.muted))
                Spacer(Modifier.height(8.dp))
                DialogField(text, { text = it.filter { c -> c.isDigit() } }, "Page number", theme, KeyboardType.Number) {
                    val p = text.toIntOrNull()
                    if (p != null) { vm.gotoPage(doc, p - 1); onDismiss() }
                }
            }
        },
        confirmButton = {
            TextButtonTheme("Go", theme) {
                val p = text.toIntOrNull()
                if (p != null) vm.gotoPage(doc, p - 1)
                onDismiss()
            }
        },
        dismissButton = { TextButtonTheme("Cancel", theme) { onDismiss() } },
    )
}

@Composable
fun PasswordDialog(vm: MainViewModel, doc: DocumentState, onDismiss: () -> Unit) {
    val theme = vm.theme
    var text by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Password required", color = theme.text) },
        text = {
            Column {
                Text("“${doc.displayName}” is encrypted. Enter its password:", style = TextStyle(fontSize = 13.sp, color = theme.muted))
                Spacer(Modifier.height(8.dp))
                DialogField(text, { text = it }, "Password", theme, KeyboardType.Password, password = true) {
                    vm.submitPassword(doc.id, text)
                }
            }
        },
        confirmButton = { TextButtonTheme("Open", theme) { vm.submitPassword(doc.id, text) } },
        dismissButton = {
            TextButtonTheme("Cancel", theme) {
                doc.needsPassword = false
                vm.closeTab(vm.tabs.indexOf(doc), confirmed = true)
                onDismiss()
            }
        },
    )
}

@Composable
fun ConfirmDialog(vm: MainViewModel, confirm: Sheet.Confirm, onDismiss: () -> Unit) {
    val theme = vm.theme
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text(confirm.title, color = theme.text) },
        text = { Text(confirm.message, style = TextStyle(fontSize = 14.sp, color = theme.text)) },
        confirmButton = {
            Text(
                confirm.confirmLabel,
                style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Color(0xFFD64545)),
                modifier = Modifier.clickable { confirm.action() }.padding(horizontal = 10.dp, vertical = 8.dp),
            )
        },
        dismissButton = { TextButtonTheme("Cancel", theme) { onDismiss() } },
    )
}

@Composable
fun RecoveryDialog(vm: MainViewModel, docId: String, onDismiss: () -> Unit) {
    val theme = vm.theme
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Recover session?", color = theme.text) },
        text = {
            Text(
                "InkPDF found an autosaved recovery for this document that is newer than the last save. Restore it?",
                style = TextStyle(fontSize = 14.sp, color = theme.text),
            )
        },
        confirmButton = { TextButtonTheme("Restore", theme) { vm.resolveRecovery(docId, true) } },
        dismissButton = { TextButtonTheme("Discard", theme) { vm.resolveRecovery(docId, false) } },
    )
}

@Composable
fun NotePromptDialog(vm: MainViewModel, doc: DocumentState, page: Int, x: Float, y: Float, onDismiss: () -> Unit) {
    val theme = vm.theme
    var text by remember { mutableStateOf("") }
    fun submitNote() {
        if (text.isNotBlank()) {
            vm.pushOp(doc, com.inkpdf.android.session.annotOp(page, "Text", org.json.JSONObject().apply {
                put("point", org.json.JSONArray(listOf(x.toDouble(), y.toDouble())))
                put("content", text)
                put("title", "InkPDF")
            }))
        }
        onDismiss()
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Add a note", color = theme.text) },
        text = {
            Column {
                DialogField(text, { text = it }, "Note text", theme, singleLine = false) {
                    submitNote()
                }
            }
        },
        confirmButton = { TextButtonTheme("Add note", theme) { submitNote() } },
        dismissButton = { TextButtonTheme("Cancel", theme) { onDismiss() } },
    )
}

@Composable
fun FreeTextPromptDialog(vm: MainViewModel, doc: DocumentState, page: Int, rect: com.inkpdf.android.pdf.RectPt, onDismiss: () -> Unit) {
    val theme = vm.theme
    var text by remember { mutableStateOf("") }
    fun submit() {
        if (text.isNotBlank()) {
            vm.pushOp(doc, com.inkpdf.android.session.annotOp(page, "FreeText", org.json.JSONObject().apply {
                put("rect", org.json.JSONArray(listOf(rect.x0.toDouble(), rect.y0.toDouble(), rect.x1.toDouble(), rect.y1.toDouble())))
                put("content", text)
                put("fontsize", 11.0)
                put("color", org.json.JSONArray(listOf(17, 17, 20)))
                put("background", org.json.JSONArray(listOf(255, 255, 255)))
            }))
        }
        onDismiss()
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Free text", color = theme.text) },
        text = { DialogField(text, { text = it }, "Text", theme, singleLine = false) { submit() } },
        confirmButton = { TextButtonTheme("Add", theme) { submit() } },
        dismissButton = { TextButtonTheme("Cancel", theme) { onDismiss() } },
    )
}

@Composable
fun BookmarkAddDialog(vm: MainViewModel, doc: DocumentState, page: Int, onDismiss: () -> Unit) {
    val theme = vm.theme
    var text by remember { mutableStateOf("") }
    fun submit() {
        doc.bookmarks.add(org.json.JSONObject().apply {
            put("page", page); put("title", text.ifBlank { "Page ${page + 1}" })
        })
        vm.flash("Bookmark added")
        onDismiss()
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Add bookmark — page ${page + 1}", color = theme.text) },
        text = { DialogField(text, { text = it }, "Title", theme) { submit() } },
        confirmButton = { TextButtonTheme("Add", theme) { submit() } },
        dismissButton = { TextButtonTheme("Cancel", theme) { onDismiss() } },
    )
}

@Composable
fun PropertiesDialog(vm: MainViewModel, doc: DocumentState, onDismiss: () -> Unit) {
    val theme = vm.theme
    var meta by remember(doc.id) { mutableStateOf<DocMetadata?>(null) }
    LaunchedEffect(doc.id) { vm.metadata(doc) { meta = it } }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Document properties", color = theme.text) },
        text = {
            val m = meta
            Column(Modifier.verticalScroll(rememberScrollState())) {
                if (m == null) {
                    Text("Loading…", style = TextStyle(color = theme.muted))
                } else {
                    PropRow("File", doc.displayName, theme)
                    PropRow("Title", m.title.ifBlank { "—" }, theme)
                    PropRow("Author", m.author.ifBlank { "—" }, theme)
                    PropRow("Creator", m.creator.ifBlank { "—" }, theme)
                    PropRow("Producer", m.producer.ifBlank { "—" }, theme)
                    PropRow("Keywords", m.keywords.ifBlank { "—" }, theme)
                    PropRow("Pages", "${m.pageCount}", theme)
                    PropRow("Encrypted", if (m.encrypted) "Yes" else "No", theme)
                    PropRow("Size", "%.1f KB".format(m.fileSizeBytes / 1024.0), theme)
                    Spacer(Modifier.height(6.dp))
                    Text("Page sizes (pt):", style = TextStyle(fontSize = 12.sp, color = theme.muted))
                    doc.pageInfos.take(30).forEachIndexed { i, info ->
                        Text(
                            "${i + 1}: ${"%.0f".format(info.displayW)} × ${"%.0f".format(info.displayH)}",
                            style = TextStyle(fontSize = 12.sp, color = theme.text),
                        )
                    }
                    if (doc.pageInfos.size > 30) {
                        Text("…", style = TextStyle(fontSize = 12.sp, color = theme.muted))
                    }
                }
            }
        },
        confirmButton = { TextButtonTheme("Close", theme) { onDismiss() } },
    )
}

@Composable
private fun PropRow(label: String, value: String, theme: InkTheme) {
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
        Text(label, style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.width(96.dp))
        Text(value, style = TextStyle(fontSize = 13.sp, color = theme.text), modifier = Modifier.weight(1f))
    }
}

@Composable
fun WordCountDialog(vm: MainViewModel, doc: DocumentState, onDismiss: () -> Unit) {
    val theme = vm.theme
    var stats by remember(doc.id) { mutableStateOf<Map<String, Int>?>(null) }
    LaunchedEffect(doc.id) { vm.wordCount(doc) { stats = it } }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Word Count", color = theme.text) },
        text = {
            val s = stats
            if (s == null) {
                Text("Counting…", style = TextStyle(color = theme.muted))
            } else {
                Column {
                    PropRow("Pages", "${s["pages"]}", theme)
                    PropRow("Written answer blocks", "${s["written_blocks"]}", theme)
                    PropRow("Written words", "${s["written_words"]}", theme)
                    PropRow("Written characters", "${s["written_chars"]}", theme)
                    PropRow("Loaded PDF words", "${s["cached_pdf_words"]}", theme)
                }
            }
        },
        confirmButton = { TextButtonTheme("Close", theme) { onDismiss() } },
    )
}

@Composable
fun AboutDialog(vm: MainViewModel, onDismiss: () -> Unit) {
    val theme = vm.theme
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("About InkPDF", color = theme.text) },
        text = {
            Text(
                "InkPDF 0.1.0 (Android)\n\n" +
                    "A fast PDF reader for exam papers and handwritten notes — " +
                    "Direct-Write handwriting on answer lines, style-matched text " +
                    "editing, annotations, page editing and study tools.\n\n" +
                    "This is the native Android edition of the desktop InkPDF app: " +
                    "same themes, tools, operations and .inkpdf.json session files, " +
                    "adapted for touch, phone dimensions and the on-screen keyboard.",
                style = TextStyle(fontSize = 14.sp, color = theme.text),
            )
        },
        confirmButton = { TextButtonTheme("Close", theme) { onDismiss() } },
    )
}

@Composable
fun ShortcutsDialog(vm: MainViewModel, onDismiss: () -> Unit) {
    val theme = vm.theme
    val rows = listOf(
        "One finger (Scroll tool)" to "Pan the page; fling for inertia",
        "Two fingers (any tool)" to "Pinch zoom + pan — takes over from drawing/typing gestures",
        "Tap a line (Write)" to "Type on the answer line (keyboard opens; auto-wrap to next line)",
        "⤓ Next / Done (format bar)" to "Next answer block / finish the typing run (Tab / Esc on PC)",
        "Double-tap text (Select)" to "Select word · Triple-tap for line · Drag for range",
        "Long-press thumbnail" to "Select several pages to delete (Ctrl/Shift-click on PC)",
        "Long-press annotation" to "Drag to move it (Alt+drag on PC)",
        "Hardware keyboard" to "W/S/H/U/X/D/N/E/I/G tools · Ctrl+F find · Ctrl+Z undo · Ctrl+S save",
        "Back button" to "Finish typing → close sheet → close sidebar, in that order",
        "↑ / ↓ arrows (external kb)" to "Previous / next page when not typing",
    )
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Gestures & shortcuts", color = theme.text) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                rows.forEach { (a, b) ->
                    Column(Modifier.padding(vertical = 5.dp)) {
                        Text(a, style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = theme.text))
                        Text(b, style = TextStyle(fontSize = 13.sp, color = theme.muted))
                    }
                }
            }
        },
        confirmButton = { TextButtonTheme("Close", theme) { onDismiss() } },
    )
}

data class PaletteEntry(val label: String, val shortcut: String? = null, val action: () -> Unit)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CommandPaletteSheet(vm: MainViewModel, onDismiss: () -> Unit) {
    val theme = vm.theme
    val doc = vm.activeDoc
    var query by remember { mutableStateOf("") }
    val entries = remember(vm, doc) {
        buildList {
            fun add(label: String, shortcut: String? = null, enabled: Boolean = true, action: () -> Unit) {
                if (enabled) add(PaletteEntry(label, shortcut, action))
            }
            add("Open…", "Ctrl+O") { vm.requestOpenFile?.invoke() }
            if (doc != null) {
                add("Save", "Ctrl+S") { vm.saveCurrentRequest() }
                add("Save a copy…") { vm.requestSaveCopy?.invoke() }
                add("Export flattened PDF…") { vm.requestExportFlattened?.invoke() }
                add("Export pages as PNG…") { vm.requestExportPng?.invoke() }
                add("Export answers only…") { vm.requestExportAnswers?.invoke() }
                add("Print…") { vm.requestPrint?.invoke() }
                add("Document properties…") { vm.sheet = Sheet.Properties }
                add("Undo", "Ctrl+Z") { vm.undo(doc) }
                add("Redo", "Ctrl+Shift+Z") { vm.redo(doc) }
                add("Find…", "Ctrl+F") { vm.findVisible = true }
                add("Go to page…", "Ctrl+G") { vm.sheet = Sheet.GotoPage }
                add("Next page", "Ctrl+↓") { vm.nextPage(doc) }
                add("Previous page", "Ctrl+↑") { vm.previousPage(doc) }
                add("Back") { doc.historyGo(true) }
                add("Forward") { doc.historyGo(false) }
                add("Insert blank page…", "Ctrl+Shift+N") { vm.sheet = Sheet.InsertPage(doc.currentPage, "after") }
                add("Delete current page…") {
                    vm.sheet = Sheet.Confirm("Delete page",
                        "Delete page ${doc.currentPage + 1} from this document?\n\nCtrl+Z restores it.", "Delete") {
                        vm.sheet = Sheet.None; vm.deletePages(doc, listOf(doc.currentPage))
                    }
                }
                add("Zoom in", "Ctrl+=") { vm.zoomIn(doc) }
                add("Zoom out", "Ctrl+−") { vm.zoomOut(doc) }
                add("Fit width", "Ctrl+1") { vm.fitWidth(doc) }
                add("Fit page", "Ctrl+2") { vm.fitPage(doc) }
                add("Actual size", "Ctrl+0") { vm.zoomReset(doc) }
                add("Rotate view clockwise", "Ctrl+Shift+R") { vm.rotateView(doc) }
                add("Reset view rotation") { vm.resetViewRotation(doc) }
                PageMode.entries.forEach { m -> add("Page layout: ${m.label}") { vm.setPageMode(doc, m) } }
                add("Fullscreen", "F11") { vm.toggleFullscreen() }
                add("Presentation", "F5") { vm.togglePresentation(doc) }
                add("Reading ruler") { doc.rulerVisible = !doc.rulerVisible }
                add("Show detected answer lines", "Ctrl+Shift+L") { doc.debugLines = !doc.debugLines }
                Tool.pillTools.forEach { t -> add("Tool: ${t.label}", t.shortcutLabel.ifEmpty { null }) { vm.setTool(doc, t) } }
                add("Handwriting style…") { vm.sheet = Sheet.InkStyle }
                add("Fill form fields…") { vm.sheet = Sheet.FormFiller }
                add("OCR current page…") { vm.requestOcr(doc) }
                add("Show / hide written answers") { vm.toggleAnswers(doc) }
                add("Clear my answers…") { vm.clearAnswers(doc) }
                add("Scan answer blocks") { vm.scanQuestions(doc) }
                add("Exam timer…", "Ctrl+T") { vm.sheet = Sheet.Timer }
                add("Word count…") { vm.sheet = Sheet.WordCount }
                add("Open mark scheme side by side…", "Ctrl+Shift+M") { vm.requestMarkScheme?.invoke() }
                add("Snapshot region to clipboard") { vm.snapshotArmed = true; vm.flash("Drag a region to snapshot it") }
                com.inkpdf.android.theme.THEMES.values.forEach { t ->
                    add("Theme: ${t.name}") { vm.applyThemeChoice(t.id) }
                }
            }
            add("Settings…") { vm.sheet = Sheet.Settings }
            add("Gestures & shortcuts", "F1") { vm.sheet = Sheet.ShortcutsHelp }
            add("About InkPDF") { vm.sheet = Sheet.About }
            vm.settings.lastFiles.take(8).forEach { recent ->
                add("Recent: ${recent.name}") { vm.reopenRecent(recent) }
            }
        }
    }
    ModalBottomSheet(
        onDismissRequest = onDismiss,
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
            DialogField(query, { query = it }, "Search every action, a page number or a recent file", theme)
            Spacer(Modifier.height(8.dp))
            val pageJump = query.toIntOrNull()
            val filtered = entries.filter {
                query.isBlank() || it.label.contains(query, ignoreCase = true)
            }
            LazyColumn(Modifier.fillMaxSize()) {
                if (pageJump != null && doc != null && pageJump in 1..doc.pageCount) {
                    item {
                        PaletteRow("Go to page $pageJump", null, theme) {
                            vm.gotoPage(doc, pageJump - 1); onDismiss()
                        }
                    }
                }
                items(filtered, key = { it.label }) { entry ->
                    PaletteRow(entry.label, entry.shortcut, theme) {
                        entry.action(); onDismiss()
                    }
                }
                if (filtered.isEmpty() && pageJump == null) {
                    item {
                        Text("No actions match “$query”", style = TextStyle(color = theme.muted, fontSize = 14.sp),
                            modifier = Modifier.padding(16.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun PaletteRow(label: String, shortcut: String?, theme: InkTheme, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 11.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = TextStyle(fontSize = 15.sp, color = theme.text), modifier = Modifier.weight(1f),
            maxLines = 1, overflow = TextOverflow.Ellipsis)
        if (shortcut != null) {
            Text(shortcut, style = TextStyle(fontSize = 12.sp, color = theme.muted))
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FormFillerSheet(vm: MainViewModel, doc: DocumentState, sheetDismiss: () -> Unit) {
    val theme = vm.theme
    var fields by remember(doc.id) { mutableStateOf<List<com.inkpdf.android.pdf.FormFieldInfo>>(emptyList()) }
    var loaded by remember(doc.id) { mutableStateOf(false) }
    val values = remember { mutableStateMapOf<String, Any>() }
    LaunchedEffect(doc.id) {
        vm.engine.formFields(doc.id) { list ->
            fields = list; loaded = true
            list.forEach { f ->
                values[f.name] = when (f.type) {
                    "CheckBox", "RadioButton" -> f.value as? Boolean ?: false
                    else -> f.value?.toString() ?: ""
                }
            }
        }
    }
    ModalBottomSheet(
        onDismissRequest = sheetDismiss,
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
            Text("Fill form fields", style = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = theme.text))
            Spacer(Modifier.height(10.dp))
            if (!loaded) {
                Text("Loading fields…", style = TextStyle(color = theme.muted))
            } else if (fields.isEmpty()) {
                Text("This document has no form fields.", style = TextStyle(color = theme.muted))
            } else {
                LazyColumn(Modifier.weight(1f)) {
                    items(fields, key = { it.name }) { field ->
                        Column(Modifier.padding(vertical = 7.dp)) {
                            Text(
                                "${field.name}  (${field.type})",
                                style = TextStyle(fontSize = 12.sp, color = theme.muted),
                            )
                            Spacer(Modifier.height(5.dp))
                            when (field.type) {
                                "CheckBox", "RadioButton" -> {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Checkbox(
                                            checked = values[field.name] as? Boolean ?: false,
                                            onCheckedChange = { values[field.name] = it },
                                        )
                                        Text(field.name, style = TextStyle(fontSize = 14.sp, color = theme.text))
                                    }
                                }
                                "ComboBox", "ListBox" -> {
                                    var open by remember(field.name) { mutableStateOf(false) }
                                    Box {
                                        Box(
                                            Modifier
                                                .fillMaxWidth()
                                                .clip(RoundedCornerShape(8.dp))
                                                .background(theme.card)
                                                .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
                                                .clickable { open = true }
                                                .padding(horizontal = 12.dp, vertical = 11.dp),
                                        ) {
                                            Text(
                                                values[field.name]?.toString() ?: "",
                                                style = TextStyle(fontSize = 15.sp, color = theme.text),
                                            )
                                        }
                                        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                                            field.choices.forEach { choice ->
                                                DropdownMenuItem(text = { Text(choice) },
                                                    onClick = { values[field.name] = choice; open = false })
                                            }
                                        }
                                    }
                                }
                                else -> {
                                    DialogField(
                                        value = values[field.name]?.toString() ?: "",
                                        onValueChange = { values[field.name] = it },
                                        placeholder = "",
                                        theme = theme,
                                    )
                                }
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.align(Alignment.End)) {
                TextButtonTheme("Cancel", theme) { sheetDismiss() }
                Spacer(Modifier.width(12.dp))
                TextButtonTheme("OK", theme) {
                    vm.submitFormValues(doc, values.toMap())
                    sheetDismiss()
                }
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}

/** Custom colour picker: preset swatches + RGB sliders + hex field. */
@Composable
fun ColorPickerDialog(vm: MainViewModel, request: com.inkpdf.android.viewmodel.ColorPickerRequest, onDismiss: () -> Unit) {
    val theme = vm.theme
    val initial = com.inkpdf.android.pdf.hexToRgb(request.initialHex) ?: Triple(26, 63, 181)
    var r by remember { mutableFloatStateOf(initial.first.toFloat()) }
    var g by remember { mutableFloatStateOf(initial.second.toFloat()) }
    var b by remember { mutableFloatStateOf(initial.third.toFloat()) }
    var hexText by remember { mutableStateOf(request.initialHex) }
    fun currentHex(): String = "#%02x%02x%02x".format(r.toInt(), g.toInt(), b.toInt())
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text(request.title, color = theme.text) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Box(
                    Modifier
                        .fillMaxWidth()
                        .height(44.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(Color(android.graphics.Color.rgb(r.toInt(), g.toInt(), b.toInt())))
                        .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp)),
                )
                Spacer(Modifier.height(10.dp))
                listOf("Red" to r, "Green" to g, "Blue" to b).forEachIndexed { idx, (label, value) ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(label, style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.width(48.dp))
                        Slider(
                            value = value,
                            onValueChange = { v ->
                                when (idx) { 0 -> r = v; 1 -> g = v; else -> b = v }
                                hexText = currentHex()
                            },
                            valueRange = 0f..255f,
                            modifier = Modifier.weight(1f),
                        )
                        Text("%.0f".format(value), style = TextStyle(fontSize = 13.sp, color = theme.text),
                            modifier = Modifier.width(36.dp))
                    }
                }
                Spacer(Modifier.height(6.dp))
                DialogField(hexText, { v ->
                    hexText = v
                    com.inkpdf.android.pdf.hexToRgb(v)?.let { rgb ->
                        r = rgb.first.toFloat(); g = rgb.second.toFloat(); b = rgb.third.toFloat()
                    }
                }, "#rrggbb", theme, KeyboardType.Ascii)
                Spacer(Modifier.height(10.dp))
                Text("Presets", style = TextStyle(fontSize = 12.sp, color = theme.muted))
                Spacer(Modifier.height(6.dp))
                Row(Modifier.horizontalScroll(rememberScrollState())) {
                    (com.inkpdf.android.tools.INK_PRESETS.map { it.second } +
                        com.inkpdf.android.tools.PEN_COLORS.map { it.second } +
                        listOf("#ffe028", "#78eb78", "#ff78be", "#5ab4ff", "#ffa03c", "#ffffff"))
                        .distinct()
                        .forEach { hex ->
                            Box(
                                Modifier
                                    .size(34.dp)
                                    .clip(CircleShape)
                                    .background(Color(android.graphics.Color.parseColor(hex)))
                                    .border(1.dp, theme.borderStrong, CircleShape)
                                    .clickable {
                                        com.inkpdf.android.pdf.hexToRgb(hex)?.let { rgb ->
                                            r = rgb.first.toFloat(); g = rgb.second.toFloat(); b = rgb.third.toFloat()
                                            hexText = hex
                                        }
                                    },
                            )
                            Spacer(Modifier.width(7.dp))
                        }
                }
            }
        },
        confirmButton = {
            TextButtonTheme("Choose", theme) {
                request.onPick(currentHex())
                onDismiss()
            }
        },
        dismissButton = { TextButtonTheme("Cancel", theme) { onDismiss() } },
    )
}
