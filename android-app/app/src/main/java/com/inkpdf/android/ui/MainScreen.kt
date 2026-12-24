package com.inkpdf.android.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.print.PrintManager
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import com.inkpdf.android.pdf.Pt
import com.inkpdf.android.theme.InkTheme
import com.inkpdf.android.tools.Tool
import com.inkpdf.android.ui.chrome.*
import com.inkpdf.android.ui.dialogs.*
import com.inkpdf.android.ui.icons.InkIcon
import com.inkpdf.android.ui.sidebar.Sidebar
import com.inkpdf.android.ui.viewer.LruBitmapCache
import com.inkpdf.android.ui.viewer.PdfViewport
import com.inkpdf.android.viewmodel.DocumentState
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.viewmodel.Sheet
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

fun displayNameOf(context: Context, uri: Uri): String {
    var name: String? = null
    try {
        context.contentResolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) name = c.getString(0)
        }
    } catch (_: Exception) { }
    return name ?: uri.lastPathSegment?.substringAfterLast('/') ?: "Document.pdf"
}

fun takePersistable(context: Context, uri: Uri, write: Boolean = false) {
    try {
        val flags = if (write) Intent.FLAG_GRANT_WRITE_URI_PERMISSION else Intent.FLAG_GRANT_READ_URI_PERMISSION
        context.contentResolver.takePersistableUriPermission(uri, flags or Intent.FLAG_GRANT_READ_URI_PERMISSION)
    } catch (_: Exception) { }
}

/**
 * Root screen. The desktop office-suite layout (header bar, tool pill,
 * wrapping format row, oval tabs, status bar) reflowed for a phone:
 * everything stays in the same order and roles; overflow goes to the ☰
 * sheet; the sidebar is a drawer in portrait and docked in landscape/wide;
 * the find bar moves to the bottom so it sits above the keyboard; and the
 * whole column takes the IME inset so the format bar, find bar, caret and
 * dialogs always stay above the on-screen keyboard.
 */
@Composable
fun InkPdfRoot(
    vm: MainViewModel,
    pendingIntentUri: Uri?,
    onIntentConsumed: () -> Unit,
) {
    val context = LocalContext.current
    val theme = vm.theme
    val scope = rememberCoroutineScope()

    // wide enough to dock the sidebar like the desktop (tablet / landscape)
    fun isWideScreen(): Boolean {
        val metrics = context.resources.displayMetrics
        return metrics.widthPixels / metrics.density >= 600
    }

    fun isNarrowScreen(): Boolean = !isWideScreen()
    val bitmapCache = remember { LruBitmapCache(vm.settings.cacheMb.toLong() * 1024 * 1024) }
    var showSymbols by remember { mutableStateOf(false) }
    var showTimerSet by remember { mutableStateOf(false) }
    var presentationSavedMode by remember { mutableStateOf<com.inkpdf.android.tools.PageMode?>(null) }

    // ---- launchers ------------------------------------------------------
    val openDocLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            takePersistable(context, uri)
            vm.openFromUri(uri, displayNameOf(context, uri))
        }
    }
    val openSideLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            takePersistable(context, uri)
            vm.openFromUri(uri, displayNameOf(context, uri), asSidePane = true)
        }
    }
    val saveCopyLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri ->
        if (uri != null) {
            takePersistable(context, uri, write = true)
            vm.copyWorkingTo(uri)
        }
    }
    val saveLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri ->
        if (uri != null) {
            takePersistable(context, uri, write = true)
            val doc = vm.focusedDoc ?: vm.activeDoc
            if (doc != null) {
                doc.destUriString = uri.toString()
                doc.destName = displayNameOf(context, uri)
            }
            vm.copyWorkingTo(uri)
        }
    }
    val answersLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri ->
        if (uri != null) {
            takePersistable(context, uri, write = true)
            vm.exportAnswersTo(uri) { }
        }
    }
    val pngDirLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            takePersistable(context, uri, write = true)
            val doc = vm.focusedDoc ?: vm.activeDoc ?: return@rememberLauncherForActivityResult
            scope.launch {
                val tree = androidx.documentfile.provider.DocumentFile.fromTreeUri(context, uri) ?: return@launch
                val baseName = doc.displayName.removeSuffix(".pdf")
                var written = 0
                for (page in 0 until doc.pageCount) {
                    val bmp = vm.renderPageBitmap(doc, page, 2f) ?: continue
                    val file = tree.createFile("image/png", "$baseName-p${page + 1}.png") ?: continue
                    context.contentResolver.openOutputStream(file.uri)?.use { out ->
                        bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, out)
                    }
                    bmp.recycle()
                    written++
                }
                vm.flash("Exported $written PNG page${if (written == 1) "" else "s"}")
            }
        }
    }

    // wire VM action callbacks (same slots the desktop menu actions occupy)
    LaunchedEffect(Unit) {
        vm.requestOpenFile = { openDocLauncher.launch(arrayOf("application/pdf")) }
        vm.requestMarkScheme = { openSideLauncher.launch(arrayOf("application/pdf")) }
        vm.requestSave = { saveLauncher.launch(vm.focusedDoc?.displayName ?: "document.pdf") }
        vm.requestSaveCopy = { saveCopyLauncher.launch("copy.pdf") }
        vm.requestExportFlattened = { saveCopyLauncher.launch("flattened.pdf") }
        vm.requestExportAnswers = { answersLauncher.launch("answers-only.pdf") }
        vm.requestExportPng = { pngDirLauncher.launch(null) }
        vm.requestPrint = {
            val doc = vm.focusedDoc ?: vm.activeDoc
            if (doc != null) {
                val manager = context.getSystemService(Context.PRINT_SERVICE) as PrintManager
                manager.print(
                    "InkPDF — ${doc.displayName}",
                    InkPdfPrintAdapter(vm, doc),
                    null,
                )
            }
        }
    }

    // VIEW / SEND intents
    LaunchedEffect(pendingIntentUri) {
        val uri = pendingIntentUri ?: return@LaunchedEffect
        takePersistable(context, uri)
        vm.openFromUri(uri, displayNameOf(context, uri))
        onIntentConsumed()
    }
    // split-view page sync (Settings.syncedScroll)
    val activeDoc = vm.activeDoc
    LaunchedEffect(activeDoc?.currentPage, vm.splitActive, vm.settings.syncedScroll) {
        val main = vm.activeDoc
        val side = vm.sideDoc
        if (vm.splitActive && vm.settings.syncedScroll && main != null && side != null && !vm.sideFocused) {
            if (side.currentPage != main.currentPage && side.pageInfos.isNotEmpty()) {
                side.gotoPage(main.currentPage, recordHistory = false)
            }
        }
    }
    // autosave recovery every 30 s (PC parity)
    LaunchedEffect(Unit) {
        while (true) {
            delay(30_000)
            vm.autosaveRecovery()
        }
    }
    // snapshot -> clipboard
    LaunchedEffect(vm.snapshotBitmap) {
        val bmp = vm.snapshotBitmap ?: return@LaunchedEffect
        try {
            val dir = File(context.cacheDir, "snapshots").apply { mkdirs() }
            val file = File(dir, "snapshot-${System.currentTimeMillis()}.png")
            file.outputStream().use { bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
            val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
            val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            clipboard.setPrimaryClip(ClipData.newUri(context.contentResolver, "InkPDF snapshot", uri))
            vm.flash("Snapshot copied to clipboard")
        } catch (_: Exception) {
            vm.flash("Snapshot could not be copied")
        }
        bmp.recycle()
        vm.snapshotBitmap = null
    }
    // presentation mode: single-page, remembered mode restore
    LaunchedEffect(vm.presentation) {
        val doc = vm.focusedDoc ?: vm.activeDoc
        if (vm.presentation && doc != null) {
            if (presentationSavedMode == null) presentationSavedMode = doc.pageMode
            doc.pageMode = com.inkpdf.android.tools.PageMode.SINGLE
        } else if (presentationSavedMode != null && doc != null) {
            doc.pageMode = presentationSavedMode!!
            presentationSavedMode = null
        }
    }

    // hardware-keyboard tool shortcuts (when no text session/sheet is up)
    fun handleHardwareKey(event: KeyEvent): Boolean {
        val doc = vm.focusedDoc ?: vm.activeDoc ?: return false
        if (vm.sheet != Sheet.None || doc.writeSession != null || doc.editSession != null) return false
        if (event.type != KeyEventType.KeyDown) return false
        val ctrl = event.isCtrlPressed
        if (ctrl) {
            return when (event.key) {
                Key.F -> { vm.findVisible = true; true }
                Key.G -> { vm.sheet = Sheet.GotoPage; true }
                Key.S -> {
                    if (event.isShiftPressed) true else { vm.saveCurrentRequest(); true }
                }
                Key.Z -> { if (event.isShiftPressed) vm.redo(doc) else vm.undo(doc); true }
                Key.Y -> { vm.redo(doc); true }
                Key.O -> { vm.requestOpenFile?.invoke(); true }
                Key.W -> { vm.closeTab(vm.tabs.indexOf(doc)); true }
                Key.T -> { vm.sheet = Sheet.Timer; true }
                Key.K -> { vm.sheet = Sheet.CommandPalette; true }
                Key.Equals, Key.Plus -> { vm.zoomIn(doc); true }
                Key.Minus -> { vm.zoomOut(doc); true }
                Key.Zero -> { vm.zoomReset(doc); true }
                Key.One -> { vm.fitWidth(doc); true }
                Key.Two -> { vm.fitPage(doc); true }
                Key.N -> {
                    // Ctrl+Shift+N insert blank page
                    if (event.isShiftPressed) { vm.sheet = Sheet.InsertPage(doc.currentPage, "after"); true } else false
                }
                Key.P -> { vm.requestPrint?.invoke(); true }
                Key.Backspace -> { doc.writeSession?.deleteBefore(context, word = true); true }
                else -> false
            }
        }
        if (event.isAltPressed) {
            return when (event.key) {
                Key.DirectionLeft -> { doc.historyGo(true); true }
                Key.DirectionRight -> { doc.historyGo(false); true }
                else -> false
            }
        }
        val toolForKey = when (event.key.nativeKeyCode) {
            android.view.KeyEvent.KEYCODE_W -> Tool.WRITE
            android.view.KeyEvent.KEYCODE_S -> Tool.SELECT
            android.view.KeyEvent.KEYCODE_H -> Tool.HIGHLIGHT
            android.view.KeyEvent.KEYCODE_U -> Tool.UNDERLINE
            android.view.KeyEvent.KEYCODE_X -> Tool.STRIKEOUT
            android.view.KeyEvent.KEYCODE_D -> Tool.DRAW
            android.view.KeyEvent.KEYCODE_N -> Tool.NOTE
            android.view.KeyEvent.KEYCODE_E -> Tool.EDIT
            android.view.KeyEvent.KEYCODE_I -> Tool.EYEDROPPER
            android.view.KeyEvent.KEYCODE_G -> Tool.ERASER
            android.view.KeyEvent.KEYCODE_C -> Tool.SCROLL
            else -> null
        }
        if (toolForKey != null) {
            vm.setTool(doc, toolForKey)
            return true
        }
        return when (event.key) {
            Key.DirectionRight -> { vm.nextPage(doc); true }
            Key.DirectionLeft -> { vm.previousPage(doc); true }
            Key.PageDown -> { vm.nextPage(doc); true }
            Key.PageUp -> { vm.previousPage(doc); true }
            Key.F5 -> { vm.togglePresentation(doc); true }
            Key.F11 -> { vm.toggleFullscreen(); true }
            Key.F9 -> { vm.toggleSidebar(); true }
            Key.F12 -> { doc.debugLines = !doc.debugLines; true }
            Key.T -> { vm.sheet = Sheet.Timer; true }
            Key.Escape -> {
                vm.findVisible = false
                true
            }
            else -> false
        }
    }

    fun handleBack(): Boolean {
        val doc = vm.focusedDoc ?: vm.activeDoc
        when {
            vm.colorPicker != null -> { vm.colorPicker = null; return true }
            vm.sheet is Sheet.Settings -> { vm.sheet = Sheet.None; return true }
            vm.sheet != Sheet.None -> { vm.sheet = Sheet.None; return true }
            showSymbols -> { showSymbols = false; return true }
            doc?.editSession != null -> { doc.editSession = null; vm.flash("Edit cancelled"); return true }
            doc?.writeSession != null -> { vm.endWriteSession(doc, commit = true); return true }
            vm.findVisible -> { vm.findVisible = false; return true }
            vm.presentation -> { vm.presentation = false; return true }
            vm.splitActive && vm.sidebarOpen && isNarrowScreen() -> { vm.sidebarOpen = false; return true }
            vm.splitActive -> { vm.closeSidePane(); return true }
            vm.sidebarOpen && isNarrowScreen() -> { vm.sidebarOpen = false; return true }
            else -> return false
        }
    }
    BackHandler(enabled = true) {
        if (!handleBack()) {
            // fall through: activity default (exit) — re-dispatch by finishing
            (context as? android.app.Activity)?.finish()
        }
    }

    // phones start with the drawer closed (the PC default is a docked panel)
    LaunchedEffect(Unit) {
        if (!isWideScreen()) vm.sidebarOpen = false
    }

    val focused = vm.focusedDoc
    val showFormatBar = focused?.let {
        it.tool.isTextTool || it.writeSession != null || it.editSession != null
    } ?: false

    Box(
        Modifier
            .fillMaxSize()
            .background(theme.window)
            .onPreviewKeyEvent { handleHardwareKey(it) },
    ) {
        if (vm.sheet is Sheet.Settings) {
            SettingsScreen(vm) { vm.sheet = Sheet.None }
        } else {
            Column(
                Modifier
                    .fillMaxSize()
                    .windowInsetsPadding(WindowInsets.systemBars)
                    .imePadding(),
            ) {
                if (!vm.presentation) {
                    HeaderBar(vm)
                    ToolPillRow(vm)
                    if (showFormatBar) {
                        FormatBar(vm, onSymbols = { showSymbols = true })
                    }
                    TabsRow(vm)
                }
                Box(Modifier.weight(1f).fillMaxWidth()) {
                    val doc = vm.activeDoc
                    if (doc == null) {
                        WelcomeScreen(vm, theme, onOpen = { vm.requestOpenFile?.invoke() })
                    } else {
                        val wide = isWideScreen()
                        if (wide && vm.sidebarOpen) {
                            Row(Modifier.fillMaxSize()) {
                                Box(Modifier.width(300.dp).fillMaxHeight()) {
                                    Sidebar(vm, doc, Modifier.fillMaxSize())
                                }
                                Box(Modifier.width(1.dp).fillMaxHeight().background(theme.border))
                                DocumentArea(vm, doc, bitmapCache, theme, Modifier.weight(1f))
                            }
                        } else {
                            DocumentArea(vm, doc, bitmapCache, theme, Modifier.fillMaxSize())
                            if (vm.sidebarOpen) {
                                // portrait drawer over a scrim
                                Box(
                                    Modifier
                                        .fillMaxSize()
                                        .background(Color.Black.copy(alpha = 0.32f))
                                        .clickable { vm.sidebarOpen = false },
                                )
                                Box(
                                    Modifier
                                        .widthIn(max = 340.dp)
                                        .fillMaxWidth(0.85f)
                                        .fillMaxHeight()
                                        .background(theme.panel)
                                        .border(0.dp, Color.Transparent),
                                ) {
                                    Sidebar(vm, doc, Modifier.fillMaxSize()) { vm.sidebarOpen = false }
                                }
                            }
                        }
                    }
                    // exam timer overlay (PC corner card)
                    if (vm.sheet is Sheet.Timer) {
                        TimerOverlayCard(
                            theme = theme,
                            initialMinutes = vm.settings.timerMinutes,
                            onMinutesChanged = { },
                            onClose = { vm.sheet = Sheet.None },
                            onAskMinutes = { showTimerSet = true },
                            modifier = Modifier
                                .align(Alignment.TopEnd)
                                .padding(10.dp),
                        )
                    }
                    // selection / object action bars float above the status bar
                    val fdoc = vm.focusedDoc
                    if (fdoc != null && !vm.presentation) {
                        Column(
                            Modifier
                                .align(Alignment.BottomCenter)
                                .fillMaxWidth()
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                        ) {
                            if (fdoc.selection != null && fdoc.tool == Tool.SELECT) {
                                SelectionBar(vm, fdoc, theme)
                            } else if (fdoc.selectedWriteId != null) {
                                WriteSelectionBar(vm, fdoc, theme)
                            } else if (fdoc.selectedAnnotId != null) {
                                AnnotSelectionBar(vm, fdoc, theme)
                            }
                        }
                    }
                    if (vm.snapshotArmed) {
                        Surface(
                            shape = RoundedCornerShape(999.dp),
                            color = theme.accent,
                            modifier = Modifier.align(Alignment.TopCenter).padding(top = 10.dp),
                        ) {
                            Text(
                                "Drag a region to snapshot · Back to cancel",
                                style = TextStyle(fontSize = 13.sp, color = theme.accentText),
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
                            )
                        }
                    }
                    if (vm.presentation) {
                        // minimal paging affordances (chrome is hidden)
                        val pdoc = vm.focusedDoc ?: vm.activeDoc
                        if (pdoc != null) {
                            Box(
                                Modifier.align(Alignment.CenterStart).size(56.dp)
                                    .clip(RoundedCornerShape(999.dp))
                                    .background(Color.Black.copy(alpha = 0.25f))
                                    .clickable { vm.previousPage(pdoc) },
                                contentAlignment = Alignment.Center,
                            ) { InkIcon("chevron_left", Color.White, Modifier.size(28.dp)) }
                            Box(
                                Modifier.align(Alignment.CenterEnd).size(56.dp)
                                    .clip(RoundedCornerShape(999.dp))
                                    .background(Color.Black.copy(alpha = 0.25f))
                                    .clickable { vm.nextPage(pdoc) },
                                contentAlignment = Alignment.Center,
                            ) { InkIcon("chevron_right", Color.White, Modifier.size(28.dp)) }
                        }
                    }
                }
                if (vm.findVisible && !vm.presentation && vm.activeDoc != null) {
                    FindBar(vm)
                }
                if (!vm.presentation) {
                    StatusBar(vm)
                }
            }
        }

        // ---- sheets & dialogs --------------------------------------------
        when (val sheet = vm.sheet) {
            Sheet.AppMenu -> AppMenuSheet(vm)
            Sheet.InkStyle -> InkStyleSheet(vm)
            Sheet.CommandPalette -> CommandPaletteSheet(vm) { vm.sheet = Sheet.None }
            is Sheet.InsertPage -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) {
                    InsertPageSheet(vm, doc, sheet.anchor, sheet.position) { vm.sheet = Sheet.None }
                } else {
                    LaunchedEffect(Unit) { vm.sheet = Sheet.None }
                }
            }
            Sheet.FormFiller -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) FormFillerSheet(vm, doc) { vm.sheet = Sheet.None }
            }
            is Sheet.NotePrompt -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) NotePromptDialog(vm, doc, sheet.page, sheet.x, sheet.y) { vm.sheet = Sheet.None }
            }
            is Sheet.FreeTextPrompt -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) FreeTextPromptDialog(vm, doc, sheet.page, sheet.rect) { vm.sheet = Sheet.None }
            }
            is Sheet.BookmarkAdd -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) BookmarkAddDialog(vm, doc, sheet.page) { vm.sheet = Sheet.None }
            }
            Sheet.Properties -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) PropertiesDialog(vm, doc) { vm.sheet = Sheet.None }
            }
            Sheet.WordCount -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) WordCountDialog(vm, doc) { vm.sheet = Sheet.None }
            }
            Sheet.About -> AboutDialog(vm) { vm.sheet = Sheet.None }
            Sheet.ShortcutsHelp -> ShortcutsDialog(vm) { vm.sheet = Sheet.None }
            Sheet.GotoPage -> {
                val doc = vm.focusedDoc ?: vm.activeDoc
                if (doc != null) GotoPageDialog(vm, doc) { vm.sheet = Sheet.None }
            }
            is Sheet.PasswordPrompt -> {
                val doc = vm.docFor(sheet.docId)
                if (doc != null) PasswordDialog(vm, doc) { vm.sheet = Sheet.None }
            }
            is Sheet.RecoveryPrompt -> RecoveryDialog(vm, sheet.docId) { vm.sheet = Sheet.None }
            is Sheet.Confirm -> ConfirmDialog(vm, sheet) { vm.sheet = Sheet.None }
            else -> Unit
        }
        if (showSymbols) {
            val doc = vm.focusedDoc ?: vm.activeDoc
            if (doc != null) {
                SymbolsSheet(vm, doc) { showSymbols = false }
            }
        }
        vm.colorPicker?.let { request ->
            ColorPickerDialog(vm, request) { vm.colorPicker = null }
        }
        if (showTimerSet) {
            TimerSetDialog(theme, vm.settings.timerMinutes, onDismiss = { showTimerSet = false }) { minutes ->
                vm.settings.timerMinutes = minutes
                vm.persistSettings()
            }
        }
    }

}

@Composable
private fun DocumentArea(
    vm: MainViewModel,
    doc: DocumentState,
    bitmapCache: LruBitmapCache,
    theme: InkTheme,
    modifier: Modifier = Modifier,
) {
    val side = vm.sideDoc
    if (vm.splitActive && side != null) {
        BoxWithConstraints(modifier) {
            val landscapeSplit = maxWidth >= 600.dp
            if (landscapeSplit) {
                Row(Modifier.fillMaxSize()) {
                    PaneBox(vm, doc, bitmapCache, theme, focused = !vm.sideFocused, modifier = Modifier.weight(1f))
                    Box(Modifier.width(1.dp).fillMaxHeight().background(theme.borderStrong))
                    PaneBox(vm, side, bitmapCache, theme, focused = vm.sideFocused, modifier = Modifier.weight(1f))
                }
            } else {
                Column(Modifier.fillMaxSize()) {
                    PaneBox(vm, doc, bitmapCache, theme, focused = !vm.sideFocused, modifier = Modifier.weight(1f))
                    Box(Modifier.height(1.dp).fillMaxWidth().background(theme.borderStrong))
                    PaneBox(vm, side, bitmapCache, theme, focused = vm.sideFocused, modifier = Modifier.weight(1f))
                }
            }
        }
    } else {
        PdfViewport(vm, doc, modifier = modifier.clipToBounds(), bitmapCache = bitmapCache)
    }
}

@Composable
private fun PaneBox(
    vm: MainViewModel,
    doc: DocumentState,
    bitmapCache: LruBitmapCache,
    theme: InkTheme,
    focused: Boolean,
    modifier: Modifier = Modifier,
) {
    Box(modifier) {
        PdfViewport(
            vm, doc,
            modifier = Modifier.fillMaxSize().clipToBounds(),
            bitmapCache = bitmapCache,
            onFocusPane = { vm.setFocusedPane(doc === vm.sideDoc) },
        )
        if (focused && vm.splitActive) {
            Box(
                Modifier
                    .fillMaxSize()
                    .border(2.dp, theme.accent.copy(alpha = 0.55f)),
            )
        }
        Text(
            doc.displayName,
            style = TextStyle(fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = theme.muted),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier
                .align(Alignment.TopStart)
                .padding(8.dp)
                .clip(RoundedCornerShape(6.dp))
                .background(theme.panel.copy(alpha = 0.85f))
                .padding(horizontal = 8.dp, vertical = 4.dp),
        )
    }
}

@Composable
private fun WelcomeScreen(vm: MainViewModel, theme: InkTheme, onOpen: () -> Unit) {
    Column(
        Modifier
            .fillMaxSize()
            .background(theme.dialogBg)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 40.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Surface(
            shape = RoundedCornerShape(14.dp),
            color = theme.panel,
            border = androidx.compose.foundation.BorderStroke(1.dp, theme.borderStrong),
            modifier = Modifier.widthIn(max = 460.dp).fillMaxWidth(),
        ) {
            Column(Modifier.padding(horizontal = 24.dp, vertical = 22.dp)) {
                Text(
                    "InkPDF",
                    style = TextStyle(fontSize = 26.sp, fontWeight = FontWeight.Bold, color = theme.text),
                    textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(8.dp))
                Text(
                    "Fast PDF reader with Direct-Write handwriting, annotations and style-matched text editing.",
                    style = TextStyle(fontSize = 14.sp, color = theme.muted),
                    textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
                Box(
                    Modifier
                        .fillMaxWidth()
                        .height(48.dp)
                        .clip(RoundedCornerShape(10.dp))
                        .background(theme.accent)
                        .clickable(onClick = onOpen),
                    contentAlignment = Alignment.Center,
                ) {
                    Text("Open PDF…", style = TextStyle(fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = theme.accentText))
                }
                Spacer(Modifier.height(10.dp))
                Text(
                    "Or open a PDF from another app with Share.",
                    style = TextStyle(fontSize = 13.sp, color = theme.muted),
                    textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth(),
                )
                if (vm.settings.lastFiles.isNotEmpty()) {
                    Spacer(Modifier.height(16.dp))
                    Text("Recent files", style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = theme.text))
                    Spacer(Modifier.height(6.dp))
                    vm.settings.lastFiles.take(10).forEach { recent ->
                        Text(
                            recent.name,
                            style = TextStyle(fontSize = 14.sp, color = theme.text),
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(7.dp))
                                .clickable { vm.reopenRecent(recent) }
                                .padding(horizontal = 8.dp, vertical = 10.dp),
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SelectionBar(vm: MainViewModel, doc: DocumentState, theme: InkTheme) {
    val context = LocalContext.current
    val sel = doc.selection ?: return
    ActionSurface(theme) {
        Text(
            "${sel.wordIndices.size} words selected",
            style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = theme.text),
            modifier = Modifier.weight(1f, fill = false).padding(end = 8.dp),
            maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
        BarAction("Copy", theme) {
            val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            vm.copySelection(doc, clipboard)
        }
        BarAction("Highlight", theme) { vm.addSelectionMark(doc, "Highlight") }
        BarAction("Underline", theme) { vm.addSelectionMark(doc, "Underline") }
        BarAction("Strike", theme) { vm.addSelectionMark(doc, "StrikeOut") }
        BarAction("Squiggle", theme) { vm.addSelectionMark(doc, "Squiggly") }
        BarAction("Note", theme) {
            val words = doc.wordsCache[sel.page] ?: return@BarAction
            val first = words.getOrNull(sel.wordIndices.firstOrNull() ?: 0) ?: return@BarAction
            vm.sheet = com.inkpdf.android.viewmodel.Sheet.NotePrompt(sel.page, first.rect.x0, first.rect.y0)
        }
        BarAction("Edit", theme) {
            val words = doc.wordsCache[sel.page] ?: return@BarAction
            val first = words.getOrNull(sel.wordIndices.firstOrNull() ?: 0) ?: return@BarAction
            vm.setTool(doc, Tool.EDIT)
            vm.editAtRequest = sel.page to Pt(first.baseline.x, first.baseline.y)
        }
        BarAction("×", theme) { doc.selection = null }
    }
}

@Composable
private fun WriteSelectionBar(vm: MainViewModel, doc: DocumentState, theme: InkTheme) {
    val context = LocalContext.current
    val opId = doc.selectedWriteId ?: return
    ActionSurface(theme) {
        BarAction("Edit", theme) {
            val op = vm.getWriteOp(doc, opId)
            if (op != null) {
                val page = doc.opPage(op) ?: return@BarAction
                vm.setTool(doc, Tool.WRITE)
                vm.beginWriteSession(doc, page, 0f, 0f, existingOp = op)
            }
        }
        BarAction("Copy", theme) {
            val op = vm.getWriteOp(doc, opId) ?: return@BarAction
            val text = vm.readWriteLines(op).joinToString("\n") { it.text }
            if (text.isNotEmpty()) {
                val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                clipboard.setPrimaryClip(ClipData.newPlainText("InkPDF writing", text))
                vm.flash("Copied typed text")
            }
        }
        BarAction("Duplicate", theme) { vm.duplicateWriteOp(doc, opId) }
        BarAction("A+", theme) { vm.resizeWriteOp(doc, opId, delta = 2f) }
        BarAction("A−", theme) { vm.resizeWriteOp(doc, opId, delta = -2f) }
        BarAction("Delete", theme) { vm.deleteWriteOp(doc, opId) }
        BarAction("×", theme) { doc.selectedWriteId = null }
    }
}

@Composable
private fun AnnotSelectionBar(vm: MainViewModel, doc: DocumentState, theme: InkTheme) {
    val entry = doc.annotEntries.firstOrNull { it.id == doc.selectedAnnotId } ?: return
    ActionSurface(theme) {
        Text(
            "${entry.subtype} · p. ${entry.page + 1} — drag to move",
            style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = theme.text),
            modifier = Modifier.weight(1f, fill = false).padding(end = 8.dp),
            maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
        BarAction("Recolor…", theme) {
            vm.colorPicker = com.inkpdf.android.viewmodel.ColorPickerRequest("Annotation color", entry.colorHex) { hex ->
                vm.recolourAnnot(doc, entry, hex)
            }
        }
        BarAction("Delete", theme) { vm.deleteAnnot(doc, entry) }
        BarAction("×", theme) { doc.selectedAnnotId = null }
    }
}

@Composable
private fun ActionSurface(theme: InkTheme, content: @Composable RowScope.() -> Unit) {
    Surface(
        shape = RoundedCornerShape(14.dp),
        color = theme.panel,
        border = androidx.compose.foundation.BorderStroke(1.dp, theme.borderStrong),
        shadowElevation = 6.dp,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            Modifier
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 10.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            content()
        }
    }
}

@Composable
private fun BarAction(label: String, theme: InkTheme, onClick: () -> Unit) {
    Text(
        label,
        style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = theme.accent),
        modifier = Modifier
            .clip(RoundedCornerShape(8.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 8.dp),
        maxLines = 1,
    )
}
