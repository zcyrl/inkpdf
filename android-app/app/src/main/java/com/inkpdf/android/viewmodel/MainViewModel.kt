package com.inkpdf.android.viewmodel

import android.app.Application
import android.graphics.Bitmap
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.inkpdf.android.analysis.AnswerBlock
import com.inkpdf.android.analysis.AnswerLine
import com.inkpdf.android.editor.HandwritingFonts
import com.inkpdf.android.editor.WriteSession
import com.inkpdf.android.editor.WritingStyle
import com.inkpdf.android.pdf.AnnotEntry
import com.inkpdf.android.pdf.DocMetadata
import com.inkpdf.android.pdf.PdfEngine
import com.inkpdf.android.pdf.RectPt
import com.inkpdf.android.pdf.buildAnswersOnlyDoc
import com.inkpdf.android.pdf.hexToRgb
import com.inkpdf.android.pdf.loadDoc
import com.inkpdf.android.pdf.rgbToHex
import com.inkpdf.android.session.InkSettings
import com.inkpdf.android.session.Operation
import com.inkpdf.android.session.RecentFile
import com.inkpdf.android.session.SessionData
import com.inkpdf.android.session.SettingsStore
import com.inkpdf.android.session.Store
import com.inkpdf.android.session.activeWriteOps
import com.inkpdf.android.session.annotDeleteOp
import com.inkpdf.android.session.annotModifyOp
import com.inkpdf.android.session.annotOp
import com.inkpdf.android.session.editOp
import com.inkpdf.android.session.formOp
import com.inkpdf.android.session.ocrOp
import com.inkpdf.android.session.pageInsertOp
import com.inkpdf.android.session.pageDeleteOp
import com.inkpdf.android.session.pageRotateOp
import com.inkpdf.android.session.rewriteOp
import com.inkpdf.android.session.writeOp
import com.inkpdf.android.theme.THEMES
import com.inkpdf.android.theme.getTheme
import com.inkpdf.android.tools.ColorMode
import com.inkpdf.android.tools.PageMode
import com.inkpdf.android.tools.Tool
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.util.UUID
import kotlin.math.abs

/** Sheets/dialogs presented over the main screen (phone adaptation of PC dialogs). */
sealed interface Sheet {
    data object None : Sheet
    data object AppMenu : Sheet
    data object InkStyle : Sheet
    data object Settings : Sheet
    data object Timer : Sheet
    data object CommandPalette : Sheet
    data object ShortcutsHelp : Sheet
    data object About : Sheet
    data object Properties : Sheet
    data object WordCount : Sheet
    data object GotoPage : Sheet
    data class InsertPage(val anchor: Int, val position: String) : Sheet
    data object FormFiller : Sheet
    data class NotePrompt(val page: Int, val x: Float, val y: Float) : Sheet
    data class FreeTextPrompt(val page: Int, val rect: RectPt) : Sheet
    data class PasswordPrompt(val docId: String) : Sheet
    data class BookmarkAdd(val page: Int) : Sheet
    data class Confirm(val title: String, val message: String, val confirmLabel: String = "Delete",
                       val action: () -> Unit) : Sheet
    data class RecoveryPrompt(val docId: String) : Sheet
}

data class ColorPickerRequest(
    val title: String,
    val initialHex: String,
    val onPick: (String) -> Unit,
)

/** Bitmap LRU keyed by (doc, page, bucket, version, colorMode). */
data class BitmapKey(val docId: String, val page: Int, val bucket: Float, val version: Int, val rotation: Int)

class MainViewModel(app: Application) : AndroidViewModel(app) {

    val engine = PdfEngine(app)
    val settings: InkSettings = SettingsStore.load(app)

    var settingsVersion by mutableIntStateOf(0)
    val theme get() = getTheme(settings.theme)

    val tabs = mutableStateListOf<DocumentState>()
    var activeTabIndex by mutableIntStateOf(-1)
    val activeDoc: DocumentState? get() = tabs.getOrNull(activeTabIndex)

    var sideDoc by mutableStateOf<DocumentState?>(null)
    var splitActive by mutableStateOf(false)
    var sideFocused by mutableStateOf(false)

    var sheet by mutableStateOf<Sheet>(Sheet.None)
    var colorPicker by mutableStateOf<ColorPickerRequest?>(null)

    var message by mutableStateOf<String?>(null)
    var messageSeq by mutableIntStateOf(0)

    var writingStyle by mutableStateOf(WritingStyle.fromSettings(settings))
        private set

    // snapshot-region tool (menu action on PC): armed from the app menu
    var snapshotArmed by mutableStateOf(false)
    var snapshotBitmap by mutableStateOf<android.graphics.Bitmap?>(null)

    var findVisible by mutableStateOf(false)
    var findQueryRequest by mutableStateOf<String?>(null)
    var findCase by mutableStateOf(false)
    var findWhole by mutableStateOf(false)
    var editAtRequest by mutableStateOf<Pair<Int, com.inkpdf.android.pdf.Pt>?>(null)
    var presentation by mutableStateOf(false)
    var fullscreenUi by mutableStateOf(false)
    var sidebarOpen by mutableStateOf(settings.sidebarVisible)

    // per-doc rebuild coalescing: latest requested ops version
    private val rebuildRequested = mutableMapOf<String, Int>()
    private val pendingRecovery = mutableMapOf<String, Pair<SessionData?, SessionData>>()

    // -- helpers ---------------------------------------------------------------
    fun flash(text: String) {
        message = text; messageSeq++
        viewModelScope.launch {
            val seq = messageSeq
            delay(4000)
            if (messageSeq == seq) message = null
        }
    }

    fun persistSettings() {
        writingStyle.applyToSettings(settings)
        SettingsStore.save(getApplication(), settings)
        settingsVersion++
    }

    fun applyThemeChoice(themeId: String) {
        settings.theme = themeId
        persistSettings()
        flash("Theme: ${THEMES[themeId]?.name ?: themeId}")
    }

    fun docFor(id: String): DocumentState? =
        tabs.firstOrNull { it.id == id } ?: sideDoc?.takeIf { it.id == id }

    /** Document the chrome (tools, zoom, status) currently acts on. */
    val focusedDoc: DocumentState?
        get() = if (splitActive && sideFocused) sideDoc else activeDoc

    fun setFocusedPane(side: Boolean) {
        if (splitActive) sideFocused = side
    }

    // -- opening documents --------------------------------------------------------
    /**
     * Copy [uri] into the base cache (sha256), restore its sidecar session and
     * open it as a tab. [password] retries a locked file.
     */
    fun openFromUri(
        uri: Uri,
        displayName: String,
        password: String = "",
        asSidePane: Boolean = false,
        onDone: ((DocumentState?) -> Unit)? = null,
    ) {
        viewModelScope.launch {
            val app = getApplication<Application>()
            var wasExisting = false
            val doc = withContext(Dispatchers.IO) {
                try {
                    val incomingDir = File(app.filesDir, "incoming").apply { mkdirs() }
                    val tmp = File(incomingDir, "open-${UUID.randomUUID()}.pdf")
                    Store.copyUriToFile(app, uri, tmp)
                    val sha = Store.sha256File(tmp)
                    // focus an already-open copy of the same file instead of duplicating
                    (tabs.firstOrNull { it.sha256 == sha } ?: sideDoc?.takeIf { it.sha256 == sha })?.let { existing ->
                        tmp.delete()
                        wasExisting = true
                        return@withContext existing
                    }
                    val base = Store.ensureBaseCopy(app, tmp, sha)
                    tmp.delete()
                    val working = File(Store.docsDir(app, sha), "working.pdf")
                    base.inputStream().use { input -> working.outputStream().use { input.copyTo(it) } }
                    val state = DocumentState(
                        id = engine.newDocId(),
                        uriString = uri.toString(),
                        displayName = displayName,
                        baseFile = base,
                        workingFile = working,
                        sha256 = sha,
                        password = password,
                    )
                    // initial view state from settings / remembered position
                    state.pageMode = PageMode.fromId(settings.pageMode)
                    state.colorMode = when {
                        settings.invertColors -> ColorMode.INVERT
                        settings.sepia -> ColorMode.SEPIA
                        else -> ColorMode.NORMAL
                    }
                    state.showAnswers = settings.showAnswers
                    state.rulerVisible = settings.readingRuler
                    state
                } catch (e: Exception) {
                    null
                }
            }
            if (doc == null) {
                flash("Could not open that file")
                onDone?.invoke(null)
                return@launch
            }
            if (!asSidePane && tabs.none { it === doc }) {
                tabs.add(doc); activeTabIndex = tabs.lastIndex
            } else if (asSidePane) {
                sideDoc = doc; splitActive = true; sideFocused = false
            } else {
                activeTabIndex = tabs.indexOf(doc)
            }
            if (wasExisting) {
                onDone?.invoke(doc)
                return@launch
            }
            // session restore: internal sidecar, else PC sidecar beside the file
            val appCtx = getApplication<Application>()
            val sidecar = Store.loadSidecar(appCtx, doc.sha256)
                ?: Store.loadSidecarBeside(appCtx, uri, displayName)
            val recovery = Store.loadRecovery(appCtx, doc.sha256)
            val chosen = sidecar
            if (recovery != null && (chosen == null || recovery.savedAt > chosen.savedAt + 1.0) &&
                (chosen == null || recovery.ops.map { it.id } != chosen.ops.map { it.id })) {
                pendingRecovery[doc.id] = chosen to recovery
                // open the pristine base now; ops are applied after the prompt
                sheet = Sheet.RecoveryPrompt(doc.id)
                openEngineDoc(doc, restored = null, onDone)
            } else {
                openEngineDoc(doc, restored = chosen, onDone)
            }
        }
        Unit
    }

    private fun openEngineDoc(doc: DocumentState, restored: SessionData?, onDone: ((DocumentState?) -> Unit)?) {
        engine.openDocument(doc.id, doc.workingFile, doc.baseFile, doc.password) { result ->
            result.onSuccess { infos ->
                doc.pageInfos = infos
                doc.isOpen = true
                if (restored != null && restored.ops.isNotEmpty()) {
                    doc.undo.replaceAll(restored.ops)
                    doc.bookmarks.clear(); doc.bookmarks.addAll(restored.bookmarks.map { JSONObject(it.toString()) })
                    doc.opsVersion++
                    rebuild(doc) { }
                } else if (restored != null) {
                    doc.bookmarks.clear(); doc.bookmarks.addAll(restored.bookmarks.map { JSONObject(it.toString()) })
                }
                // remembered position
                val pos = settings.positions[doc.sha256]
                if (pos != null) {
                    doc.currentPage = pos.page.coerceIn(0, maxOf(0, doc.pageCount - 1))
                    doc.pendingGotoPage = doc.currentPage
                    if (pos.mode.isNotBlank()) {
                        try { doc.pageMode = PageMode.fromId(pos.mode) } catch (_: Exception) { }
                    }
                }
                refreshAnnots(doc)
                loadOutline(doc)
                rememberRecent(doc)
                onDone?.invoke(doc)
            }.onFailure {
                // locked PDF? probe with PDFBox
                viewModelScope.launch(Dispatchers.IO) {
                    fun canLoad(pw: String): Boolean = try {
                        loadDoc(doc.baseFile, pw).close(); true
                    } catch (_: Exception) { false }
                    val locked = !canLoad(doc.password) && !canLoad("")
                    withContext(Dispatchers.Main) {
                        if (locked) {
                            doc.needsPassword = true
                            sheet = Sheet.PasswordPrompt(doc.id)
                            flash("This PDF is password protected")
                        } else {
                            doc.errorMessage = "Could not open this PDF"
                            flash("Could not open this PDF")
                        }
                        onDone?.invoke(null)
                    }
                }
            }
        }
    }

    fun submitPassword(docId: String, password: String) {
        val doc = docFor(docId) ?: return
        doc.password = password
        doc.needsPassword = false
        if (sheet is Sheet.PasswordPrompt) sheet = Sheet.None
        val restored = Store.loadSidecar(getApplication(), doc.sha256)
            ?: Store.loadSidecarBeside(getApplication(), Uri.parse(doc.uriString), doc.displayName)
        openEngineDoc(doc, restored) { }
    }

    fun resolveRecovery(docId: String, useRecovery: Boolean) {
        val (sidecarSession, recoverySession) = pendingRecovery.remove(docId) ?: return
        val doc = docFor(docId) ?: return
        val chosen = if (useRecovery) recoverySession else sidecarSession
        if (sheet is Sheet.RecoveryPrompt) sheet = Sheet.None
        if (!useRecovery) Store.clearRecovery(getApplication(), doc.sha256)
        if (chosen != null && chosen.ops.isNotEmpty()) {
            doc.undo.replaceAll(chosen.ops)
            doc.bookmarks.clear(); doc.bookmarks.addAll(chosen.bookmarks.map { JSONObject(it.toString()) })
            doc.opsVersion++
            rebuild(doc) { }
        } else if (chosen != null) {
            doc.bookmarks.clear(); doc.bookmarks.addAll(chosen.bookmarks.map { JSONObject(it.toString()) })
        }
    }

    private fun rememberRecent(doc: DocumentState) {
        settings.rememberFile(RecentFile(doc.sha256, doc.uriString, doc.displayName))
        persistSettings()
    }

    fun reopenRecent(recent: RecentFile) {
        val doc = tabs.firstOrNull { it.sha256 == recent.key }
        if (doc != null) {
            activeTabIndex = tabs.indexOf(doc)
            sheet = Sheet.None
            return
        }
        openFromUri(Uri.parse(recent.uri), recent.name) { sheet = Sheet.None }
    }

    // -- tabs -----------------------------------------------------------------------
    fun selectTab(index: Int) {
        val current = activeDoc
        if (current != null) rememberPosition(current)
        if (index in tabs.indices) activeTabIndex = index
    }

    fun closeTab(index: Int, confirmed: Boolean = false) {
        val doc = tabs.getOrNull(index) ?: return
        if (doc.isDirty && !confirmed) {
            sheet = Sheet.Confirm("Close tab", "“${doc.displayName}” has unsaved changes. Close without saving?",
                "Close") { closeTab(index, confirmed = true); sheet = Sheet.None }
            return
        }
        rememberPosition(doc)
        engine.closeDocument(doc.id)
        rebuildRequested.remove(doc.id)
        tabs.removeAt(index)
        if (tabs.isEmpty()) activeTabIndex = -1
        else activeTabIndex = minOf(activeTabIndex, tabs.lastIndex).coerceAtLeast(0)
    }

    fun closeSidePane() {
        sideDoc?.let { engine.closeDocument(it.id) }
        sideDoc = null
        splitActive = false
        sideFocused = false
    }

    private fun rememberPosition(doc: DocumentState) {
        settings.rememberPosition(doc.sha256, doc.currentPage, doc.zoomFactor, doc.pageMode.id)
        persistSettings()
    }

    // -- ops / rebuild ----------------------------------------------------------------
    fun pushOp(doc: DocumentState, op: Operation) {
        doc.undo.push(op)
        shiftForPageOp(doc, op, forward = true)
        doc.opsVersion++
        doc.selectedWriteId = null
        rebuild(doc) { }
        if (sheet is Sheet.Confirm) sheet = Sheet.None
    }

    /** Push an op without ending an active write session (commit handles that). */
    fun pushOpKeepingSession(doc: DocumentState, op: Operation) {
        doc.undo.push(op)
        shiftForPageOp(doc, op, forward = true)
        doc.opsVersion++
        rebuild(doc) { }
    }

    /** Push several ops with a single rebuild (eraser drags, clear-style batches). */
    fun pushOps(doc: DocumentState, newOps: List<Operation>) {
        if (newOps.isEmpty()) return
        newOps.forEach { doc.undo.push(it) }
        newOps.forEach { shiftForPageOp(doc, it, forward = true) }
        doc.opsVersion++
        rebuild(doc) { }
    }

    // File/print actions that need Activity launchers are wired by the UI layer.
    var requestOpenFile: (() -> Unit)? = null
    var requestSave: (() -> Unit)? = null
    var requestSaveCopy: (() -> Unit)? = null
    var requestExportFlattened: (() -> Unit)? = null
    var requestExportPng: (() -> Unit)? = null
    var requestExportAnswers: (() -> Unit)? = null
    var requestPrint: (() -> Unit)? = null
    var requestMarkScheme: (() -> Unit)? = null

    fun undo(doc: DocumentState) {
        endWriteSession(doc, commit = false)
        doc.undo.undo() ?: return
        val op = doc.undo.redoOps.lastOrNull()
        if (op != null) shiftForPageOp(doc, op, forward = false)
        doc.opsVersion++
        doc.selection = null; doc.selectedWriteId = null; doc.selectedAnnotId = null
        rebuild(doc) { }
    }

    fun redo(doc: DocumentState) {
        val op = doc.undo.redo()
        if (op != null) shiftForPageOp(doc, op, forward = true)
        doc.opsVersion++
        rebuild(doc) { }
    }

    private fun shiftForPageOp(doc: DocumentState, op: Operation, forward: Boolean) {
        when (op.kind) {
            "page_insert" -> {
                val at = op.page; val delta = if (forward) op.int("count", 1) else -op.int("count", 1)
                shiftBookmarksOutline(doc) { p -> if (p >= at) p + delta else p }
            }
            "page_delete" -> {
                val deleted = op.arr("pages")?.let { a -> (0 until a.length()).map { a.optInt(it) }.toSet() } ?: emptySet()
                if (forward) {
                    shiftBookmarksOutline(doc) { p -> if (p in deleted) null else p - deleted.count { it < p } }
                } else {
                    // undoing a delete re-inserts pages at their old slots:
                    // pages after each deleted slot move back up (best effort,
                    // matching the PC restore-shift behaviour)
                    val sorted = deleted.sorted()
                    shiftBookmarksOutline(doc) { p ->
                        var np = p
                        for (d in sorted) if (np >= d) np++
                        np
                    }
                }
            }
        }
    }

    private fun shiftBookmarksOutline(doc: DocumentState, transform: (Int) -> Int?) {
        val newBookmarks = doc.bookmarks.mapNotNull { bm ->
            val p = bm.optInt("page", 0)
            transform(p)?.let { np -> JSONObject(bm.toString()).apply { put("page", np) } }
        }
        doc.bookmarks.clear(); doc.bookmarks.addAll(newBookmarks)
        doc.outline = doc.outline.mapNotNull { e ->
            if (e.page < 0) e else transform(e.page)?.let { e.copy(page = it) }
        }
        doc.questions = doc.questions.mapNotNull { (label, p) ->
            transform(p)?.let { label to it }
        }
    }

    fun rebuild(doc: DocumentState, callback: () -> Unit) {
        val version = doc.opsVersion
        rebuildRequested[doc.id] = version
        engine.rebuild(doc.id, doc.ops(), includeWrites = doc.showAnswers) { result ->
            result.onSuccess { infos ->
                doc.pageInfos = infos
                if (doc.currentPage > infos.lastIndex && infos.isNotEmpty()) {
                    doc.currentPage = infos.lastIndex
                }
                doc.invalidateCaches()
                refreshAnnots(doc)
                if ((rebuildRequested[doc.id] ?: version) != version) {
                    rebuild(doc, callback)
                } else {
                    callback()
                }
            }.onFailure {
                flash("Could not apply edits: ${it.message ?: "error"}")
                callback()
            }
        }
    }

    fun refreshAnnots(doc: DocumentState) {
        engine.annotEntries(doc.id) { entries ->
            doc.annotEntries = entries
        }
    }

    fun loadOutline(doc: DocumentState) {
        if (doc.outlineLoaded) return
        engine.outline(doc.id) { entries, source ->
            doc.outline = entries; doc.outlineSource = source; doc.outlineLoaded = true
        }
    }

    // -- saving ------------------------------------------------------------------------
    fun sessionData(doc: DocumentState): SessionData = SessionData(
        ops = doc.ops(),
        bookmarks = doc.bookmarks.map { JSONObject(it.toString()) },
        sourceSha256 = doc.sha256,
    )

    /** Save sidecar + recovery-clear. Baked PDF written by the UI to [destUri]. */
    fun saveSidecar(doc: DocumentState) {
        val app = getApplication<Application>()
        val data = sessionData(doc)
        Store.saveSidecar(app, doc.sha256, data)
        Store.saveSidecarBeside(app, Uri.parse(doc.uriString), doc.displayName, data)
        Store.clearRecovery(app, doc.sha256)
        doc.savedOpsCount = doc.undo.ops.size
        settingsVersion++
    }

    fun autosaveRecovery() {
        val doc = activeDoc ?: return
        if (!doc.isDirty) return
        Store.saveRecovery(getApplication(), doc.sha256, sessionData(doc))
    }

    fun copyWorkingTo(uri: Uri) {
        viewModelScope.launch(Dispatchers.IO) {
            val doc = activeDoc ?: return@launch
            withContext(Dispatchers.Main) { }
            val app = getApplication<Application>()
            app.contentResolver.openOutputStream(uri, "wt")?.use { out ->
                doc.workingFile.inputStream().use { it.copyTo(out) }
            }
            withContext(Dispatchers.Main) {
                flash("Saved")
            }
        }
    }

    // -- navigation ---------------------------------------------------------------------
    fun gotoPage(doc: DocumentState, page: Int, recordHistory: Boolean = true) {
        doc.gotoPage(page, recordHistory)
        doc.selection = null
    }

    fun nextPage(doc: DocumentState) = gotoPage(doc, doc.currentPage + 1)
    fun previousPage(doc: DocumentState) = gotoPage(doc, doc.currentPage - 1)

    fun setPageMode(doc: DocumentState, mode: PageMode) {
        doc.pageMode = mode
        settings.pageMode = mode.id
        persistSettings()
    }

    fun setColorMode(doc: DocumentState, mode: ColorMode) {
        doc.colorMode = mode
        settings.invertColors = mode == ColorMode.INVERT
        settings.sepia = mode == ColorMode.SEPIA
        persistSettings()
    }

    fun rotateView(doc: DocumentState) {
        doc.viewRotation = (doc.viewRotation + 1) % 4
        flash("View rotated ${doc.viewRotation * 90}°")
    }

    fun resetViewRotation(doc: DocumentState) {
        doc.viewRotation = 0
    }

    fun rotateCurrentPage(doc: DocumentState) {
        pushOp(doc, pageRotateOp(listOf(doc.currentPage), 90))
        flash("Page rotated 90°")
    }

    // -- zoom ------------------------------------------------------------------------------
    private fun fitBase(doc: DocumentState): Float {
        val info = doc.pageInfos.getOrNull(doc.currentPage) ?: return 1f
        val dispW = if (doc.viewRotation % 2 == 1) info.displayH else info.displayW
        val vw = doc.viewportWPx.toFloat()
        return if (vw > 0f && dispW > 0f) vw / dispW else 1f
    }

    fun fitBasePxPerPt(doc: DocumentState): Float = fitBase(doc)

    fun zoomIn(doc: DocumentState) {
        doc.zoomFactor = (doc.zoomFactor * 1.25f).coerceIn(0.1f, 12f)
    }

    fun zoomOut(doc: DocumentState) {
        doc.zoomFactor = (doc.zoomFactor / 1.25f).coerceIn(0.1f, 12f)
    }

    fun zoomReset(doc: DocumentState) {
        // actual size ≈ physical size at screen density dpr (pt->px = density/72)
        val density = getApplication<Application>().resources.displayMetrics.densityDpi / 72f
        val base = fitBase(doc)
        doc.zoomFactor = if (base > 0f) (density / base).coerceIn(0.1f, 12f) else 1f
    }

    fun fitWidth(doc: DocumentState) { doc.zoomFactor = 1f; flash("Fit width") }
    fun fitPage(doc: DocumentState) {
        val info = doc.pageInfos.getOrNull(doc.currentPage) ?: return
        val dispW = if (doc.viewRotation % 2 == 1) info.displayH else info.displayW
        val dispH = if (doc.viewRotation % 2 == 1) info.displayW else info.displayH
        val base = fitBase(doc)
        val fitH = if (doc.viewportHPx > 0 && dispH > 0f) doc.viewportHPx.toFloat() / dispH else base
        doc.zoomFactor = (minOf(base, fitH) / base).coerceIn(0.1f, 12f)
        doc.pendingGotoPage = doc.currentPage; doc.pendingGotoSerial++
        flash("Fit page")
    }

    fun setZoomPreset(doc: DocumentState, percent: Int) {
        doc.zoomFactor = (percent / 100f).coerceIn(0.1f, 12f)
    }

    fun zoomPercent(doc: DocumentState): Int = (doc.zoomFactor * 100).toInt()

    // -- tool & style -----------------------------------------------------------------------
    fun setTool(doc: DocumentState, tool: Tool) {
        if (doc.tool.isTextTool && tool != doc.tool) endWriteSession(doc, commit = true)
        doc.tool = tool
        doc.selection = null
        if (tool == Tool.WRITE) flash("Write · ${writingStyle.family} · ${writingStyle.sizePt} pt — tap a line")
        if (tool == Tool.EDIT) flash("Edit text — double-tap a line")
        if (tool == Tool.ERASER) flash("Eraser: drag over your writing, ink or annotations")
        if (tool == Tool.EYEDROPPER) flash("Eyedropper: tap text to copy its style")
    }

    fun updateWritingStyle(transform: (WritingStyle) -> Unit) {
        val next = writingStyle.copy()
        transform(next)
        writingStyle = next
        docSessionStyleSync()
        persistSettings()
    }

    fun docSessionStyleSync() {
        val doc = activeDoc ?: return
        doc.writeSession?.let { it.style = writingStyle.copy() }
    }

    fun setPenColor(hex: String) { settings.penColor = hex; persistSettings() }
    fun setPenWidth(w: Float) { settings.penWidth = w; persistSettings() }
    fun setHighlightColor(hex: String) { settings.highlightColor = hex; persistSettings() }
    fun setStampKind(code: Int) { settings.stampKind = code; persistSettings() }

    // -- write session ----------------------------------------------------------------------
    fun beginWriteSession(
        doc: DocumentState, page: Int, tapX: Float, tapY: Float,
        existingOp: Operation? = null,
    ) {
        val session = if (existingOp != null) {
            val lines = readWriteLines(existingOp)
            val first = lines.firstOrNull()
            val s = WriteSession(
                page = page,
                initialText = lines.joinToString("\n") { it.text },
                pageWidth = doc.pageInfos.getOrNull(page)?.displayW ?: 595f,
                initialStyle = writingStyle.copy(),
                rewriteTargetId = existingOp.id,
                existingBoxX0 = if (existingOp.data.has("box_x0")) existingOp.data.optDouble("box_x0").toFloat() else null,
                existingBoxX1 = if (existingOp.data.has("box_x1")) existingOp.data.optDouble("box_x1").toFloat() else null,
            )
            styleFromOp(existingOp)?.let { s.style = it }
            if (first != null) {
                val (linesFound, blocksFound) = doc.linesCache[page] ?: (emptyList<AnswerLine>() to emptyList<AnswerBlock>())
                s.placeFromExisting(getApplication(), first, linesFound, blocksFound,
                    doc.pageInfos.getOrNull(page)?.displayW ?: 595f)
            }
            s
        } else {
            val s = WriteSession(
                page = page,
                initialText = "",
                pageWidth = doc.pageInfos.getOrNull(page)?.displayW ?: 595f,
                initialStyle = writingStyle.copy(),
            )
            val (linesFound, blocksFound) = doc.linesCache[page] ?: (emptyList<com.inkpdf.android.analysis.AnswerLine>() to emptyList())
            // snap to notebook rules on inserted lined pages
            val linedPitch = linedPitchAt(doc, page, tapY)
            s.placeAtTap(getApplication(), tapX, tapY, linesFound, blocksFound,
                doc.pageInfos.getOrNull(page)?.displayW ?: 595f, linedPitch)
            s
        }
        doc.writeSession = session
        doc.selectedWriteId = existingOp?.id
        // keep the global style in sync with the reopened run (PC sync_writing_controls)
        writingStyle = session.style.copy()
        persistSettings()
    }

    private fun linedPitchAt(doc: DocumentState, page: Int, tapY: Float): Float? {
        // inserted lined pages: rules every spacing_mm from the grid ops — resolve
        // through the saved grid defaults is unreliable; instead detect the
        // nearest detected line gap if the page came from an insert op.
        for (op in doc.ops()) {
            if (op.kind != "page_insert") continue
            val grid = op.data.optJSONObject("grid") ?: continue
            if (grid.optString("pattern") != "lined") continue
            val spacingMm = grid.optDouble("spacing_mm", 8.0).toFloat()
            return spacingMm * 72f / 25.4f
        }
        return null
    }

    fun endWriteSession(doc: DocumentState, commit: Boolean) {
        val session = doc.writeSession ?: return
        doc.writeSession = null
        if (!commit) return
        val lines = session.commitLines(getApplication())
        val style = session.style
        val targetId = session.rewriteTargetId
        if (lines.isEmpty() && targetId == null) return
        val color = hexToRgb(style.colorHex) ?: Triple(26, 63, 181)
        if (targetId != null) {
            val base = activeWriteOps(doc.ops()).firstOrNull { it.id == targetId } ?: return
            val op = rewriteOp(targetId, base, lines)
            // restyle from the live session style (toolbar may have changed it)
            op.data.put("bold", style.bold); op.data.put("italic", style.italic)
            op.data.put("underline", style.underline); op.data.put("strikeout", style.strikeout)
            if (style.highlightHex.isNotEmpty()) op.data.put("highlight", style.highlightHex) else op.data.remove("highlight")
            if (style.align != "left") op.data.put("align", style.align) else op.data.remove("align")
            pushOp(doc, op)
        } else {
            pushOp(doc, writeOp(
                page = session.page,
                lines = lines,
                fontfile = style.fontAsset,
                fontname = style.family,
                color = color,
                opacity = 1f,
                rotation = doc.pageInfos.getOrNull(session.page)?.rotation ?: 0,
                realism = style.realism,
                seed = (1..Int.MAX_VALUE).random(),
                bold = style.bold, italic = style.italic,
                underline = style.underline, strikeout = style.strikeout,
                highlight = style.highlightHex,
                align = style.align,
                lineSpacing = style.lineSpacing,
                sourceText = session.sourceText(),
                boxX0 = session.boxX0, boxX1 = session.boxX1,
            ))
        }
        flash(if (targetId != null) "Answer updated" else "Answer written")
    }

    fun readWriteLines(op: Operation): List<com.inkpdf.android.session.WriteLine> {
        val arr = op.data.optJSONArray("lines") ?: return emptyList()
        return (0 until arr.length()).mapNotNull { i ->
            val o = arr.optJSONObject(i) ?: return@mapNotNull null
            com.inkpdf.android.session.WriteLine(
                o.optString("text"), o.optDouble("x").toFloat(),
                o.optDouble("y").toFloat(), o.optDouble("size", 12.0).toFloat())
        }
    }

    fun styleFromOp(op: Operation): WritingStyle? {
        val d = op.data
        val color = op.rgb("color")
        val fontfile = if (d.isNull("fontfile")) null else d.optString("fontfile").substringAfterLast('/').ifBlank { null }
        val lines = readWriteLines(op)
        return WritingStyle(
            fontAsset = fontfile ?: writingStyle.fontAsset,
            colorHex = rgbToHex(color),
            sizePt = lines.firstOrNull()?.size ?: writingStyle.sizePt,
            realism = d.optBoolean("realism", false),
            bold = d.optBoolean("bold", false),
            italic = d.optBoolean("italic", false),
            underline = d.optBoolean("underline", false),
            strikeout = d.optBoolean("strikeout", false),
            highlightHex = d.optString("highlight", ""),
            align = d.optString("align", "left"),
            lineSpacing = d.optDouble("line_spacing", 1.0).toFloat(),
        )
    }

    fun writeOpBbox(doc: DocumentState, op: Operation): RectPt? {
        val lines = readWriteLines(op)
        if (lines.isEmpty()) return null
        val app = getApplication<Application>()
        val asset = if (op.data.isNull("fontfile")) writingStyle.fontAsset
            else op.data.optString("fontfile").substringAfterLast('/').ifBlank { writingStyle.fontAsset }
        val bold = op.data.optBoolean("bold", false)
        val italic = op.data.optBoolean("italic", false)
        var x0 = Float.MAX_VALUE; var y0 = Float.MAX_VALUE
        var x1 = -Float.MAX_VALUE; var y1 = -Float.MAX_VALUE
        for (line in lines) {
            val w = HandwritingFonts.measurePt(app, asset, line.text, line.size, bold, italic)
            x0 = minOf(x0, line.x); x1 = maxOf(x1, line.x + w)
            y0 = minOf(y0, line.y - line.size * 0.95f); y1 = maxOf(y1, line.y + line.size * 0.3f)
        }
        return RectPt(x0, y0, x1, y1)
    }

    fun getWriteOp(doc: DocumentState, opId: String): Operation? =
        activeWriteOps(doc.ops()).firstOrNull { it.id == opId }

    fun deleteWriteOp(doc: DocumentState, opId: String) {
        val op = getWriteOp(doc, opId) ?: return
        val page = doc.opPage(op) ?: return
        if (doc.selectedWriteId == opId) doc.selectedWriteId = null
        val del = rewriteOp(opId, op, emptyList())
        del.data.put("seed", op.data.optInt("seed", 1))
        // rewriteOp uses base.page (creation page) — retarget to current page
        val retargeted = Operation("rewrite", page, del.data, del.id, del.created)
        pushOp(doc, retargeted)
        flash("Deleted typed text (Ctrl+Z to undo)")
    }

    fun duplicateWriteOp(doc: DocumentState, opId: String, dx: Float = 12f, dy: Float = 18f) {
        val op = getWriteOp(doc, opId) ?: return
        val page = doc.opPage(op) ?: return
        val lines = readWriteLines(op).map { it.copy(x = it.x + dx, y = it.y + dy) }
        val style = styleFromOp(op) ?: writingStyle
        val dup = writeOp(
            page = page, lines = lines,
            fontfile = style.fontAsset, fontname = style.family,
            color = op.rgb("color"),
            opacity = op.data.optDouble("opacity", 1.0).toFloat(),
            rotation = op.data.optInt("rotation", 0),
            realism = style.realism, seed = op.data.optInt("seed", 0),
            bold = style.bold, italic = style.italic,
            underline = style.underline, strikeout = style.strikeout,
            highlight = style.highlightHex, align = style.align,
            lineSpacing = style.lineSpacing,
            sourceText = op.data.optString("source_text").ifBlank { null },
        )
        pushOp(doc, dup)
    }

    fun resizeWriteOp(doc: DocumentState, opId: String, newSize: Float? = null, delta: Float = 0f) {
        val op = getWriteOp(doc, opId) ?: return
        val lines = readWriteLines(op)
        val cur = lines.firstOrNull()?.size ?: 14f
        val target = (newSize ?: (cur + delta)).coerceIn(4f, 96f)
        val scaled = lines.map { it.copy(size = target) }
        pushOp(doc, rewriteOp(opId, op, scaled))
    }

    fun restyleWriteOp(doc: DocumentState, opId: String, changes: Map<String, Any?>) {
        val op = getWriteOp(doc, opId) ?: return
        val lines = readWriteLines(op).toMutableList()
        val text = lines.joinToString("\n") { it.text }
        var newText = text
        changes["text_case"]?.let { mode ->
            val s = WriteSession(op.page, text, 595f, writingStyle.copy())
            s.applyCase(mode.toString())
            newText = s.sourceText()
        }
        val newLines = if (newText != text) {
            val parts = newText.split("\n")
            lines.mapIndexed { i, l -> l.copy(text = parts.getOrElse(i) { l.text }) }
        } else lines
        val rewritten = rewriteOp(opId, op, newLines)
        changes.forEach { (k, v) ->
            when (k) {
                "clear_format" -> {
                    rewritten.data.remove("bold"); rewritten.data.remove("italic")
                    rewritten.data.remove("underline"); rewritten.data.remove("strikeout")
                    rewritten.data.remove("highlight"); rewritten.data.remove("align")
                    rewritten.data.remove("line_spacing")
                }
                "color_rgb" -> {
                    val t = v as Triple<Int, Int, Int>
                    rewritten.data.put("color", org.json.JSONArray(listOf(t.first, t.second, t.third)))
                }
                "bold" -> rewritten.data.put("bold", v as Boolean)
                "italic" -> rewritten.data.put("italic", v as Boolean)
                "underline" -> rewritten.data.put("underline", v as Boolean)
                "strikeout" -> rewritten.data.put("strikeout", v as Boolean)
                "highlight" -> rewritten.data.put("highlight", v as String)
                "align" -> rewritten.data.put("align", v as String)
                "line_spacing" -> rewritten.data.put("line_spacing", (v as Float).toDouble())
                "size" -> {
                    val sz = (v as Float)
                    val arr = rewritten.data.optJSONArray("lines")
                    if (arr != null) for (i in 0 until arr.length()) arr.optJSONObject(i)?.put("size", sz.toDouble())
                }
            }
        }
        pushOp(doc, rewritten)
    }

    fun moveWriteOp(doc: DocumentState, opId: String, dx: Float, dy: Float) {
        val op = getWriteOp(doc, opId) ?: return
        val lines = readWriteLines(op).map { it.copy(x = it.x + dx, y = it.y + dy) }
        pushOp(doc, rewriteOp(opId, op, lines))
    }

    // -- annotations ---------------------------------------------------------------------
    fun deleteAnnot(doc: DocumentState, entry: AnnotEntry) {
        if (entry.id == doc.selectedAnnotId) doc.selectedAnnotId = null
        pushOp(doc, annotDeleteOp(entry.page, entry.id))
        flash("Annotation deleted — Ctrl+Z undoes")
    }

    fun recolourAnnot(doc: DocumentState, entry: AnnotEntry, colorHex: String) {
        // find the creating op and recreate it with the new colour
        val creating = doc.ops().lastOrNull { it.id == entry.id && it.kind == "annot" }
        if (creating == null) {
            flash("Only your annotations can be recoloured here")
            return
        }
        val data = JSONObject(creating.data.toString()).apply {
            val rgb = hexToRgb(colorHex)
            if (rgb != null) put("color", org.json.JSONArray(listOf(rgb.first, rgb.second, rgb.third)))
        }
        pushOp(doc, annotModifyOp(entry.page, entry.id, data))
    }

    fun moveAnnot(doc: DocumentState, entry: AnnotEntry, dx: Float, dy: Float) {
        val creating = doc.ops().lastOrNull { it.id == entry.id && it.kind == "annot" } ?: return
        val data = JSONObject(creating.data.toString())
        fun shiftArr(key: String) {
            val a = data.optJSONArray(key) ?: return
            val na = org.json.JSONArray()
            for (i in 0 until a.length()) {
                val v = a.opt(i)
                when (v) {
                    is org.json.JSONArray -> {
                        val sub = org.json.JSONArray()
                        for (j in 0 until v.length()) {
                            sub.put(v.optDouble(j) + if (j % 2 == 0) dx else dy)
                        }
                        na.put(sub)
                    }
                    is Number -> na.put(v.toDouble() + if (i % 2 == 0) dx else dy)
                    else -> na.put(v)
                }
            }
            data.put(key, na)
        }
        listOf("rect", "point", "p1", "p2", "quads", "strokes").forEach { shiftArr(it) }
        pushOp(doc, annotModifyOp(entry.page, entry.id, data))
    }

    // -- eraser ------------------------------------------------------------------------------
    /** Collect (don't push) erase ops at a point — PC eraser hit rules, batched per drag. */
    fun collectEraseOps(doc: DocumentState, page: Int, x: Float, y: Float, erasedIds: MutableSet<String>): List<Operation> {
        val out = mutableListOf<Operation>()
        val entry = doc.annotEntries.firstOrNull { e ->
            e.page == page && e.isSession && e.id !in erasedIds && e.rect.contains(x, y, pad = 4f)
        }
        if (entry != null) {
            erasedIds.add(entry.id)
            out.add(annotDeleteOp(page, entry.id))
        }
        for (op in activeWriteOps(doc.ops())) {
            if (op.id in erasedIds) continue
            if (doc.opPage(op) != page) continue
            val bbox = writeOpBbox(doc, op) ?: continue
            if (bbox.contains(x, y, pad = 8f)) {
                erasedIds.add(op.id)
                val del = rewriteOp(op.id, op, emptyList())
                out.add(Operation("rewrite", page, del.data, del.id, del.created))
            }
        }
        return out
    }

    /** Erase session content at a point (single tap path). Returns count. */
    fun eraseAt(doc: DocumentState, page: Int, x: Float, y: Float, erasedIds: MutableSet<String>): Int {
        val ops = collectEraseOps(doc, page, x, y, erasedIds)
        if (ops.isNotEmpty()) pushOps(doc, ops)
        return ops.size
    }

    // -- edit text ------------------------------------------------------------------------------
    fun commitEditSession(doc: DocumentState) {
        val s = doc.editSession ?: return
        doc.editSession = null
        if (s.text == s.originalText) return
        pushOp(doc, editOp(
            page = s.page,
            oldText = s.originalText,
            newText = s.text,
            bbox = floatArrayOf(s.bbox.x0, s.bbox.y0, s.bbox.x1, s.bbox.y1),
            origin = s.originX to s.originY,
            fontfile = s.fontfile,
            fontname = s.fontName,
            size = s.size,
            color = hexToRgb(s.colorHex) ?: Triple(0, 0, 0),
            background = s.backgroundRgb,
            rotation = doc.pageInfos.getOrNull(s.page)?.rotation ?: 0,
            bold = s.bold, italic = s.italic,
        ))
        flash("Text updated")
    }

    // -- selection / copy --------------------------------------------------------------------------
    fun selectAllText(doc: DocumentState, page: Int) {
        val words = doc.wordsCache[page] ?: return
        if (words.isEmpty()) return
        doc.selection = SelectionState(page, words.indices.toList(), words.joinToString(" ") { it.text })
    }

    fun copySelection(doc: DocumentState, clipboard: android.content.ClipboardManager) {
        val sel = doc.selection ?: return
        var text = sel.text
        if (settings.dehyphenateCopy) text = text.replace("- ", "")
        val clip = android.content.ClipData.newPlainText("InkPDF text", text)
        clipboard.setPrimaryClip(clip)
        flash("Copied ${text.length} characters")
    }

    // -- search -------------------------------------------------------------------------------------
    fun runSearch(doc: DocumentState, query: String, matchCase: Boolean, wholeWord: Boolean) {
        doc.searchQuery = query
        if (query.isBlank()) {
            doc.searchHits = emptyList(); doc.searchIndex = -1
            return
        }
        engine.search(doc.id, query, matchCase, wholeWord, startPage = doc.currentPage) { hits, _ ->
            doc.searchHits = hits
            if (hits.isEmpty()) {
                doc.searchIndex = -1
                flash("No results for “$query”")
            } else {
                doc.searchIndex = 0
                gotoPage(doc, hits[0].page)
                flash("${hits.size} result${if (hits.size == 1) "" else "s"}")
            }
        }
    }

    fun searchNext(doc: DocumentState) {
        if (doc.searchHits.isEmpty()) return
        doc.searchIndex = (doc.searchIndex + 1) % doc.searchHits.size
        gotoPage(doc, doc.searchHits[doc.searchIndex].page)
    }

    fun searchPrevious(doc: DocumentState) {
        if (doc.searchHits.isEmpty()) return
        doc.searchIndex = (doc.searchIndex - 1 + doc.searchHits.size) % doc.searchHits.size
        gotoPage(doc, doc.searchHits[doc.searchIndex].page)
    }

    // -- questions scan --------------------------------------------------------------------------------
    fun scanQuestions(doc: DocumentState) {
        if (doc.questionsLoaded || doc.activeQuestionsScan) return
        doc.activeQuestionsScan = true
        flash("Scanning answer blocks…")
        val entries = mutableListOf<Pair<String, Int>>()
        var counter = 0
        var page = 0
        fun next() {
            if (page >= doc.pageCount) {
                doc.questions = entries
                doc.questionsLoaded = true
                doc.activeQuestionsScan = false
                flash("Found ${entries.size} answer blocks")
                return
            }
            val p = page++
            engine.answerLines(doc.id, p) { result ->
                for (block in result.blocks) {
                    counter++
                    entries.add("Q$counter  ·  page ${p + 1}  ·  ${block.lines.size} lines" to p)
                }
                next()
            }
        }
        next()
    }

    // -- pages ------------------------------------------------------------------------------------------
    fun insertBlankPages(doc: DocumentState, at: Int, count: Int, width: Float, height: Float, grid: JSONObject, defaults: JSONObject) {
        settings.insertPageDefaults = defaults
        persistSettings()
        pushOp(doc, pageInsertOp(at.coerceIn(0, doc.pageCount), count, width, height, grid))
        gotoPage(doc, at.coerceIn(0, doc.pageCount - 1))
        flash("Inserted $count blank page${if (count == 1) "" else "s"}")
    }

    fun deletePages(doc: DocumentState, pages: List<Int>) {
        val valid = pages.filter { it in 0 until doc.pageCount }.distinct().sorted()
        if (valid.isEmpty()) return
        if (valid.size >= doc.pageCount) {
            flash("A document must keep at least one page")
            return
        }
        pushOp(doc, pageDeleteOp(valid))
        if (doc.currentPage >= doc.pageCount) doc.currentPage = doc.pageCount - 1
        flash("Deleted ${valid.size} page${if (valid.size == 1) "" else "s"} — Ctrl+Z restores")
    }

    // -- forms ------------------------------------------------------------------------------------------------
    fun submitFormValues(doc: DocumentState, values: Map<String, Any>) {
        pushOp(doc, formOp(doc.currentPage, values))
        flash("Form fields updated")
    }

    /** Apply a markup to the current text selection (PC selection context menu). */
    fun addSelectionMark(doc: DocumentState, subtype: String) {
        val sel = doc.selection ?: return
        val words = doc.wordsCache[sel.page] ?: return
        val quads = sel.wordIndices.mapNotNull { words.getOrNull(it)?.rect } ?: return
        if (quads.isEmpty()) return
        val color = hexToRgb(settings.highlightColor) ?: Triple(255, 224, 40)
        pushOp(doc, annotOp(sel.page, subtype, JSONObject().apply {
            put("quads", org.json.JSONArray().apply {
                quads.forEach { put(org.json.JSONArray(listOf(it.x0.toDouble(), it.y0.toDouble(), it.x1.toDouble(), it.y1.toDouble()))) }
            })
            put("color", org.json.JSONArray(listOf(color.first, color.second, color.third)))
            put("content", "")
        }))
    }

    fun toggleSidebar() {
        sidebarOpen = !sidebarOpen
        settings.sidebarVisible = sidebarOpen
        persistSettings()
    }

    fun togglePresentation(doc: DocumentState?) {
        presentation = !presentation
        if (presentation) flash("Presentation — tap Next, or use Back to exit")
    }

    fun toggleFullscreen() {
        fullscreenUi = !fullscreenUi
    }

    // -- study tools ------------------------------------------------------------------------------------------------
    fun toggleAnswers(doc: DocumentState) {
        doc.showAnswers = !doc.showAnswers
        rebuild(doc) { }
        flash(if (doc.showAnswers) "Answers shown" else "Answers hidden — clean practice paper")
    }

    fun clearAnswers(doc: DocumentState) {
        if (doc.ops().none { it.kind == "write" || it.kind == "rewrite" }) {
            flash("There are no written answers to clear")
            return
        }
        sheet = Sheet.Confirm("Clear my answers",
            "Remove all handwritten answers from this session? Annotations are kept.",
            "Clear answers") {
            doc.writeSession = null
            doc.selectedWriteId = null
            val kept = doc.ops().filter { it.kind != "write" && it.kind != "rewrite" }
            doc.undo.replaceAll(kept)
            doc.opsVersion++
            rebuild(doc) { }
            sheet = Sheet.None
            flash("Answers cleared — the original PDF is untouched")
        }
    }

    /** OCR the current page into an invisible text layer (ML Kit on-device). */
    fun requestOcr(doc: DocumentState) {
        val page = doc.currentPage
        flash("OCR running on page ${page + 1}…")
        engine.renderForOcr(doc.id, page) { bmp ->
            if (bmp == null) {
                flash("OCR: could not render page")
                return@renderForOcr
            }
            try {
                val image = com.google.mlkit.vision.common.InputImage.fromBitmap(bmp, 0)
                val client = com.google.mlkit.vision.text.TextRecognition.getClient(
                    com.google.mlkit.vision.text.latin.TextRecognizerOptions.DEFAULT_OPTIONS)
                client.process(image)
                    .addOnSuccessListener { visionText ->
                        val info = doc.pageInfos.getOrNull(page)
                        val scaleX = if (info != null && bmp.width > 0) info.displayW / bmp.width else 1f
                        val scaleY = if (info != null && bmp.height > 0) info.displayH / bmp.height else 1f
                        val items = mutableListOf<JSONObject>()
                        for (block in visionText.textBlocks) {
                            for (line in block.lines) {
                                val box = line.boundingBox ?: continue
                                val text = line.text
                                if (text.isBlank()) continue
                                val size = (box.height() * scaleY * 0.82f).coerceIn(5f, 40f)
                                items.add(JSONObject().apply {
                                    put("text", text)
                                    put("x", (box.left * scaleX).toDouble())
                                    put("y", (box.bottom * scaleY).toDouble())
                                    put("size", size.toDouble())
                                })
                            }
                        }
                        bmp.recycle()
                        if (items.isEmpty()) {
                            flash("OCR found no text on this page")
                        } else {
                            pushOp(doc, ocrOp(page, items))
                            flash("OCR added ${items.size} line${if (items.size == 1) "" else "s"}")
                        }
                    }
                    .addOnFailureListener {
                        bmp.recycle()
                        flash("OCR is not available on this device")
                    }
            } catch (_: Exception) {
                bmp.recycle()
                flash("OCR is not available on this device")
            }
        }
    }

    fun wordCount(doc: DocumentState, callback: (Map<String, Int>) -> Unit) {
        engine.allWords(doc.id) { wordsByPage ->
            doc.wordsCache.clear(); doc.wordsCache.putAll(wordsByPage)
            var writtenWords = 0; var writtenChars = 0; var blocks = 0
            for (op in activeWriteOps(doc.ops())) {
                blocks++
                val text = op.data.optString("source_text").ifBlank {
                    readWriteLines(op).joinToString(" ") { it.text }
                }
                writtenChars += text.length
                writtenWords += text.split(Regex("\\s+")).filter { it.isNotBlank() }.size
            }
            callback(mapOf(
                "pages" to doc.pageCount,
                "written_blocks" to blocks,
                "written_words" to writtenWords,
                "written_chars" to writtenChars,
                "cached_pdf_words" to wordsByPage.values.sumOf { it.size },
            ))
        }
    }

    fun exportAnswersTo(uri: Uri, onDone: (Int) -> Unit) {
        val doc = activeDoc ?: return
        viewModelScope.launch(Dispatchers.IO) {
            val sizes = doc.pageInfos.map { it.displayW to it.displayH }
            val tmp = File(getApplication<Application>().cacheDir, "answers-${UUID.randomUUID()}.pdf")
            val count = buildAnswersOnlyDoc(getApplication(), sizes, doc.ops(), tmp)
            getApplication<Application>().contentResolver.openOutputStream(uri, "wt")?.use { out ->
                tmp.inputStream().use { it.copyTo(out) }
            }
            tmp.delete()
            withContext(Dispatchers.Main) {
                if (count == 0) flash("No written answers to export") else flash("Answers exported ($count item${if (count == 1) "" else "s"})")
                onDone(count)
            }
        }
    }

    suspend fun renderPageBitmap(doc: DocumentState, page: Int, pxPerPt: Float): Bitmap? {
        return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
            engine.renderPage(doc.id, page, pxPerPt) { bmp ->
                if (cont.isActive) cont.resumeWith(Result.success(bmp))
            }
        }
    }

    fun metadata(doc: DocumentState, callback: (DocMetadata) -> Unit) {
        viewModelScope.launch(Dispatchers.IO) {
            val meta = try {
                engine.metadata(doc.workingFile, doc.password)
            } catch (_: Exception) { DocMetadata(pageCount = doc.pageCount) }
            withContext(Dispatchers.Main) { callback(meta) }
        }
    }

    override fun onCleared() {
        tabs.forEach { engine.closeDocument(it.id) }
        sideDoc?.let { engine.closeDocument(it.id) }
        engine.shutdown()
    }
}
