package com.inkpdf.android.viewmodel

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.inkpdf.android.analysis.AnswerBlock
import com.inkpdf.android.analysis.AnswerLine
import com.inkpdf.android.editor.WriteSession
import com.inkpdf.android.pdf.AnnotEntry
import com.inkpdf.android.pdf.FilledRect
import com.inkpdf.android.pdf.LinkRect
import com.inkpdf.android.pdf.OutlineEntry
import com.inkpdf.android.pdf.PageInfo
import com.inkpdf.android.pdf.RectPt
import com.inkpdf.android.pdf.SearchHit
import com.inkpdf.android.pdf.TextLineInfo
import com.inkpdf.android.pdf.Word
import com.inkpdf.android.session.Operation
import com.inkpdf.android.session.UndoStack
import com.inkpdf.android.tools.ColorMode
import com.inkpdf.android.tools.PageMode
import com.inkpdf.android.tools.Tool
import org.json.JSONObject
import java.io.File

/** Text selection on a page: word indices into that page's word cache. */
data class SelectionState(
    val page: Int,
    val wordIndices: List<Int>,
    val text: String,
)

/** Live style-matched text edit (Edit tool) session. */
class EditSessionState(
    val page: Int,
    val line: TextLineInfo,
    var text: String,
    val originX: Float,
    val originY: Float,
    val bbox: RectPt,
    val size: Float,
    val fontName: String,
    val fontfile: String?,
    var colorHex: String,
    var backgroundRgb: Triple<Int, Int, Int>,
    val bold: Boolean,
    val italic: Boolean,
    val mono: Boolean,
    val serif: Boolean,
    val originalText: String,
)

/**
 * Per-tab document state (the phone counterpart of `DocumentTab`): page
 * structure, ops/undo, caches, selection, sessions and view state.
 */
class DocumentState(
    val id: String,
    val uriString: String,
    val displayName: String,
    val baseFile: File,
    val workingFile: File,
    val sha256: String,
    var password: String = "",
    var destUriString: String? = null,
    var destName: String? = null,
) {
    var pageInfos by mutableStateOf<List<PageInfo>>(emptyList())
    val pageCount get() = pageInfos.size

    var currentPage by mutableIntStateOf(0)
    var zoomFactor by mutableStateOf(1f) // relative to fit-width (see PdfViewport)
    var pageMode by mutableStateOf(PageMode.CONTINUOUS)
    var colorMode by mutableStateOf(ColorMode.NORMAL)
    var viewRotation by mutableIntStateOf(0) // quarter turns clockwise
    var showAnswers by mutableStateOf(true)
    var debugLines by mutableStateOf(false)
    var rulerVisible by mutableStateOf(false)
    var rulerFraction by mutableStateOf(0.45f)

    var tool by mutableStateOf(Tool.SELECT)

    val undo = UndoStack()
    var opsVersion by mutableIntStateOf(0)
    var savedOpsCount by mutableIntStateOf(0)
    val isDirty get() = undo.ops.size != savedOpsCount || undo.canRedo

    var bookmarks = mutableStateListOf<JSONObject>()
    var outline by mutableStateOf<List<OutlineEntry>>(emptyList())
    var outlineSource by mutableStateOf("embedded")
    var outlineLoaded by mutableStateOf(false)
    var questions by mutableStateOf<List<Pair<String, Int>>>(emptyList())
    var questionsLoaded by mutableStateOf(false)
    var annotEntries by mutableStateOf<List<AnnotEntry>>(emptyList())

    val wordsCache = mutableStateMapOf<Int, List<Word>>()
    val textLinesCache = mutableStateMapOf<Int, List<TextLineInfo>>()
    val linesCache = mutableStateMapOf<Int, Pair<List<AnswerLine>, List<AnswerBlock>>>()
    val linksCache = mutableStateMapOf<Int, List<LinkRect>>()
    val filledRectsCache = mutableStateMapOf<Int, List<FilledRect>>()

    var selection by mutableStateOf<SelectionState?>(null)
    var selectedWriteId by mutableStateOf<String?>(null)
    var selectedAnnotId by mutableStateOf<String?>(null)

    var writeSession by mutableStateOf<WriteSession?>(null)
    var editSession by mutableStateOf<EditSessionState?>(null)

    var searchHits by mutableStateOf<List<SearchHit>>(emptyList())
    var searchIndex by mutableIntStateOf(-1)
    var searchQuery by mutableStateOf("")

    // back/forward page history (not Compose state; read via counters)
    val historyBack = mutableListOf<Int>()
    val historyForward = mutableListOf<Int>()
    var historyVersion by mutableIntStateOf(0)

    // viewport requests: set target page, consumed by PdfViewport
    var pendingGotoPage by mutableStateOf<Int?>(null)
    var pendingGotoSerial by mutableIntStateOf(0)

    var viewportWPx by mutableStateOf(0)
    var viewportHPx by mutableStateOf(0)

    var isOpen by mutableStateOf(false)
    var needsPassword by mutableStateOf(false)
    var errorMessage by mutableStateOf<String?>(null)
    var activeQuestionsScan by mutableStateOf(false)

    fun ops(): List<Operation> = undo.ops.toList()

    fun opPage(op: Operation): Int? = com.inkpdf.android.session.currentPageMap(undo.ops)[op.id]

    fun gotoPage(page: Int, recordHistory: Boolean = true) {
        if (pageInfos.isEmpty()) return
        val target = page.coerceIn(0, pageInfos.lastIndex)
        if (recordHistory && target != currentPage) {
            historyBack.add(currentPage)
            historyForward.clear()
            historyVersion++
        }
        currentPage = target
        pendingGotoPage = target
        pendingGotoSerial++
    }

    fun historyGo(back: Boolean): Boolean {
        val from = if (back) historyBack else historyForward
        if (from.isEmpty()) return false
        val target = from.removeAt(from.lastIndex)
        val to = if (back) historyForward else historyBack
        to.add(currentPage)
        historyVersion++
        currentPage = target
        pendingGotoPage = target
        pendingGotoSerial++
        return true
    }

    fun invalidateCaches() {
        wordsCache.clear(); textLinesCache.clear(); linesCache.clear()
        linksCache.clear(); filledRectsCache.clear()
        annotEntries = emptyList()
    }
}
