package com.inkpdf.android.pdf

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color as AColor
import android.graphics.Matrix as AMatrix
import android.graphics.Paint
import android.graphics.pdf.PdfRenderer
import android.os.Handler
import android.os.Looper
import android.os.ParcelFileDescriptor
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.inkpdf.android.analysis.PathCollector
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationLink
import com.tom_roush.pdfbox.pdmodel.interactive.action.PDActionURI
import com.tom_roush.pdfbox.pdmodel.PDPageTree
import com.tom_roush.pdfbox.rendering.PDFRenderer
import com.tom_roush.pdfbox.text.PDFTextStripper
import com.tom_roush.pdfbox.text.TextPosition
import java.io.File
import java.util.UUID
import java.util.concurrent.Executors
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * The single PDF worker thread (port of the desktop `pdf_thread.py` rule):
 * every PdfRenderer / PDFBox call runs on one executor thread; the UI thread
 * posts jobs and receives results through callbacks on the main handler.
 * Render generations discard stale work when the user scrolls or zooms.
 */
class PdfEngine(private val context: Context) {

    private val executor = Executors.newSingleThreadExecutor { r ->
        Thread(r, "inkpdf-pdf").apply { isDaemon = true }
    }
    private val mainHandler = Handler(Looper.getMainLooper())

    private class DocHandle(
        val id: String,
        var workingFile: File,
        var baseFile: File,
        var password: String = "",
        var pfd: ParcelFileDescriptor? = null,
        var renderer: PdfRenderer? = null,
        var boxRenderer: PDFRenderer? = null,
        var encryptedFallback: Boolean = false,
        var cachedInfos: List<PageInfo>? = null,
        var generation: Int = 0,
        var wordsVersion: Int = -1,
        val wordsCache: MutableMap<Int, List<Word>> = mutableMapOf(),
        val textLinesCache: MutableMap<Int, List<TextLineInfo>> = mutableMapOf(),
        val linesCache: MutableMap<Int, AnswerLinesResult> = mutableMapOf(),
    )

    private val docs = mutableMapOf<String, DocHandle>()

    private fun post(block: () -> Unit) { mainHandler.post(block) }

    fun newDocId(): String = UUID.randomUUID().toString()

    // -- open / close -------------------------------------------------------
    fun openDocument(
        docId: String,
        workingFile: File,
        baseFile: File,
        password: String = "",
        callback: (Result<List<PageInfo>>) -> Unit,
    ) {
        executor.execute {
            val handle = DocHandle(docId, workingFile, baseFile, password)
            docs[docId] = handle
            val result = try {
                openRenderer(handle)
                val infos = loadPageInfos(workingFile, password)
                Result.success(infos)
            } catch (e: Exception) {
                Result.failure(e)
            }
            post { callback(result) }
        }
    }

    private fun openRenderer(handle: DocHandle) {
        handle.renderer?.close()
        handle.pfd?.close()
        handle.boxRenderer = null
        handle.encryptedFallback = false
        try {
            val fd = ParcelFileDescriptor.open(handle.workingFile, ParcelFileDescriptor.MODE_READ_ONLY)
            handle.pfd = fd
            handle.renderer = PdfRenderer(fd)
        } catch (e: Exception) {
            // Encrypted (or otherwise PdfRenderer-refused) files fall back to the
            // PDFBox renderer, which can take the password we prompted for.
            handle.renderer = null
            handle.encryptedFallback = true
            val doc = loadDoc(handle.workingFile, handle.password)
            handle.boxRenderer = PDFRenderer(doc)
            // renderer doc is kept alive via boxRenderer.document for its lifetime;
            // close it when replacing (tracked through a side map)
            boxDocs[handle.id] = doc
        }
    }

    private val boxDocs = mutableMapOf<String, PDDocument>()

    fun closeDocument(docId: String) {
        executor.execute {
            val handle = docs.remove(docId) ?: return@execute
            try { handle.renderer?.close() } catch (_: Exception) { }
            try { handle.pfd?.close() } catch (_: Exception) { }
            try { boxDocs.remove(docId)?.close() } catch (_: Exception) { }
        }
    }

    fun loadPageInfos(file: File, password: String = ""): List<PageInfo> {
        val doc = loadDoc(file, password)
        return try { allPageInfos(doc) } finally { doc.close() }
    }

    fun metadata(file: File, password: String = ""): DocMetadata {
        val doc = loadDoc(file, password)
        return try {
            val info = doc.documentInformation
            DocMetadata(
                title = info.title ?: "", author = info.author ?: "",
                creator = info.creator ?: "", producer = info.producer ?: "",
                keywords = info.keywords ?: "",
                pageCount = doc.numberOfPages, encrypted = doc.isEncrypted,
                fileSizeBytes = file.length(),
            )
        } finally { doc.close() }
    }

    // -- rendering ------------------------------------------------------------
    /**
     * Render one page at [pxPerPt] (device px per PDF point) in display
     * orientation. Stale generations are dropped by the caller via bitmap tag.
     */
    fun renderPage(
        docId: String,
        page: Int,
        pxPerPt: Float,
        callback: (Bitmap?) -> Unit,
    ) {
        executor.execute {
            val handle = docs[docId]
            val bmp = try {
                if (handle == null) null else renderLocked(handle, page, pxPerPt)
            } catch (_: Exception) {
                null
            }
            post { callback(bmp) }
        }
    }

    private fun renderLocked(handle: DocHandle, page: Int, pxPerPt: Float): Bitmap? {
        val infos = handle.cachedInfos ?: loadPageInfos(handle.workingFile, handle.password).also { handle.cachedInfos = it }
        if (page !in infos.indices) return null
        val info = infos[page]
        var scale = pxPerPt
        var w = max(1, ceil(info.displayW * scale).toInt())
        var h = max(1, ceil(info.displayH * scale).toInt())
        val maxDim = 4096
        if (max(w, h) > maxDim) {
            scale *= maxDim.toFloat() / max(w, h).toFloat()
            w = max(1, ceil(info.displayW * scale).toInt())
            h = max(1, ceil(info.displayH * scale).toInt())
        }
        val target = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        target.eraseColor(AColor.WHITE)
        val canvas = Canvas(target)
        val renderer = handle.renderer
        if (renderer != null && !handle.encryptedFallback) {
            val src = renderer.openPage(page)
            try {
                val srcW = src.width; val srcH = src.height
                // Detect the unrotated case (src dims match user space while the
                // display is swapped): PdfRenderer already renders rotated on
                // modern Android, so only rotate when dims disagree with display.
                val swapped = abs(srcW - info.displayW) > 2f && abs(srcW - info.userW) <= 2f &&
                    (info.rotation == 90 || info.rotation == 270)
                if (!swapped) {
                    val matrix = AMatrix()
                    matrix.postScale(target.width.toFloat() / max(1f, srcW.toFloat()), target.height.toFloat() / max(1f, srcH.toFloat()))
                    src.render(target, null, matrix, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                } else {
                    val tmpW = max(1, ceil(info.userW * scale).toInt())
                    val tmpH = max(1, ceil(info.userH * scale).toInt())
                    val tmp = Bitmap.createBitmap(tmpW, tmpH, Bitmap.Config.ARGB_8888)
                    tmp.eraseColor(AColor.WHITE)
                    val m2 = AMatrix()
                    m2.postScale(tmp.width.toFloat() / max(1f, srcW.toFloat()), tmp.height.toFloat() / max(1f, srcH.toFloat()))
                    src.render(tmp, null, m2, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                    val rotCanvas = Canvas(target)
                    val pm = AMatrix()
                    pm.postTranslate(target.width / 2f, target.height / 2f)
                    pm.postRotate(info.rotation.toFloat())
                    pm.postTranslate(-tmp.width / 2f, -tmp.height / 2f)
                    rotCanvas.drawBitmap(tmp, pm, Paint().apply { isFilterBitmap = true })
                    tmp.recycle()
                }
                return target
            } finally {
                src.close()
            }
        }
        // PDFBox fallback renderer (encrypted files / PdfRenderer failures)
        val box = handle.boxRenderer ?: run {
            val doc = loadDoc(handle.workingFile, handle.password)
            boxDocs[handle.id] = doc
            PDFRenderer(doc).also { handle.boxRenderer = it }
        }
        val dpi = (scale * 72f).coerceAtLeast(18f)
        val rendered = box.renderImageWithDPI(page, dpi)
        val paint = Paint().apply { isFilterBitmap = true }
        val dst = android.graphics.Rect(0, 0, target.width, target.height)
        canvas.drawBitmap(rendered, null, dst, paint)
        rendered.recycle()
        return target
    }

    fun invalidateInfos(docId: String) {
        executor.execute { docs[docId]?.cachedInfos = null }
    }

    // -- rebuild (ops replay) ---------------------------------------------------
    fun rebuild(
        docId: String,
        ops: List<com.inkpdf.android.session.Operation>,
        includeWrites: Boolean = true,
        callback: (Result<List<PageInfo>>) -> Unit,
    ) {
        executor.execute {
            val handle = docs[docId]
            if (handle == null) {
                post { callback(Result.failure(IllegalStateException("document closed"))) }
                return@execute
            }
            val result = try {
                buildWorkingDoc(context, handle.baseFile, ops, handle.workingFile, handle.password, includeWrites)
                handle.generation++
                handle.wordsVersion = -1
                handle.wordsCache.clear(); handle.textLinesCache.clear(); handle.linesCache.clear()
                handle.cachedInfos = null
                try { handle.renderer?.close() } catch (_: Exception) { }
                try { handle.pfd?.close() } catch (_: Exception) { }
                try { boxDocs.remove(docId)?.close() } catch (_: Exception) { }
                handle.boxRenderer = null
                openRenderer(handle)
                val infos = loadPageInfos(handle.workingFile, handle.password)
                handle.cachedInfos = infos
                Result.success(infos)
            } catch (e: Exception) {
                Result.failure(e)
            }
            post { callback(result) }
        }
    }

    // -- text extraction ----------------------------------------------------------
    private class CharCollector : PDFTextStripper() {
        val chars = mutableListOf<TextPosition>()
        override fun writeString(string: String, textPositions: MutableList<TextPosition>) {
            chars.addAll(textPositions)
        }
    }

    fun words(docId: String, page: Int, force: Boolean = true, callback: (List<Word>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle == null) emptyList()
                else {
                    val cached = handle.wordsCache[page]
                    if (cached != null && !force) cached
                    else extractWords(handle, page).also { handle.wordsCache[page] = it }
                }
            } catch (_: Exception) { emptyList() }
            post { callback(result) }
        }
    }

    private fun wordsForPage(handle: DocHandle, doc: PDDocument, page: Int): List<Word> {
        val info = pageInfoOf(doc, page)
        val stripper = CharCollector()
        stripper.startPage = page + 1; stripper.endPage = page + 1
        stripper.sortByPosition = true
        doc.pages.get(page).let { stripper.getText(doc) }
        return buildWords(stripper.chars, info, page)
    }

    private fun extractWords(handle: DocHandle, page: Int): List<Word> {
        val doc = loadDoc(handle.workingFile, handle.password)
        return try { wordsForPage(handle, doc, page) } finally { doc.close() }
    }

    fun allWords(docId: String, callback: (Map<Int, List<Word>>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle == null) emptyMap()
                else {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try {
                        val map = mutableMapOf<Int, List<Word>>()
                        for (p in 0 until doc.numberOfPages) {
                            val w = wordsForPage(handle, doc, p)
                            handle.wordsCache[p] = w
                            map[p] = w
                        }
                        map
                    } finally { doc.close() }
                }
            } catch (_: Exception) { emptyMap() }
            post { callback(result) }
        }
    }

    private fun buildWords(chars: List<TextPosition>, info: PageInfo, page: Int): List<Word> {
        // group characters into words (space chars and large x-gaps split)
        val words = mutableListOf<Word>()
        var cur = StringBuilder()
        var curRect: RectPt? = null
        var curBaseline: Pt? = null
        var curFont = ""
        var curSize = 0f
        var lastEndX = -1e9f
        var lastBaselineDy = 0f
        fun flush() {
            if (cur.isNotEmpty() && curRect != null) {
                words.add(Word(cur.toString(), page, curRect!!, curBaseline!!, curFont, curSize))
            }
            cur = StringBuilder(); curRect = null; curBaseline = null
        }
        for (ch in chars) {
            val text = ch.unicode ?: continue
            if (text == "\n" || text == "\r") { flush(); continue }
            val size = ch.fontSizeInPt
            val (bx, by) = info.userToDisplay(ch.xDirAdj, ch.yDirAdj)
            val (tx, ty) = info.userToDisplay(ch.xDirAdj, ch.yDirAdj + max(size, 1f))
            val (ex, ey) = info.userToDisplay(ch.xDirAdj + ch.widthDirAdj, ch.yDirAdj)
            val rect = RectPt(minOf(bx, tx, ex), minOf(by, ty, ey), maxOf(bx, tx, ex), maxOf(by, ty, ey))
            val isSpace = text == " " || text == "\u00A0"
            val sameLine = curRect != null && abs(by - lastBaselineDy) < max(2f, size * 0.6f)
            val gap = if (info.rotation == 90 || info.rotation == 270) {
                // text runs vertically in user space; display advance is +y
                rect.y0 - (curRect?.y1 ?: rect.y0)
            } else {
                rect.x0 - lastEndX
            }
            if (!sameLine || gap > max(size * 0.9f, 6f)) flush()
            if (isSpace) {
                flush()
                lastBaselineDy = by
                lastEndX = if (info.rotation == 90 || info.rotation == 270) rect.y1 else rect.x1
                continue
            }
            if (cur.isEmpty()) {
                curRect = rect; curBaseline = Pt(bx, by); curFont = ch.font?.name ?: ""; curSize = size
            } else {
                curRect = curRect!!.union(rect)
            }
            cur.append(text)
            lastBaselineDy = by
            lastEndX = if (info.rotation == 90 || info.rotation == 270) rect.y1 else rect.x1
        }
        flush()
        return words
    }

    fun textLines(docId: String, page: Int, callback: (List<TextLineInfo>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle == null) emptyList()
                else {
                    handle.textLinesCache[page] ?: run {
                        val words = extractWords(handle, page)
                        groupTextLines(words, page).also { handle.textLinesCache[page] = it }
                    }
                }
            } catch (_: Exception) { emptyList() }
            post { callback(result) }
        }
    }

    companion object {
        fun groupTextLines(words: List<Word>, page: Int): List<TextLineInfo> {
            val sorted = words.sortedWith(compareBy<Word> { it.baseline.y }.thenBy { it.baseline.x })
            val lines = mutableListOf<MutableList<Word>>()
            for (w in sorted) {
                val tol = max(2f, w.fontSize * 0.6f)
                val existing = lines.lastOrNull()
                if (existing != null && abs(existing.first().baseline.y - w.baseline.y) <= tol) {
                    existing.add(w)
                } else {
                    lines.add(mutableListOf(w))
                }
            }
            return lines.map { lw ->
                val ws = lw.sortedBy { it.baseline.x }
                val rect = ws.fold(ws.first().rect) { acc, w -> acc.union(w.rect) }
                val spans = ws.map { w ->
                    val (bold, italic, mono) = fontFlags(w.fontName)
                    TextSpan(
                        text = w.text, fontName = stripSubsetPrefix(w.fontName),
                        size = w.fontSize, rect = w.rect, origin = w.baseline,
                        bold = bold, italic = italic, mono = mono,
                        serif = isSerifFont(w.fontName),
                    )
                }
                TextLineInfo(
                    text = ws.joinToString(" ") { it.text },
                    page = page, rect = rect, spans = spans,
                    baselineY = ws.first().baseline.y,
                )
            }.sortedBy { it.rect.y0 }
        }
    }

    // -- outline ------------------------------------------------------------------
    fun outline(docId: String, callback: (List<OutlineEntry>, String) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            var entries = emptyList<OutlineEntry>()
            var source = "embedded"
            try {
                if (handle != null) {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try {
                        val root = doc.documentCatalog.documentOutline
                        val flat = mutableListOf<OutlineEntry>()
                        fun walk(item: com.tom_roush.pdfbox.pdmodel.interactive.documentnavigation.outline.PDOutlineItem, level: Int) {
                            val pageNum = destinationPage(doc, item)
                            flat.add(OutlineEntry(level, item.title ?: "", pageNum))
                            var child = item.firstChild
                            while (child != null) {
                                walk(child, level + 1)
                                child = child.nextSibling
                            }
                        }
                        var top = root?.firstChild
                        while (top != null) { walk(top, 1); top = top.nextSibling }
                        entries = flat
                        if (entries.isEmpty()) {
                            // auto-detected headings fallback (largest/bold lines)
                            entries = autoOutline(doc)
                            source = "headings"
                        }
                    } finally { doc.close() }
                }
            } catch (_: Exception) { }
            post { callback(entries, source) }
        }
    }

    private fun destinationPage(doc: PDDocument, item: com.tom_roush.pdfbox.pdmodel.interactive.documentnavigation.outline.PDOutlineItem): Int {
        return try {
            @Suppress("UNCHECKED_CAST")
            val m = item.javaClass.getMethod("findDestinationPage", PDDocument::class.java)
            (m.invoke(item, doc) as? PDPage)?.let { page ->
                (0 until doc.numberOfPages).firstOrNull { doc.pages.get(it) === page } ?: -1
            } ?: -1
        } catch (_: Exception) {
            try {
                val dest = item.destination ?: return -1
                val page = (dest as? com.tom_roush.pdfbox.pdmodel.interactive.documentnavigation.destination.PDPageDestination)?.page ?: return -1
                (0 until doc.numberOfPages).firstOrNull { doc.pages.get(it) === page } ?: -1
            } catch (_: Exception) { -1 }
        }
    }

    private fun autoOutline(doc: PDDocument): List<OutlineEntry> {
        // Headings = lines whose font size is well above the page median, or bold+large.
        val entries = mutableListOf<OutlineEntry>()
        val seen = mutableSetOf<String>()
        for (p in 0 until doc.numberOfPages) {
            val info = pageInfoOf(doc, p)
            val stripper = CharCollector()
            stripper.startPage = p + 1; stripper.endPage = p + 1; stripper.sortByPosition = true
            try { stripper.getText(doc) } catch (_: Exception) { continue }
            val words = buildWords(stripper.chars, info, p)
            if (words.isEmpty()) continue
            val sizes = words.map { it.fontSize }.sorted()
            val median = sizes[sizes.size / 2]
            val lines = groupTextLines(words, p)
            for (line in lines) {
                val maxSize = line.spans.maxOfOrNull { it.size } ?: 0f
                val text = line.text.trim()
                val isHeading = (maxSize >= median * 1.5f && maxSize >= 13f) ||
                    (line.spans.any { it.bold } && maxSize >= median * 1.25f && maxSize >= 12f)
                if (isHeading && text.length in 3..90 && seen.add("$p:$text")) {
                    entries.add(OutlineEntry(1, text, p))
                }
            }
            if (entries.size >= 200) break
        }
        return entries
    }

    // -- links ----------------------------------------------------------------------
    fun links(docId: String, page: Int, callback: (List<LinkRect>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = mutableListOf<LinkRect>()
            try {
                if (handle != null) {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try {
                        val info = pageInfoOf(doc, page)
                        doc.pages.get(page).annotations.forEach { annot ->
                            if (annot is PDAnnotationLink) {
                                val r = annot.rectangle ?: return@forEach
                                // user rect -> display rect
                                val c1 = info.userToDisplay(r.lowerLeftX, r.lowerLeftY)
                                val c2 = info.userToDisplay(r.upperRightX, r.upperRightY)
                                val rect = RectPt(minOf(c1.first, c2.first), minOf(c1.second, c2.second),
                                    maxOf(c1.first, c2.first), maxOf(c1.second, c2.second))
                                var uri: String? = null
                                var destPage: Int? = null
                                try {
                                    val action = annot.action
                                    if (action is PDActionURI) uri = action.uri
                                    else if (action == null) {
                                        val destPageObj = (annot.destination as? com.tom_roush.pdfbox.pdmodel.interactive.documentnavigation.destination.PDPageDestination)?.page
                                        if (destPageObj != null) {
                                            destPage = (0 until doc.numberOfPages).firstOrNull { doc.pages.get(it) === destPageObj }
                                        }
                                    }
                                } catch (_: Exception) { }
                                result.add(LinkRect(page, rect, uri, destPage))
                            }
                        }
                    } finally { doc.close() }
                }
            } catch (_: Exception) { }
            post { callback(result) }
        }
    }

    // -- annotations list ------------------------------------------------------------
    fun annotEntries(docId: String, callback: (List<AnnotEntry>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle == null) emptyList()
                else {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try { extractAnnotEntries(doc) } finally { doc.close() }
                }
            } catch (_: Exception) { emptyList() }
            post { callback(result) }
        }
    }

    // -- search ----------------------------------------------------------------------
    fun search(
        docId: String,
        query: String,
        matchCase: Boolean,
        wholeWord: Boolean,
        startPage: Int = 0,
        callback: (List<SearchHit>, Int) -> Unit,
    ) {
        executor.execute {
            val handle = docs[docId]
            val hits = mutableListOf<SearchHit>()
            var totalPages = 0
            try {
                if (handle != null && query.isNotBlank()) {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try {
                        totalPages = doc.numberOfPages
                        var counter = 0
                        val ordered = (startPage until totalPages) + (0 until startPage)
                        for (p in ordered) {
                            val words = handle.wordsCache[p] ?: wordsForPage(handle, doc, p).also { handle.wordsCache[p] = it }
                            val pageHits = searchWordsPage(words, p, query, matchCase, wholeWord, counter)
                            counter += pageHits.size
                            hits.addAll(pageHits)
                        }
                        // renumber in document order for the Find list
                        val sorted = hits.sortedWith(compareBy<SearchHit> { it.page }.thenBy { it.rects.firstOrNull()?.y0 ?: 0f })
                        val renumbered = sorted.mapIndexed { i, h -> h.copy(number = i + 1) }
                        post { callback(renumbered, totalPages) }
                        return@execute
                    } finally { doc.close() }
                }
            } catch (_: Exception) { }
            post { callback(hits, totalPages) }
        }
    }

    private fun searchWordsPage(
            words: List<Word>, page: Int, query: String,
            matchCase: Boolean, wholeWord: Boolean, startNumber: Int,
        ): List<SearchHit> {
            // join words with a space mapping char offsets -> word indices
            val sb = StringBuilder()
            val ranges = mutableListOf<IntRange>()
            for (w in words) {
                val start = sb.length
                sb.append(w.text)
                ranges.add(start until sb.length)
                sb.append(' ')
            }
            val hay = if (matchCase) sb.toString() else sb.toString().lowercase()
            val needle = if (matchCase) query else query.lowercase()
            val hits = mutableListOf<SearchHit>()
            var from = 0
            while (true) {
                val idx = hay.indexOf(needle, from)
                if (idx < 0) break
                val end = idx + needle.length
                val wholeOk = !wholeWord ||
                    ((idx == 0 || !hay[idx - 1].isLetterOrDigit()) && (end >= hay.length || !hay[end].isLetterOrDigit()))
                if (wholeOk) {
                    val matched = ranges.indices.filter { r ->
                        val wr = ranges[r]; wr.first < end && wr.last + 1 > idx
                    }
                    val rects = matched.map { words[it].rect }
                    val firstIdx = matched.firstOrNull() ?: 0
                    val lo = maxOf(0, firstIdx - 2); val hi = min(words.size - 1, (matched.lastOrNull() ?: firstIdx) + 2)
                    val snippet = words.subList(lo, hi + 1).joinToString(" ") { it.text }
                    hits.add(SearchHit(page, rects, snippet, startNumber + hits.size + 1))
                }
                from = idx + max(1, needle.length.coerceAtLeast(1))
                if (needle.isEmpty()) break
            }
            return hits
        }

    // -- forms ------------------------------------------------------------------------
    fun formFields(docId: String, callback: (List<FormFieldInfo>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = mutableListOf<FormFieldInfo>()
            try {
                if (handle != null) {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try {
                        val acro = doc.documentCatalog.acroForm
                        acro?.fieldTree?.forEach { field ->
                            val name = field.fullyQualifiedName ?: return@forEach
                            val type = when (field) {
                                is com.tom_roush.pdfbox.pdmodel.interactive.form.PDTextField -> "Text"
                                is com.tom_roush.pdfbox.pdmodel.interactive.form.PDCheckBox -> "CheckBox"
                                is com.tom_roush.pdfbox.pdmodel.interactive.form.PDRadioButton -> "RadioButton"
                                is com.tom_roush.pdfbox.pdmodel.interactive.form.PDComboBox -> "ComboBox"
                                is com.tom_roush.pdfbox.pdmodel.interactive.form.PDListBox -> "ListBox"
                                else -> "Text"
                            }
                            val value: Any? = try {
                                when (field) {
                                    is com.tom_roush.pdfbox.pdmodel.interactive.form.PDCheckBox -> field.valueAsString == "Yes"
                                    is com.tom_roush.pdfbox.pdmodel.interactive.form.PDTextField -> field.valueAsString
                                    is com.tom_roush.pdfbox.pdmodel.interactive.form.PDChoice -> field.valueAsString
                                    else -> field.valueAsString
                                }
                            } catch (_: Exception) { null }
                            val choices = try {
                                (field as? com.tom_roush.pdfbox.pdmodel.interactive.form.PDChoice)?.options ?: emptyList()
                            } catch (_: Exception) { emptyList() }
                            result.add(FormFieldInfo(name, type, value, choices))
                        }
                    } finally { doc.close() }
                }
            } catch (_: Exception) { }
            post { callback(result) }
        }
    }

    // -- answer lines / background / pixel sampling -------------------------------------
    fun answerLines(docId: String, page: Int, callback: (AnswerLinesResult) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle == null) AnswerLinesResult(emptyList(), emptyList())
                else {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try {
                        val info = pageInfoOf(doc, page)
                        val paths = PathCollector.collect(doc.pages.get(page), info)
                        val words = handle.wordsCache[page] ?: wordsForPage(handle, doc, page).also { handle.wordsCache[page] = it }
                        var result = com.inkpdf.android.analysis.detectAnswerBlocksFromPaths(
                            paths, words, page, pageHeight = info.displayH)
                        // Raster fallback for scanned/hybrid pages (PC parity)
                        if (result.first.size < 2 || paths.hasImage) {
                            val bmp = renderLocked(handle, page, 150f / 72f)
                            if (bmp != null) {
                                val raster = com.inkpdf.android.analysis.extractRasterSegments(
                                    bmp, info.displayW, info.displayH)
                                bmp.recycle()
                                if (raster.isNotEmpty()) {
                                    result = com.inkpdf.android.analysis.detectAnswerBlocksFromPaths(
                                        paths, words, page, pageHeight = info.displayH, rasterSegments = raster)
                                }
                            }
                        }
                        handle.linesCache[page] = AnswerLinesResult(result.first, result.second)
                        AnswerLinesResult(result.first, result.second)
                    } finally { doc.close() }
                }
            } catch (_: Exception) { AnswerLinesResult(emptyList(), emptyList()) }
            post { callback(result) }
        }
    }

    fun filledRects(docId: String, page: Int, callback: (List<FilledRect>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle != null) {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    try {
                        val info = pageInfoOf(doc, page)
                        PathCollector.collect(doc.pages.get(page), info).filledRects
                    } finally { doc.close() }
                } else emptyList()
            } catch (_: Exception) { emptyList() }
            post { callback(result) }
        }
    }

    /** Snapshot a page region (same rendering as the viewer) for the snapshot tool. */
    fun snapshotRegion(
        docId: String,
        page: Int,
        rectPt: RectPt,
        callback: (Bitmap?) -> Unit,
    ) {
        executor.execute {
            val handle = docs[docId]
            val bmp = try {
                if (handle == null) null else {
                    val full = renderLocked(handle, page, 2.5f)
                    full?.let { src ->
                        val info = (handle.cachedInfos ?: loadPageInfos(handle.workingFile, handle.password))[page]
                        val scaleX = src.width.toFloat() / info.displayW
                        val scaleY = src.height.toFloat() / info.displayH
                        val l = (rectPt.x0 * scaleX).toInt().coerceIn(0, src.width - 1)
                        val t = (rectPt.y0 * scaleY).toInt().coerceIn(0, src.height - 1)
                        val r = (rectPt.x1 * scaleX).toInt().coerceIn(l + 1, src.width)
                        val b = (rectPt.y1 * scaleY).toInt().coerceIn(t + 1, src.height)
                        Bitmap.createBitmap(src, l, t, r - l, b - t)
                    }
                }
            } catch (_: Exception) { null }
            post { callback(bmp) }
        }
    }

    /** Pixel colour at a display-space point (eyedropper on empty space). */
    fun samplePixel(docId: String, page: Int, x: Float, y: Float, callback: (Triple<Int, Int, Int>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle == null) Triple(255, 255, 255) else {
                    val bmp = renderLocked(handle, page, 2f) ?: Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888)
                    val info = (handle.cachedInfos ?: loadPageInfos(handle.workingFile, handle.password))[page]
                    val px = (x / info.displayW * bmp.width).toInt().coerceIn(0, bmp.width - 1)
                    val py = (y / info.displayH * bmp.height).toInt().coerceIn(0, bmp.height - 1)
                    val c = bmp.getPixel(px, py)
                    bmp.recycle()
                    Triple(AColor.red(c), AColor.green(c), AColor.blue(c))
                }
            } catch (_: Exception) { Triple(255, 255, 255) }
            post { callback(result) }
        }
    }

    /**
     * Dominant text colour inside a bbox: average of the darkest fifth of
     * pixels (PDFBox extraction carries no span colour, so we read it off the
     * rendered page the way the PC eyedropper fallback samples pixels).
     */
    fun textColorInRect(docId: String, page: Int, rect: RectPt, callback: (Triple<Int, Int, Int>) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val result = try {
                if (handle == null) Triple(0, 0, 0) else {
                    val bmp = renderLocked(handle, page, 2.5f) ?: Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888)
                    val info = (handle.cachedInfos ?: loadPageInfos(handle.workingFile, handle.password))[page]
                    val l = (rect.x0 / info.displayW * bmp.width).toInt().coerceIn(0, bmp.width - 1)
                    val t = (rect.y0 / info.displayH * bmp.height).toInt().coerceIn(0, bmp.height - 1)
                    val r = (rect.x1 / info.displayW * bmp.width).toInt().coerceIn(l + 1, bmp.width)
                    val b = (rect.y1 / info.displayH * bmp.height).toInt().coerceIn(t + 1, bmp.height)
                    val pixels = IntArray((r - l) * (b - t))
                    bmp.getPixels(pixels, 0, r - l, l, t, r - l, b - t)
                    bmp.recycle()
                    val sorted = pixels.sortedBy { c ->
                        AColor.red(c) * 299 + AColor.green(c) * 587 + AColor.blue(c) * 114
                    }
                    val darkest = sorted.take(max(1, sorted.size / 5))
                    Triple(
                        darkest.map { AColor.red(it) }.average().toInt(),
                        darkest.map { AColor.green(it) }.average().toInt(),
                        darkest.map { AColor.blue(it) }.average().toInt(),
                    )
                }
            } catch (_: Exception) { Triple(0, 0, 0) }
            post { callback(result) }
        }
    }

    /**
     * Page background under a text bbox: topmost filled rect containing it
     * wins (content-stream analysis); else the median bright pixel in a strip
     * around the bbox; else white. Mirrors PC `analysis/background.py`.
     */
    fun backgroundColor(
        docId: String, page: Int, bbox: RectPt,
        fallback: Triple<Int, Int, Int> = Triple(255, 255, 255),
        callback: (Triple<Int, Int, Int>) -> Unit,
    ) {
        executor.execute {
            val handle = docs[docId]
            var result: Triple<Int, Int, Int>? = null
            try {
                if (handle != null) {
                    val doc = loadDoc(handle.workingFile, handle.password)
                    val rects = try {
                        val info = pageInfoOf(doc, page)
                        PathCollector.collect(doc.pages.get(page), info).filledRects
                    } finally { doc.close() }
                    val containing = rects.lastOrNull { fr ->
                        bbox.x0 >= fr.rect.x0 - 1f && bbox.x1 <= fr.rect.x1 + 1f &&
                            bbox.y0 >= fr.rect.y0 - 1f && bbox.y1 <= fr.rect.y1 + 1f
                    }
                    if (containing != null) {
                        result = containing.rgb
                    } else {
                        val bmp = renderLocked(handle, page, 2f) ?: Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888)
                        val info = (handle.cachedInfos ?: loadPageInfos(handle.workingFile, handle.password))[page]
                        val strip = RectPt(
                            (bbox.x0 - 14f).coerceAtLeast(0f), (bbox.y0 - 4f).coerceAtLeast(0f),
                            (bbox.x1 + 14f).coerceAtMost(info.displayW), (bbox.y1 + 4f).coerceAtMost(info.displayH),
                        )
                        val l = (strip.x0 / info.displayW * bmp.width).toInt().coerceIn(0, bmp.width - 1)
                        val t = (strip.y0 / info.displayH * bmp.height).toInt().coerceIn(0, bmp.height - 1)
                        val r = (strip.x1 / info.displayW * bmp.width).toInt().coerceIn(l + 1, bmp.width)
                        val b = (strip.y1 / info.displayH * bmp.height).toInt().coerceIn(t + 1, bmp.height)
                        val pixels = IntArray((r - l) * (b - t))
                        bmp.getPixels(pixels, 0, r - l, l, t, r - l, b - t)
                        bmp.recycle()
                        // exclude the darkest (text) pixels, median of the rest
                        val lums = pixels.map { Triple(AColor.red(it), AColor.green(it), AColor.blue(it)) }
                            .sortedBy { it.first * 299 + it.second * 587 + it.third * 114 }
                        val rest = lums.drop(lums.size / 3)
                        result = if (rest.isNotEmpty()) rest[rest.size / 2] else Triple(255, 255, 255)
                    }
                }
            } catch (_: Exception) { }
            post { callback(result ?: fallback) }
        }
    }

    /** Full-page bitmap at ~150 dpi for OCR. */
    fun renderForOcr(docId: String, page: Int, callback: (Bitmap?) -> Unit) {
        executor.execute {
            val handle = docs[docId]
            val bmp = try { if (handle == null) null else renderLocked(handle, page, 150f / 72f) } catch (_: Exception) { null }
            post { callback(bmp) }
        }
    }

    fun shutdown() {
        executor.shutdown()
    }
}

data class AnswerLinesResult(
    val lines: List<com.inkpdf.android.analysis.AnswerLine>,
    val blocks: List<com.inkpdf.android.analysis.AnswerBlock>,
)

data class FilledRect(val rect: RectPt, val rgb: Triple<Int, Int, Int>)

private fun extractAnnotEntries(doc: PDDocument): List<AnnotEntry> {
    val entries = mutableListOf<AnnotEntry>()
    var origCounter = 0
    doc.pages.forEachIndexed { pageIdx, page ->
        val info = pageInfoOf(doc, pageIdx)
        try {
            page.annotations.forEach { annot ->
                val subtype = annot.subtype ?: "Unknown"
                val r = annot.rectangle
                val rect = if (r != null) {
                    val c1 = info.userToDisplay(r.lowerLeftX - info.cropX, r.lowerLeftY - info.cropY)
                    val c2 = info.userToDisplay(r.upperRightX - info.cropX, r.upperRightY - info.cropY)
                    RectPt(minOf(c1.first, c2.first), minOf(c1.second, c2.second),
                        maxOf(c1.first, c2.first), maxOf(c1.second, c2.second))
                } else RectPt(0f, 0f, 0f, 0f)
                // session op id stamped into the annot dict by our writer
                val opId = try {
                    annot.cosObject.getItem(com.tom_roush.pdfbox.cos.COSName.getPDFName("InkPDFOp"))
                        ?.let { (it as? com.tom_roush.pdfbox.cos.COSString)?.string }
                } catch (_: Exception) { null }
                val myIndex = origCounter++
                val id = opId ?: "orig:$myIndex"
                val contents = try { annot.contents ?: "" } catch (_: Exception) { "" }
                val colorHex = try {
                    val c = annot.color
                    val vals = c?.components
                    if (vals != null && vals.size >= 3) rgbToHex(Triple(
                        (vals[0] * 255).roundToInt(), (vals[1] * 255).roundToInt(), (vals[2] * 255).roundToInt()))
                    else "#ffe028"
                } catch (_: Exception) { "#ffe028" }
                val displaySubtype = when (subtype) {
                    "TextMarkup" -> when (try { (annot as? com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationTextMarkup)?.subtype } catch (_: Exception) { null }) {
                        "Underline" -> "Underline"; "StrikeOut" -> "StrikeOut"; "Squiggly" -> "Squiggly"; else -> "Highlight"
                    }
                    "Square" -> "Rect"
                    "Circle" -> "Ellipse"
                    else -> subtype
                }
                entries.add(AnnotEntry(
                    id = id, page = pageIdx, subtype = displaySubtype, rect = rect,
                    text = contents, colorHex = colorHex, isSession = opId != null,
                ))
            }
        } catch (_: Exception) { }
    }
    return entries
}
