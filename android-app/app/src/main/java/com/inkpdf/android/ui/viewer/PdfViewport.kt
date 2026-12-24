package com.inkpdf.android.ui.viewer

import android.content.Intent
import android.graphics.Paint
import android.graphics.Typeface
import android.net.Uri
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.changedToUpIgnoreConsumed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.editor.HandwritingFonts
import com.inkpdf.android.pdf.PageInfo
import com.inkpdf.android.pdf.Pt
import com.inkpdf.android.pdf.RectPt
import com.inkpdf.android.pdf.hexToRgb
import com.inkpdf.android.pdf.rgbToHex
import com.inkpdf.android.session.Operation
import com.inkpdf.android.session.activeWriteOps
import com.inkpdf.android.session.annotOp
import com.inkpdf.android.theme.parseColor
import com.inkpdf.android.tools.PageMode
import com.inkpdf.android.tools.Tool
import com.inkpdf.android.viewmodel.BitmapKey
import com.inkpdf.android.viewmodel.DocumentState
import com.inkpdf.android.viewmodel.EditSessionState
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.viewmodel.SelectionState
import com.inkpdf.android.viewmodel.Sheet
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

private fun zoomBucket(pxPerPt: Float): Float {
    val step = ln(1.3f)
    val k = (ln(max(pxPerPt, 0.05f)) / step).roundToInt()
    return exp(k * step)
}

private enum class GestureMode { NONE, PAN, PINCH, TOOL, RULER }

/**
 * The document viewport: continuous/single/two/book layouts, pinch zoom +
 * pan with inertia collaborating with the active tool's one-finger gestures
 * (two fingers always take over for zoom/pan), page rendering through the
 * engine's bitmap cache, and every tool's pointer handling.
 */
@Composable
fun PdfViewport(
    vm: MainViewModel,
    doc: DocumentState,
    modifier: Modifier = Modifier,
    bitmapCache: LruBitmapCache,
    onFocusPane: () -> Unit = {},
) {
    val context = LocalContext.current
    val density = LocalDensity.current
    val theme = vm.theme
    val session = doc.writeSession
    val editSession = doc.editSession

    var vpSize by remember(doc.id) { mutableStateOf(IntSize.Zero) }
    var offsetX by remember(doc.id) { mutableFloatStateOf(0f) }
    var offsetY by remember(doc.id) { mutableFloatStateOf(0f) }
    var positioned by remember(doc.id) { mutableStateOf(false) }
    var baseLocked by remember(doc.id) { mutableFloatStateOf(0f) }
    var prevZoom by remember(doc.id) { mutableFloatStateOf(1f) }
    var blinkOn by remember(doc.id) { mutableStateOf(true) }

    val infos = doc.pageInfos
    val rot = doc.viewRotation
    val maxRotW = remember(infos, rot) { ViewerLayout.maxRotatedWidth(infos, rot) }
    val unit = remember(doc.pageMode, doc.currentPage, infos.size, rot) {
        ViewerLayout.pagingUnit(doc.pageMode, doc.currentPage, infos.size)
    }
    val layouts = remember(infos, unit, rot, maxRotW, doc.pageMode) {
        ViewerLayout.layoutUnit(infos, unit, doc.pageMode, rot, maxRotW)
    }
    val vpW = vpSize.width.toFloat()
    val vpH = vpSize.height.toFloat()
    val currentInfo = infos.getOrNull(doc.currentPage)
    val fitNow = if (vpW > 0f && currentInfo != null) {
        val (rw, _) = ViewerLayout.rotatedSize(currentInfo, rot)
        vpW / max(1f, rw)
    } else 1f
    // leaving fit-width locks the base scale (mixed page sizes stay put)
    if (prevZoom == 1f && doc.zoomFactor != 1f && fitNow > 0f) {
        baseLocked = fitNow
    }
    prevZoom = doc.zoomFactor
    val base = if (doc.zoomFactor == 1f) fitNow else if (baseLocked > 0f) baseLocked else fitNow
    val pxPerPt = max(0.05f, base * doc.zoomFactor)

    fun layoutOf(page: Int): PageLayout? = layouts.firstOrNull { it.page == page }
    fun originPx(l: PageLayout): Offset = Offset(offsetX + l.x * pxPerPt, offsetY + l.y * pxPerPt)
    fun screenToPage(pos: Offset): Pair<Int, Pt>? {
        for (l in layouts) {
            val o = originPx(l)
            val rwPx = l.w * pxPerPt; val rhPx = l.h * pxPerPt
            if (pos.x in o.x..(o.x + rwPx) && pos.y in o.y..(o.y + rhPx)) {
                val local = Pt((pos.x - o.x) / pxPerPt, (pos.y - o.y) / pxPerPt)
                return l.page to l.rotatedToDisplay(local.x, local.y, rot)
            }
        }
        return null
    }
    fun pagePtToScreen(page: Int, pt: Pt): Offset? {
        val l = layoutOf(page) ?: return null
        val r = l.displayToRotated(pt.x, pt.y, rot)
        val o = originPx(l)
        return Offset(o.x + r.x * pxPerPt, o.y + r.y * pxPerPt)
    }

    fun clampOffset() {
        if (vpW <= 0f || vpH <= 0f || layouts.isEmpty()) return
        val minDocX = layouts.minOf { it.x }; val maxDocX = layouts.maxOf { it.x + it.w }
        val minDocY = layouts.minOf { it.y }; val maxDocY = layouts.maxOf { it.y + it.h }
        // keep at least 48px of content on screen on every side
        offsetX = offsetX.coerceIn(48f - maxDocX * pxPerPt, vpW - 48f - minDocX * pxPerPt)
        offsetY = offsetY.coerceIn(48f - maxDocY * pxPerPt, vpH - 48f - minDocY * pxPerPt)
    }

    fun snapToPage(page: Int, animate: Boolean = false) {
        if (vpW <= 0f || infos.isEmpty()) return
        val target = page.coerceIn(0, infos.lastIndex)
        if (doc.pageMode == PageMode.CONTINUOUS) {
            offsetX = (vpW - maxRotW * pxPerPt) / 2f
            val l = layoutOf(target)
            offsetY = if (l != null) -l.y * pxPerPt + 24f else offsetY
        } else {
            val unitPages = ViewerLayout.pagingUnit(doc.pageMode, target, infos.size)
            val unitLayouts = ViewerLayout.layoutUnit(infos, unitPages, doc.pageMode, rot, maxRotW)
            val maxH = unitLayouts.maxOfOrNull { it.h } ?: 800f
            offsetX = vpW / 2f
            offsetY = (vpH - maxH * pxPerPt) / 2f
        }
        positioned = true
    }

    // initial position + goto requests
    LaunchedEffect(doc.id, vpSize, doc.pageInfos.size) {
        if (vpW > 0f && !positioned && infos.isNotEmpty()) {
            snapToPage(doc.currentPage)
        }
    }
    LaunchedEffect(doc.pendingGotoSerial) {
        val target = doc.pendingGotoPage
        if (target != null && vpW > 0f && infos.isNotEmpty()) {
            // recompute with the unit for the target page
            if (doc.pageMode != PageMode.CONTINUOUS) {
                snapToPage(target)
            } else {
                offsetX = (vpW - maxRotW * pxPerPt) / 2f
                val l = layouts.firstOrNull { it.page == target }
                if (l != null) offsetY = -l.y * pxPerPt + 24f
                positioned = true
            }
            doc.pendingGotoPage = null
        }
    }
    LaunchedEffect(doc.pageMode, rot) {
        if (positioned && vpW > 0f) snapToPage(doc.currentPage)
    }

    // continuous current-page tracking from the viewport centre
    LaunchedEffect(offsetX, offsetY, pxPerPt, layouts) {
        if (doc.pageMode != PageMode.CONTINUOUS || vpW <= 0f) return@LaunchedEffect
        val center = Offset(vpW / 2f, vpH / 2f)
        val hit = screenToPage(center)?.first
            ?: layouts.minByOrNull { l ->
                val o = originPx(l)
                val cy = o.y + l.h * pxPerPt / 2f
                abs(cy - vpH / 2f)
            }?.page
        if (hit != null && hit != doc.currentPage) {
            doc.currentPage = hit
        }
    }

    // -- bitmaps ---------------------------------------------------------------
    val bucket = zoomBucket(pxPerPt)
    val bitmaps = remember(doc.id) { mutableStateMapOf<BitmapKey, android.graphics.Bitmap>() }
    val inflight = remember(doc.id) { mutableSetOf<BitmapKey>() }
    LaunchedEffect(doc.opsVersion) {
        val stale = bitmaps.keys.filter { it.version != doc.opsVersion }
        stale.forEach { bitmaps.remove(it) }
        bitmapCache.removeDoc(doc.id)
    }
    val visiblePages = remember(layouts, offsetX, offsetY, pxPerPt, vpW, vpH, infos.size) {
        val result = mutableListOf<Int>()
        for (l in layouts) {
            val o = originPx(l)
            val rect = Rect(o, Size(l.w * pxPerPt, l.h * pxPerPt))
            if (rect.overlaps(Rect(-300f, -400f, vpW + 300f, vpH + 400f))) result.add(l.page)
        }
        val buffered = result.toMutableSet()
        result.forEach { p ->
            for (d in -2..2) {
                val np = p + d
                if (np in infos.indices) buffered.add(np)
            }
        }
        buffered.toList()
    }
    LaunchedEffect(visiblePages, bucket, doc.opsVersion, doc.id) {
        for (page in visiblePages) {
            val key = BitmapKey(doc.id, page, bucket, doc.opsVersion, rot)
            val existing = bitmaps[key]
            if (existing != null && !existing.isRecycled) continue
            if (key in inflight) continue
            inflight.add(key)
            vm.engine.renderPage(doc.id, page, bucket) { bmp ->
                inflight.remove(key)
                if (bmp != null) {
                    bitmapCache.put(key, bmp)
                    if (!bmp.isRecycled) bitmaps[key] = bmp
                }
            }
        }
    }
    // words/lines/links prefetch for visible pages
    LaunchedEffect(visiblePages, doc.opsVersion) {
        for (page in visiblePages) {
            if (page !in doc.wordsCache) {
                vm.engine.words(doc.id, page) { w -> if (w.isNotEmpty()) doc.wordsCache[page] = w }
            }
            if (page !in doc.linesCache) {
                vm.engine.answerLines(doc.id, page) { r ->
                    doc.linesCache[page] = r.lines to r.blocks
                }
            }
            if (page !in doc.textLinesCache) {
                vm.engine.textLines(doc.id, page) { doc.textLinesCache[page] = it }
            }
            if (page !in doc.linksCache) {
                vm.engine.links(doc.id, page) { doc.linksCache[page] = it }
            }
        }
    }

    // -- gesture / tool state ------------------------------------------------------
    var gestureMode by remember(doc.id) { mutableStateOf(GestureMode.NONE) }
    val strokePts = remember(doc.id) { mutableStateListOf<Pt>() }
    var strokePage by remember(doc.id) { mutableIntStateOf(-1) }
    var dragStart by remember(doc.id) { mutableStateOf<Pair<Int, Pt>?>(null) }
    var dragCurrent by remember(doc.id) { mutableStateOf<Pair<Int, Pt>?>(null) }
    var movingAnnot by remember(doc.id) { mutableStateOf<com.inkpdf.android.pdf.AnnotEntry?>(null) }
    var movingAnnotDelta by remember(doc.id) { mutableStateOf(Pt(0f, 0f)) }
    val eraseCollected = remember(doc.id) { mutableListOf<Operation>() }
    val eraseIds = remember(doc.id) { mutableSetOf<String>() }
    var eraseCount by remember(doc.id) { mutableIntStateOf(0) }
    var pendingTapPt by remember(doc.id) { mutableStateOf<Pair<Int, Pt>?>(null) }
    var pendingEditPt by remember(doc.id) { mutableStateOf<Pair<Int, Pt>?>(null) }

    val keyboard = LocalSoftwareKeyboardController.current
    val imeBottom = WindowInsets.ime.getBottom(density)

    fun ensureLines(page: Int) {
        if (page !in doc.linesCache) {
            vm.engine.answerLines(doc.id, page) { r -> doc.linesCache[page] = r.lines to r.blocks }
        }
        if (page !in doc.wordsCache) {
            vm.engine.words(doc.id, page) { w -> doc.wordsCache[page] = w }
        }
        if (page !in doc.textLinesCache) {
            vm.engine.textLines(doc.id, page) { doc.textLinesCache[page] = it }
        }
    }

    fun wordsOnPage(page: Int): List<com.inkpdf.android.pdf.Word> = doc.wordsCache[page] ?: emptyList()

    fun selectWordsInRect(page: Int, rect: RectPt): SelectionState? {
        val words = wordsOnPage(page)
        val idx = words.indices.filter { i ->
            val r = words[i].rect
            r.x1 >= rect.x0 && r.x0 <= rect.x1 && r.y1 >= rect.y0 && r.y0 <= rect.y1
        }
        if (idx.isEmpty()) return null
        return SelectionState(page, idx, idx.joinToString(" ") { words[it].text })
    }

    fun selectWordsBetween(start: Pair<Int, Pt>, end: Pair<Int, Pt>): SelectionState? {
        val (p0, t0) = start; val (p1, t1) = end
        if (p0 == p1) {
            val rect = RectPt(minOf(t0.x, t1.x), minOf(t0.y, t1.y), maxOf(t0.x, t1.x), maxOf(t0.y, t1.y))
            return selectWordsInRect(p0, rect)
        }
        val lo = minOf(p0, p1); val hi = maxOf(p0, p1)
        val startPt = if (p0 < p1) t0 else t1
        val endPt = if (p0 < p1) t1 else t0
        val all = mutableListOf<Int>()
        var textParts = mutableListOf<String>()
        var firstPage = lo
        for (page in lo..hi) {
            val words = wordsOnPage(page)
            val sel = words.indices.filter { i ->
                val r = words[i].rect
                when (page) {
                    lo -> r.x1 >= startPt.x && r.y1 >= startPt.y - 2f
                    hi -> r.x0 <= endPt.x && r.y0 <= endPt.y + 2f
                    else -> true
                }
            }
            if (page == firstPage) all.addAll(sel) else all.addAll(sel.map { it + 100000 * (page - firstPage) })
            textParts.addAll(sel.map { words[it].text })
        }
        // multi-page selections are anchored on the start page for copy purposes
        return SelectionState(lo, all.map { it % 100000 }, textParts.joinToString(" "))
    }

    fun wordAt(page: Int, pt: Pt): Int? {
        val words = wordsOnPage(page)
        return words.indices.minByOrNull { i ->
            val r = words[i].rect
            val dx = when { pt.x < r.x0 -> r.x0 - pt.x; pt.x > r.x1 -> pt.x - r.x1; else -> 0f }
            val dy = when { pt.y < r.y0 -> r.y0 - pt.y; pt.y > r.y1 -> pt.y - r.y1; else -> 0f }
            dx * dx + dy * dy
        }?.takeIf { i ->
            val r = words[i].rect
            r.contains(pt.x, pt.y, pad = max(6f, words[i].fontSize * 0.8f))
        }
    }

    fun openEditAt(page: Int, pt: Pt) {
        val lines = doc.textLinesCache[page] ?: return
        val line = lines.minByOrNull { l ->
            val dy = when { pt.y < l.rect.y0 -> l.rect.y0 - pt.y; pt.y > l.rect.y1 -> pt.y - l.rect.y1; else -> 0f }
            val dx = when { pt.x < l.rect.x0 -> l.rect.x0 - pt.x; pt.x > l.rect.x1 -> pt.x - l.rect.x1; else -> 0f }
            dx * dx + dy * dy
        } ?: return
        val span = line.spans.firstOrNull() ?: return
        val session = EditSessionState(
            page = page, line = line, text = line.text,
            originX = span.origin.x, originY = span.origin.y,
            bbox = line.rect, size = span.size,
            fontName = span.fontName, fontfile = null,
            colorHex = "#000000", backgroundRgb = Triple(255, 255, 255),
            bold = span.bold, italic = span.italic,
            mono = span.mono, serif = span.serif,
            originalText = line.text,
        )
        doc.editSession = session
        vm.engine.textColorInRect(doc.id, page, span.rect) { rgb ->
            session.colorHex = rgbToHex(rgb)
        }
        vm.engine.backgroundColor(doc.id, page, line.rect) { rgb ->
            session.backgroundRgb = rgb
        }
        vm.flash("Editing text — type, then Done")
    }

    // re-place a pending write tap once lines arrive; open pending edit similarly
    LaunchedEffect(pendingTapPt, doc.linesCache.size, doc.writeSession) {
        val pending = pendingTapPt ?: return@LaunchedEffect
        val (page, pt) = pending
        val s = doc.writeSession ?: return@LaunchedEffect
        if (s.page == page && s.text.isEmpty()) {
            val (lines, blocks) = doc.linesCache[page] ?: return@LaunchedEffect
            s.placeAtTap(context, pt.x, pt.y, lines, blocks, infos.getOrNull(page)?.displayW ?: 595f)
            pendingTapPt = null
        }
    }
    // external request (selection bar "Edit text") to open an edit session
    LaunchedEffect(vm.editAtRequest) {
        val req = vm.editAtRequest ?: return@LaunchedEffect
        val (page, pt) = req
        ensureLines(page)
        if (page in doc.textLinesCache) {
            openEditAt(page, pt)
        } else {
            pendingEditPt = page to pt
        }
        vm.editAtRequest = null
    }

    LaunchedEffect(pendingEditPt, doc.textLinesCache.size) {
        val pending = pendingEditPt ?: return@LaunchedEffect
        val (page, pt) = pending
        if (page in doc.textLinesCache) {
            openEditAt(page, pt)
            pendingEditPt = null
        }
    }

    fun followLink(page: Int, pt: Pt): Boolean {
        val links = doc.linksCache[page] ?: return false
        val link = links.firstOrNull { it.rect.contains(pt.x, pt.y, pad = 4f) } ?: return false
        if (link.uri != null) {
            try {
                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(link.uri)))
            } catch (_: Exception) {
                vm.flash("Could not open link")
            }
            return true
        }
        if (link.destPage != null) {
            vm.gotoPage(doc, link.destPage)
            return true
        }
        return false
    }

    fun hitWriteOp(page: Int, pt: Pt): Operation? {
        val ops = activeWriteOps(doc.ops())
        for (op in ops.asReversed()) {
            if (doc.opPage(op) != page) continue
            val bbox = vm.writeOpBbox(doc, op) ?: continue
            if (bbox.contains(pt.x, pt.y, pad = 4f)) return op
        }
        return null
    }

    fun hitAnnot(page: Int, pt: Pt): com.inkpdf.android.pdf.AnnotEntry? {
        val entries = doc.annotEntries.filter { it.page == page }
        for (e in entries.asReversed()) {
            if (e.quads.isNotEmpty()) {
                if (e.quads.any { it.contains(pt.x, pt.y, pad = 3f) }) return e
            } else if (e.rect.contains(pt.x, pt.y, pad = 3f)) return e
        }
        return null
    }

    // caret blink
    val activeSession = session
    LaunchedEffect(activeSession) {
        if (activeSession == null) return@LaunchedEffect
        while (doc.writeSession === activeSession) {
            blinkOn = !blinkOn
            delay(530)
        }
    }

    // keep the caret above the keyboard: scroll when IME appears / caret moves
    LaunchedEffect(activeSession?.caret, imeBottom, activeSession) {
        val s = activeSession ?: return@LaunchedEffect
        if (imeBottom <= 0) return@LaunchedEffect
        s.layout(context)
        val (cx, top, _) = s.caretXY(context)
        val screen = pagePtToScreen(s.page, Pt(cx, top)) ?: return@LaunchedEffect
        val visibleBottom = vpH - imeBottom.toFloat()
        val targetY = visibleBottom * 0.62f
        if (screen.y > targetY) {
            offsetY -= (screen.y - targetY)
            clampOffset()
        }
    }

    val viewportScope = androidx.compose.runtime.rememberCoroutineScope()

    fun localPtForPage(page: Int, pos: Offset): Pt? {
        val l = layoutOf(page) ?: return null
        val o = originPx(l)
        val local = Pt((pos.x - o.x) / pxPerPt, (pos.y - o.y) / pxPerPt)
        return l.rotatedToDisplay(local.x, local.y, rot)
    }

    fun nextUnitPage(d: DocumentState): Int? {
        val count = d.pageInfos.size
        if (count == 0) return null
        return when (d.pageMode) {
            PageMode.SINGLE -> (d.currentPage + 1).takeIf { it < count }
            PageMode.TWO -> {
                val start = (d.currentPage / 2) * 2
                (start + 2).takeIf { it < count }
            }
            PageMode.BOOK -> {
                if (d.currentPage <= 0) 1.takeIf { it < count }
                else {
                    val start = if (d.currentPage % 2 == 1) d.currentPage else d.currentPage - 1
                    (start + 2).takeIf { it < count }
                }
            }
            PageMode.CONTINUOUS -> null
        }
    }

    fun prevUnitPage(d: DocumentState): Int? {
        if (d.pageInfos.isEmpty()) return null
        return when (d.pageMode) {
            PageMode.SINGLE -> (d.currentPage - 1).takeIf { it >= 0 }
            PageMode.TWO -> {
                val start = (d.currentPage / 2) * 2
                (start - 2).takeIf { it >= 0 }
            }
            PageMode.BOOK -> {
                if (d.currentPage <= 0) null
                else {
                    val start = if (d.currentPage % 2 == 1) d.currentPage else d.currentPage - 1
                    (start - 2).coerceAtLeast(0)
                }
            }
            PageMode.CONTINUOUS -> null
        }
    }

    fun eraseSample(page: Int, from: Pt, to: Pt) {
        val dist = sqrt((to.x - from.x) * (to.x - from.x) + (to.y - from.y) * (to.y - from.y))
        val steps = max(1, (dist / 6f).toInt())
        for (i in 0..steps) {
            val t = i.toFloat() / steps
            val x = from.x + (to.x - from.x) * t
            val y = from.y + (to.y - from.y) * t
            val ops = vm.collectEraseOps(doc, page, x, y, eraseIds)
            if (ops.isNotEmpty()) {
                eraseCollected.addAll(ops)
                eraseCount += ops.size
            }
        }
    }
    var lastErasePt by remember(doc.id) { mutableStateOf<Pt?>(null) }

    fun handleWriteDown(page: Int, pt: Pt) {
        ensureLines(page)
        val s = doc.writeSession
        val existing = hitWriteOp(page, pt)
        if (s != null && s.page == page && existing == null) {
            s.layout(context)
            val rowIdx = s.rows.indexOfFirst { r ->
                pt.y in (r.y - r.size * 1.15f)..(r.y + r.size * 0.45f)
            }
            if (rowIdx >= 0) {
                val row = s.rows[rowIdx]
                var bestCol = 0; var bestDist = Float.MAX_VALUE
                for (col in 0..row.text.length) {
                    val px = row.x + HandwritingFonts.measurePt(
                        context, s.style.fontAsset, row.text.substring(0, col), row.size, s.style.bold, s.style.italic)
                    val d = abs(px - pt.x)
                    if (d < bestDist) { bestDist = d; bestCol = col }
                }
                s.setCaret(row.start + bestCol)
                return
            }
        }
        val sessionTarget = s?.rewriteTargetId
        if (s != null && existing != null && existing.id != sessionTarget) {
            if (s.text.isNotBlank()) vm.endWriteSession(doc, commit = true) else doc.writeSession = null
            vm.beginWriteSession(doc, page, pt.x, pt.y, existingOp = existing)
            return
        }
        if (s != null) {
            if (s.text.isNotBlank()) vm.endWriteSession(doc, commit = true) else doc.writeSession = null
        }
        vm.beginWriteSession(doc, page, pt.x, pt.y, existingOp = existing)
        if (existing == null && page !in doc.linesCache) pendingTapPt = page to pt
    }

    fun pickEyedropper(page: Int, pt: Pt) {
        val wi = wordAt(page, pt)
        if (wi != null) {
            val w = wordsOnPage(page)[wi]
            val (bold, italic, mono) = com.inkpdf.android.pdf.fontFlags(w.fontName)
            val asset = HandwritingFonts.assetForFamily(com.inkpdf.android.pdf.stripSubsetPrefix(w.fontName))
                ?: vm.writingStyle.fontAsset
            vm.engine.textColorInRect(doc.id, page, w.rect) { rgb ->
                vm.updateWritingStyle {
                    it.fontAsset = asset
                    it.sizePt = w.fontSize.coerceIn(6f, 72f)
                    it.colorHex = rgbToHex(rgb)
                    it.bold = bold; it.italic = italic
                }
                vm.flash("Style copied: ${com.inkpdf.android.pdf.stripSubsetPrefix(w.fontName)} ${"%.0f".format(w.fontSize)}pt")
            }
        } else {
            vm.engine.samplePixel(doc.id, page, pt.x, pt.y) { rgb ->
                vm.updateWritingStyle { it.colorHex = rgbToHex(rgb) }
                vm.flash("Colour picked ${rgbToHex(rgb)}")
            }
        }
    }

    fun onToolDown(
        pos: Offset,
        hit: Pair<Int, Pt>?,
        setAnnotCandidate: (com.inkpdf.android.pdf.AnnotEntry?, Pt?) -> Unit,
    ) {
        val (page, pt) = hit ?: return
        dragStart = page to pt
        dragCurrent = page to pt
        if (vm.snapshotArmed) return
        when (doc.tool) {
            Tool.SELECT -> {
                val annot = hitAnnot(page, pt)
                if (annot != null) setAnnotCandidate(annot, pt)
            }
            Tool.WRITE -> handleWriteDown(page, pt)
            Tool.DRAW -> {
                strokePage = page; strokePts.clear(); strokePts.add(pt)
            }
            Tool.ERASER -> {
                eraseCollected.clear(); eraseIds.clear(); eraseCount = 0
                eraseSample(page, pt, pt)
                lastErasePt = pt
            }
            else -> Unit
        }
    }

    fun onToolMove(
        pos: Offset,
        annotCandidate: com.inkpdf.android.pdf.AnnotEntry?,
        annotStartPt: Pt?,
        onSwitchToMoveAnnot: (com.inkpdf.android.pdf.AnnotEntry) -> Unit,
    ) {
        val start = dragStart ?: return
        val pt = localPtForPage(start.first, pos) ?: screenToPage(pos)?.second ?: return
        val curPage = start.first
        dragCurrent = curPage to pt
        if (vm.snapshotArmed) return
        when (doc.tool) {
            Tool.SELECT -> {
                if (annotCandidate != null && annotStartPt != null) {
                    val dx = pt.x - annotStartPt.x; val dy = pt.y - annotStartPt.y
                    if (dx * dx + dy * dy > 9f) onSwitchToMoveAnnot(annotCandidate)
                }
            }
            Tool.DRAW -> {
                if (strokePage == curPage && strokePts.isNotEmpty()) {
                    val last = strokePts.last()
                    val d = sqrt((pt.x - last.x) * (pt.x - last.x) + (pt.y - last.y) * (pt.y - last.y))
                    if (d > 0.8f) strokePts.add(pt)
                }
            }
            Tool.ERASER -> {
                val from = lastErasePt ?: pt
                eraseSample(curPage, from, pt)
                lastErasePt = pt
            }
            else -> Unit
        }
    }

    fun onToolUp(
        upPos: Offset,
        isTap: Boolean,
        tapCount: Int,
        annotCandidate: com.inkpdf.android.pdf.AnnotEntry?,
        annotStartPt: Pt?,
    ) {
        val start = dragStart
        val cur = dragCurrent ?: start
        if (vm.snapshotArmed) {
            if (start != null && cur != null && start.first == cur.first) {
                val rect = RectPt(
                    minOf(start.second.x, cur.second.x), minOf(start.second.y, cur.second.y),
                    maxOf(start.second.x, cur.second.x), maxOf(start.second.y, cur.second.y))
                vm.engine.snapshotRegion(doc.id, start.first, rect) { bmp ->
                    if (bmp != null) {
                        vm.snapshotBitmap = bmp
                        vm.snapshotArmed = false
                    }
                }
            } else {
                vm.snapshotArmed = false
            }
            dragStart = null; dragCurrent = null
            return
        }
        when (doc.tool) {
            Tool.SELECT -> {
                val moving = movingAnnot
                if (moving != null) {
                    val d = movingAnnotDelta
                    if (abs(d.x) > 0.5f || abs(d.y) > 0.5f) vm.moveAnnot(doc, moving, d.x, d.y)
                    doc.selectedAnnotId = moving.id
                    doc.selectedWriteId = null
                } else if (annotCandidate != null && isTap && tapCount <= 1) {
                    doc.selectedAnnotId = annotCandidate.id
                    doc.selectedWriteId = null
                } else if (isTap) {
                    val h = start ?: return
                    when (tapCount) {
                        1 -> {
                            if (!followLink(h.first, h.second)) {
                                val w = hitWriteOp(h.first, h.second)
                                if (w != null) {
                                    doc.selectedWriteId = w.id; doc.selectedAnnotId = null
                                } else {
                                    doc.selection = null; doc.selectedWriteId = null; doc.selectedAnnotId = null
                                }
                            }
                        }
                        2 -> {
                            val wi = wordAt(h.first, h.second)
                            if (wi != null) {
                                val words = wordsOnPage(h.first)
                                doc.selection = SelectionState(h.first, listOf(wi), words[wi].text)
                                doc.selectedWriteId = null; doc.selectedAnnotId = null
                            }
                        }
                        else -> {
                            val wi = wordAt(h.first, h.second)
                            if (wi != null) {
                                val words = wordsOnPage(h.first)
                                val baseY = words[wi].baseline.y
                                val tol = max(2f, words[wi].fontSize * 0.6f)
                                val idx = words.indices.filter { abs(words[it].baseline.y - baseY) <= tol }
                                doc.selection = SelectionState(h.first, idx, idx.joinToString(" ") { words[it].text })
                                doc.selectedWriteId = null; doc.selectedAnnotId = null
                            }
                        }
                    }
                } else if (start != null && cur != null) {
                    val sel = selectWordsBetween(start, cur)
                    doc.selection = sel
                    if (sel != null) { doc.selectedWriteId = null; doc.selectedAnnotId = null }
                }
            }
            Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKEOUT, Tool.SQUIGGLY -> {
                val a = start; val b = cur
                if (a != null && b != null && a.first == b.first) {
                    val rect = RectPt(
                        minOf(a.second.x, b.second.x), minOf(a.second.y, b.second.y),
                        maxOf(a.second.x, b.second.x), maxOf(a.second.y, b.second.y))
                    val words = wordsOnPage(a.first)
                    val quads = words.map { it.rect }.filter { r ->
                        r.x1 >= rect.x0 && r.x0 <= rect.x1 && r.y1 >= rect.y0 && r.y0 <= rect.y1
                    }
                    if (quads.isNotEmpty()) {
                        val subtype = when (doc.tool) {
                            Tool.UNDERLINE -> "Underline"; Tool.STRIKEOUT -> "StrikeOut"
                            Tool.SQUIGGLY -> "Squiggly"; else -> "Highlight"
                        }
                        val color = hexToRgb(vm.settings.highlightColor) ?: Triple(255, 224, 40)
                        vm.pushOp(doc, annotOp(a.first, subtype, JSONObject().apply {
                            put("quads", JSONArray().apply {
                                quads.forEach { put(JSONArray(listOf(it.x0.toDouble(), it.y0.toDouble(), it.x1.toDouble(), it.y1.toDouble()))) }
                            })
                            put("color", JSONArray(listOf(color.first, color.second, color.third)))
                            put("content", "")
                        }))
                        vm.flash("$subtype added — Ctrl+Z undoes")
                    } else if (isTap) {
                        vm.flash("Drag over text to mark it")
                    }
                }
            }
            Tool.DRAW -> {
                if (strokePage >= 0 && strokePts.isNotEmpty()) {
                    val pts = if (strokePts.size == 1)
                        listOf(strokePts[0], Pt(strokePts[0].x + 0.1f, strokePts[0].y))
                    else strokePts.toList()
                    val color = hexToRgb(vm.settings.penColor) ?: Triple(20, 20, 24)
                    vm.pushOp(doc, annotOp(strokePage, "Ink", JSONObject().apply {
                        put("strokes", JSONArray().apply {
                            put(JSONArray().apply { pts.forEach { put(JSONArray(listOf(it.x.toDouble(), it.y.toDouble()))) } })
                        })
                        put("color", JSONArray(listOf(color.first, color.second, color.third)))
                        put("width", vm.settings.penWidth.toDouble())
                        put("opacity", 1.0)
                    }))
                }
                strokePts.clear(); strokePage = -1
            }
            Tool.NOTE -> {
                if (isTap) {
                    val h = start
                    if (h != null) vm.sheet = Sheet.NotePrompt(h.first, h.second.x, h.second.y)
                }
            }
            Tool.EDIT -> {
                val h = start
                if (h != null && tapCount >= 2) {
                    ensureLines(h.first)
                    if (h.first in doc.textLinesCache) openEditAt(h.first, h.second)
                    else pendingEditPt = h
                }
            }
            Tool.EYEDROPPER -> {
                if (isTap) {
                    val h = start
                    if (h != null) pickEyedropper(h.first, h.second)
                }
            }
            Tool.LINE, Tool.ARROW, Tool.RECT, Tool.ELLIPSE -> {
                val a = start; val b = cur
                if (a != null && b != null && a.first == b.first) {
                    val color = hexToRgb(vm.settings.penColor) ?: Triple(20, 20, 24)
                    val colArr = JSONArray(listOf(color.first, color.second, color.third))
                    when (doc.tool) {
                        Tool.LINE, Tool.ARROW -> vm.pushOp(doc, annotOp(a.first, "Line", JSONObject().apply {
                            put("p1", JSONArray(listOf(a.second.x.toDouble(), a.second.y.toDouble())))
                            put("p2", JSONArray(listOf(b.second.x.toDouble(), b.second.y.toDouble())))
                            put("arrow", doc.tool == Tool.ARROW)
                            put("color", colArr); put("width", vm.settings.penWidth.toDouble())
                        }))
                        Tool.RECT, Tool.ELLIPSE -> {
                            val subtype = if (doc.tool == Tool.RECT) "Rect" else "Ellipse"
                            vm.pushOp(doc, annotOp(a.first, subtype, JSONObject().apply {
                                put("rect", JSONArray(listOf(
                                    minOf(a.second.x, b.second.x).toDouble(), minOf(a.second.y, b.second.y).toDouble(),
                                    maxOf(a.second.x, b.second.x).toDouble(), maxOf(a.second.y, b.second.y).toDouble())))
                                put("color", colArr); put("width", vm.settings.penWidth.toDouble())
                            }))
                        }
                        else -> Unit
                    }
                }
            }
            Tool.FREETEXT -> {
                val a = start
                if (a != null) {
                    val b = cur ?: a
                    var rect = RectPt(
                        minOf(a.second.x, b.second.x), minOf(a.second.y, b.second.y),
                        maxOf(a.second.x, b.second.x), maxOf(a.second.y, b.second.y))
                    if (rect.width < 24f || rect.height < 16f) {
                        rect = RectPt(a.second.x, a.second.y, a.second.x + 200f, a.second.y + 52f)
                    }
                    vm.sheet = Sheet.FreeTextPrompt(a.first, rect)
                }
            }
            Tool.STAMP -> {
                if (isTap) {
                    val h = start
                    if (h != null) {
                        val kind = com.inkpdf.android.tools.STAMP_KINDS
                            .firstOrNull { it.code == vm.settings.stampKind }
                            ?: com.inkpdf.android.tools.STAMP_KINDS[0]
                        val color = hexToRgb(kind.colorHex) ?: Triple(21, 128, 61)
                        vm.pushOp(doc, annotOp(h.first, "Stamp", JSONObject().apply {
                            put("rect", JSONArray(listOf(
                                h.second.x.toDouble(), h.second.y.toDouble(),
                                (h.second.x + 130f).toDouble(), (h.second.y + 44f).toDouble())))
                            put("stamp", kind.code)
                            put("color", JSONArray(listOf(color.first, color.second, color.third)))
                            put("opacity", 1.0)
                        }))
                    }
                }
            }
            else -> Unit
        }
        dragStart = null; dragCurrent = null
        movingAnnot = null; movingAnnotDelta = Pt(0f, 0f)
    }

    fun androidx.compose.ui.graphics.drawscope.DrawScope.dashedRect(r: RectPt) {
        drawRoundRect(
            theme.accent, Offset(r.x0, r.y0), Size(max(1f, r.width), max(1f, r.height)),
            CornerRadius(4f, 4f),
            style = Stroke(
                width = 1.4f / pxPerPt,
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f / pxPerPt, 4f / pxPerPt)),
            ),
        )
    }

    fun androidx.compose.ui.graphics.drawscope.DrawScope.drawWriteSession(s: com.inkpdf.android.editor.WriteSession) {
        val style = s.style
        val colArgb = android.graphics.Color.parseColor(style.colorHex)
        val tf = HandwritingFonts.typeface(context, style.fontAsset, style.bold, false)
        drawContext.canvas.nativeCanvas.apply {
            val paint = Paint().apply {
                typeface = tf; isAntiAlias = true; color = colArgb
                if (style.italic) textSkewX = -0.22f
            }
            for (row in s.rows) {
                if (row.text.isEmpty()) continue
                val wText = HandwritingFonts.measurePt(context, style.fontAsset, row.text, row.size, style.bold, style.italic)
                if (style.highlightHex.isNotEmpty()) {
                    val hc = android.graphics.Color.parseColor(style.highlightHex)
                    paint.style = Paint.Style.FILL
                    paint.color = hc
                    paint.alpha = if (style.highlightHex.equals("#ffffff", true)) 255 else 140
                    drawRect(
                        android.graphics.RectF(
                            row.x - 2f, row.y - row.size * 0.88f,
                            row.x + wText + 2f, row.y + row.size * 0.27f),
                        paint)
                    paint.color = colArgb; paint.alpha = 255
                }
                paint.textSize = row.size
                if (style.realism) {
                    var cx = row.x
                    val rng = java.util.Random(7919L * (row.start + 1) + s.page)
                    row.text.split(Regex("(?<=\\s)|(?=\\s)")).filter { it.isNotEmpty() }.forEach { token ->
                        if (token.isBlank()) {
                            cx += HandwritingFonts.measurePt(context, style.fontAsset, token, row.size, style.bold, style.italic)
                        } else {
                            val fs = row.size * (1f + rng.nextFloat() * 0.04f - 0.02f)
                            val px = cx + (rng.nextFloat() * 0.7f - 0.35f)
                            val py = row.y + (rng.nextFloat() * 1.1f - 0.55f)
                            val saved = paint.textSize
                            paint.textSize = fs
                            drawText(token, px, py, paint)
                            paint.textSize = saved
                            cx += HandwritingFonts.measurePt(context, style.fontAsset, token, fs, style.bold, style.italic) +
                                (rng.nextFloat() * 0.5f - 0.25f)
                        }
                    }
                } else {
                    drawText(row.text, row.x, row.y, paint)
                }
                if (style.underline || style.strikeout) {
                    paint.style = Paint.Style.STROKE
                    paint.strokeWidth = max(0.75f, row.size * 0.065f)
                    paint.color = colArgb
                    if (style.underline) drawLine(row.x, row.y + row.size * 0.14f, row.x + wText, row.y + row.size * 0.14f, paint)
                    if (style.strikeout) drawLine(row.x, row.y - row.size * 0.30f, row.x + wText, row.y - row.size * 0.30f, paint)
                    paint.style = Paint.Style.FILL
                }
            }
            s.selectedBounds()?.let { (a, b) ->
                paint.color = android.graphics.Color.argb(90, 90, 169, 255)
                paint.style = Paint.Style.FILL
                for (row in s.rows) {
                    val rowStart = max(a, row.start); val rowEnd = minOf(b, row.end)
                    if (rowEnd <= rowStart) continue
                    val sub = row.text.substring(
                        (rowStart - row.start).coerceIn(0, row.text.length),
                        (rowEnd - row.start).coerceIn(0, row.text.length))
                    val x0 = row.x + HandwritingFonts.measurePt(context, style.fontAsset, row.text.substring(0, (rowStart - row.start).coerceIn(0, row.text.length)), row.size, style.bold, style.italic)
                    val wSub = HandwritingFonts.measurePt(context, style.fontAsset, sub, row.size, style.bold, style.italic)
                    drawRect(
                        android.graphics.RectF(x0, row.y - row.size * 0.88f, x0 + wSub, row.y + row.size * 0.27f),
                        paint)
                }
                paint.color = colArgb
            }
            if (blinkOn) {
                val (cx, top, bottom) = s.caretXY(context)
                paint.style = Paint.Style.STROKE
                paint.strokeWidth = max(1f, 1.3f / pxPerPt)
                paint.color = colArgb
                drawLine(cx, top, cx, bottom, paint)
                paint.style = Paint.Style.FILL
            }
        }
    }

    fun androidx.compose.ui.graphics.drawscope.DrawScope.drawPageOverlays(l: PageLayout) {
        val page = l.page
        // search hits
        for (hit in doc.searchHits) {
            if (hit.page != page) continue
            val isCurrent = hit.number - 1 == doc.searchIndex
            for (r in hit.rects) {
                drawRoundRect(
                    if (isCurrent) Color(0xFFFF8A00).copy(alpha = 0.45f) else Color(0xFFFFC400).copy(alpha = 0.38f),
                    Offset(r.x0, r.y0), Size(max(1f, r.width), max(1f, r.height)), CornerRadius(2f, 2f))
                if (isCurrent) drawRoundRect(
                    Color(0xFFFF8A00), Offset(r.x0, r.y0), Size(max(1f, r.width), max(1f, r.height)),
                    CornerRadius(2f, 2f), style = Stroke(width = 1.6f / pxPerPt))
            }
        }
        // selection
        doc.selection?.let { sel ->
            if (sel.page == page) {
                val words = wordsOnPage(page)
                for (i in sel.wordIndices) {
                    words.getOrNull(i)?.rect?.let { r ->
                        drawRoundRect(
                            Color(0xFF5AA9FF).copy(alpha = 0.35f),
                            Offset(r.x0, r.y0), Size(max(1f, r.width), max(1f, r.height)), CornerRadius(2f, 2f))
                    }
                }
            }
        }
        // debug overlay: magenta answer lines + cyan word boxes (PC F12)
        if (doc.debugLines) {
            doc.linesCache[page]?.first?.forEach { line ->
                drawLine(Color.Magenta, Offset(line.x0, line.y), Offset(line.x1, line.y),
                    strokeWidth = 1.2f / pxPerPt)
            }
            for (w in wordsOnPage(page)) {
                drawRect(Color.Cyan, Offset(w.rect.x0, w.rect.y0),
                    Size(max(1f, w.rect.width), max(1f, w.rect.height)),
                    style = Stroke(width = 0.7f / pxPerPt))
            }
        }
        // edit mask preview
        doc.editSession?.takeIf { it.page == page }?.let { s ->
            drawRect(
                parseColor(rgbToHex(s.backgroundRgb)),
                Offset(s.bbox.x0, s.bbox.y0), Size(max(1f, s.bbox.width), max(1f, s.bbox.height)))
        }
        // dashed selection boxes
        doc.selectedWriteId?.let { id ->
            vm.getWriteOp(doc, id)?.let { op ->
                if (doc.opPage(op) == page) vm.writeOpBbox(doc, op)?.let { dashedRect(it.inflated(3f)) }
            }
        }
        doc.selectedAnnotId?.let { id ->
            doc.annotEntries.firstOrNull { it.id == id && it.page == page }?.let { e ->
                dashedRect(e.rect.inflated(3f))
            }
        }
        movingAnnot?.let { e ->
            if (e.page == page) {
                dashedRect(RectPt(
                    e.rect.x0 + movingAnnotDelta.x, e.rect.y0 + movingAnnotDelta.y,
                    e.rect.x1 + movingAnnotDelta.x, e.rect.y1 + movingAnnotDelta.y))
            }
        }
        // drag previews
        val a = dragStart; val b = dragCurrent
        if (a != null && b != null && a.first == page && b.first == page) {
            val rectPt = RectPt(
                minOf(a.second.x, b.second.x), minOf(a.second.y, b.second.y),
                maxOf(a.second.x, b.second.x), maxOf(a.second.y, b.second.y))
            when {
                vm.snapshotArmed -> {
                    drawRect(theme.accent.copy(alpha = 0.18f), Offset(rectPt.x0, rectPt.y0),
                        Size(max(1f, rectPt.width), max(1f, rectPt.height)))
                    drawRect(theme.accent, Offset(rectPt.x0, rectPt.y0),
                        Size(max(1f, rectPt.width), max(1f, rectPt.height)),
                        style = Stroke(width = 1.4f / pxPerPt,
                            pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f / pxPerPt, 4f / pxPerPt))))
                }
                doc.tool == Tool.SELECT && movingAnnot == null -> {
                    drawRoundRect(Color(0xFF5AA9FF).copy(alpha = 0.22f), Offset(rectPt.x0, rectPt.y0),
                        Size(max(1f, rectPt.width), max(1f, rectPt.height)), CornerRadius(3f, 3f))
                }
                doc.tool == Tool.HIGHLIGHT || doc.tool == Tool.UNDERLINE ||
                    doc.tool == Tool.STRIKEOUT || doc.tool == Tool.SQUIGGLY ||
                    doc.tool == Tool.FREETEXT -> {
                    drawRect(theme.accent.copy(alpha = 0.16f), Offset(rectPt.x0, rectPt.y0),
                        Size(max(1f, rectPt.width), max(1f, rectPt.height)))
                    drawRect(theme.accent, Offset(rectPt.x0, rectPt.y0),
                        Size(max(1f, rectPt.width), max(1f, rectPt.height)),
                        style = Stroke(width = 1.2f / pxPerPt))
                }
                doc.tool == Tool.RECT -> {
                    drawRect(parseColor(vm.settings.penColor), Offset(rectPt.x0, rectPt.y0),
                        Size(max(1f, rectPt.width), max(1f, rectPt.height)),
                        style = Stroke(width = max(vm.settings.penWidth, 1.2f / pxPerPt)))
                }
                doc.tool == Tool.ELLIPSE -> {
                    drawOval(parseColor(vm.settings.penColor), Offset(rectPt.x0, rectPt.y0),
                        Size(max(1f, rectPt.width), max(1f, rectPt.height)),
                        style = Stroke(width = max(vm.settings.penWidth, 1.2f / pxPerPt)))
                }
                doc.tool == Tool.LINE || doc.tool == Tool.ARROW -> {
                    val col = parseColor(vm.settings.penColor)
                    val wdt = max(vm.settings.penWidth, 1.2f / pxPerPt)
                    drawLine(col, Offset(a.second.x, a.second.y), Offset(b.second.x, b.second.y), strokeWidth = wdt)
                    if (doc.tool == Tool.ARROW) {
                        val ang = kotlin.math.atan2(b.second.y - a.second.y, b.second.x - a.second.x)
                        val head = max(10f, 14f)
                        val p1 = Offset(b.second.x - head * cos(ang - 0.45f), b.second.y - head * sin(ang - 0.45f))
                        val p2 = Offset(b.second.x - head * cos(ang + 0.45f), b.second.y - head * sin(ang + 0.45f))
                        drawLine(col, p1, Offset(b.second.x, b.second.y), strokeWidth = wdt)
                        drawLine(col, p2, Offset(b.second.x, b.second.y), strokeWidth = wdt)
                    }
                }
                else -> Unit
            }
        }
        // ink stroke preview (quadratic smoothing, like the PC InkTool)
        if (strokePage == page && strokePts.isNotEmpty()) {
            val path = Path()
            path.moveTo(strokePts[0].x, strokePts[0].y)
            if (strokePts.size == 1) {
                path.lineTo(strokePts[0].x + 0.1f, strokePts[0].y)
            } else {
                for (i in 1 until strokePts.size) {
                    val p = strokePts[i]
                    if (i < strokePts.lastIndex) {
                        val n = strokePts[i + 1]
                        path.quadraticTo(p.x, p.y, (p.x + n.x) / 2f, (p.y + n.y) / 2f)
                    } else {
                        path.lineTo(p.x, p.y)
                    }
                }
            }
            drawPath(path, parseColor(vm.settings.penColor),
                style = Stroke(width = max(vm.settings.penWidth, 1.2f / pxPerPt),
                    cap = androidx.compose.ui.graphics.StrokeCap.Round, join = androidx.compose.ui.graphics.StrokeJoin.Round))
        }
        // writing preview
        doc.writeSession?.takeIf { it.page == page }?.let { drawWriteSession(it) }
    }

    Box(
        modifier
            .fillMaxSize()
            .onSizeChanged { size ->
                vpSize = size
                doc.viewportWPx = size.width
                doc.viewportHPx = size.height
            }
            .pointerInput(doc.id, doc.tool, vm.snapshotArmed) {
                awaitEachGesture {
                    var mode = GestureMode.NONE
                    var lastPos = Offset.Zero
                    var downPos = Offset.Zero
                    var downTime = 0L
                    var lastCentroid = Offset.Zero
                    var lastDist = 0f
                    var pinchInit = false
                    var externalDown = false
                    var prevCount = 0
                    val samples = mutableListOf<Pair<Offset, Long>>()
                    var erasedThisDrag = 0
                    var lastTapTime = 0L
                    var lastTapPos = Offset.Zero
                    var tapCount = 0
                    var downPagePt: Pair<Int, Pt>? = null
                    var annotCandidate: com.inkpdf.android.pdf.AnnotEntry? = null
                    var annotStartPt: Pt? = null

                    fun cancelToolPreview() {
                        strokePts.clear(); strokePage = -1
                        dragStart = null; dragCurrent = null
                        movingAnnot = null; movingAnnotDelta = Pt(0f, 0f)
                        eraseCollected.clear(); eraseIds.clear(); erasedThisDrag = 0
                    }

                    while (true) {
                        // Main pass: children (the IME/edit text fields) see
                        // events first; if they consumed the down we stand by.
                        val event = awaitPointerEvent(PointerEventPass.Main)
                        val changes = event.changes
                        val pressedChanges = changes.filter { it.pressed }
                        val count = pressedChanges.size
                        if (prevCount == 0 && count >= 1 && pressedChanges.any { it.isConsumed }) {
                            externalDown = true
                        }
                        if (externalDown) {
                            if (count == 0) { externalDown = false; prevCount = 0 }
                            continue
                        }

                        if (count >= 2) {
                            if (mode != GestureMode.PINCH) {
                                cancelToolPreview()
                                if (doc.tool == Tool.WRITE && doc.writeSession != null) {
                                    // keep the text session; just take over the gesture
                                }
                                mode = GestureMode.PINCH
                            }
                            val c = Offset(
                                pressedChanges.sumOf { it.position.x.toDouble() }.toFloat() / count,
                                pressedChanges.sumOf { it.position.y.toDouble() }.toFloat() / count,
                            )
                            val dist = if (count >= 2) {
                                val a = pressedChanges[0].position; val b = pressedChanges[1].position
                                sqrt((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y))
                            } else 0f
                            if (!pinchInit) {
                                pinchInit = true
                                lastCentroid = c; lastDist = dist
                                changes.forEach { it.consume() }
                                prevCount = count
                                continue
                            }
                            if (lastDist > 0f && dist > 0f) {
                                val ratio = dist / lastDist
                                val oldZoom = doc.zoomFactor
                                val newZoom = (oldZoom * ratio).coerceIn(0.1f, 12f)
                                val pxRatio = newZoom / oldZoom
                                offsetX = c.x - (c.x - offsetX) * pxRatio + (c.x - lastCentroid.x)
                                offsetY = c.y - (c.y - offsetY) * pxRatio + (c.y - lastCentroid.y)
                                doc.zoomFactor = newZoom
                                clampOffset()
                            } else {
                                offsetX += c.x - lastCentroid.x
                                offsetY += c.y - lastCentroid.y
                                clampOffset()
                            }
                            lastCentroid = c; lastDist = dist
                            changes.forEach { it.consume() }
                            prevCount = count
                            continue
                        }

                        if (count == 1) {
                            val change = pressedChanges.first()
                            val pos = change.position
                            if (prevCount == 0) {
                                // new gesture
                                onFocusPane()
                                downPos = pos; downTime = System.currentTimeMillis()
                                lastPos = pos; samples.clear(); samples.add(pos to downTime)
                                downPagePt = screenToPage(pos)
                                annotCandidate = null; annotStartPt = null
                                val rulerBand = doc.rulerVisible && infos.isNotEmpty() && run {
                                    val bandH = with(density) { 56.dp.toPx() }
                                    val cy = vpH * doc.rulerFraction
                                    pos.y in (cy - bandH / 2f)..(cy + bandH / 2f)
                                }
                                mode = when {
                                    vm.snapshotArmed -> GestureMode.TOOL
                                    rulerBand && doc.tool == Tool.SCROLL -> GestureMode.RULER
                                    doc.tool == Tool.SCROLL -> GestureMode.PAN
                                    doc.tool == Tool.SELECT && downPagePt == null -> GestureMode.PAN
                                    else -> GestureMode.TOOL
                                }
                                if (mode == GestureMode.TOOL) {
                                    onToolDown(pos, downPagePt,
                                        setAnnotCandidate = { e, p -> annotCandidate = e; annotStartPt = p })
                                }
                            }
                            when (mode) {
                                GestureMode.PAN -> {
                                    val delta = pos - lastPos
                                    offsetX += delta.x; offsetY += delta.y
                                    clampOffset()
                                    samples.add(pos to System.currentTimeMillis())
                                    if (samples.size > 24) samples.removeAt(0)
                                    lastPos = pos
                                    change.consume()
                                }
                                GestureMode.RULER -> {
                                    if (vpH > 0f) {
                                        doc.rulerFraction = (pos.y / vpH).coerceIn(0.05f, 0.95f)
                                    }
                                    lastPos = pos
                                    change.consume()
                                }
                                GestureMode.TOOL -> {
                                    onToolMove(pos, annotCandidate, annotStartPt,
                                        onSwitchToMoveAnnot = { e -> movingAnnot = e })
                                    if (movingAnnot != null && annotStartPt != null) {
                                        downPagePt?.let { (pg, startPt) ->
                                            screenToPage(pos)?.let { (_, cur) ->
                                                if (pg == (screenToPage(pos)?.first ?: pg)) {
                                                    movingAnnotDelta = Pt(cur.x - startPt.x, cur.y - startPt.y)
                                                }
                                            }
                                        }
                                    }
                                    lastPos = pos
                                    change.consume()
                                }
                                else -> { }
                            }
                            prevCount = 1
                            continue
                        }

                        // all released
                        if (prevCount > 0) {
                            val upPos = changes.firstOrNull { it.changedToUpIgnoreConsumed() }?.position ?: lastPos
                            val now = System.currentTimeMillis()
                            val isTap = now - downTime < 350 && (upPos - downPos).getDistance() < with(density) { 14.dp.toPx() }
                            if (mode == GestureMode.PAN || prevCount >= 2) {
                                // fling / paging snap
                                if (samples.size >= 2) {
                                    val (p0, t0) = samples.first()
                                    val (p1, t1) = samples.last()
                                    val dt = (t1 - t0).coerceAtLeast(1).toFloat()
                                    val vx = (p1.x - p0.x) / dt * 1000f
                                    val vy = (p1.y - p0.y) / dt * 1000f
                                    if (abs(vx) + abs(vy) > 350f && doc.pageMode != PageMode.CONTINUOUS) {
                                        // paging fling handled below by snap
                                    } else if (abs(vx) + abs(vy) > 350f) {
                                        viewportScope.launch {
                                            var cvx = vx; var cvy = vy
                                            var lastT = System.currentTimeMillis()
                                            while (abs(cvx) + abs(cvy) > 60f) {
                                                val t = System.currentTimeMillis()
                                                val stepDt = ((t - lastT).coerceIn(1, 32)) / 1000f
                                                lastT = t
                                                offsetX += cvx * stepDt
                                                offsetY += cvy * stepDt
                                                clampOffset()
                                                val decay = exp(-3.2f * stepDt)
                                                cvx *= decay; cvy *= decay
                                                delay(16)
                                            }
                                        }
                                    }
                                }
                                if (doc.pageMode != PageMode.CONTINUOUS && doc.tool == Tool.SCROLL) {
                                    val dxTotal = upPos.x - downPos.x
                                    val threshold = vpW * 0.16f
                                    if (dxTotal < -threshold) {
                                        val next = nextUnitPage(doc)
                                        if (next != null) vm.gotoPage(doc, next)
                                        else snapToPage(doc.currentPage)
                                    } else if (dxTotal > threshold) {
                                        val prev = prevUnitPage(doc)
                                        if (prev != null) vm.gotoPage(doc, prev)
                                        else snapToPage(doc.currentPage)
                                    } else {
                                        snapToPage(doc.currentPage)
                                    }
                                }
                            } else if (mode == GestureMode.TOOL) {
                                // tap counting first (double = word, triple = line)
                                val span = now - lastTapTime
                                val nearTap = (upPos - lastTapPos).getDistance() < with(density) { 28.dp.toPx() }
                                tapCount = if (isTap && span < 420 && nearTap) tapCount + 1 else if (isTap) 1 else 0
                                onToolUp(upPos, isTap, tapCount, annotCandidate, annotStartPt)
                                if (isTap) { lastTapTime = now; lastTapPos = upPos }
                            }
                            if (mode == GestureMode.TOOL && doc.tool == Tool.ERASER) {
                                if (eraseCollected.isNotEmpty()) {
                                    vm.pushOps(doc, eraseCollected.toList())
                                    vm.flash(
                                        if (eraseCount == 1) "Erased 1 item — Ctrl+Z undoes"
                                        else "Erased $eraseCount items — Ctrl+Z undoes"
                                    )
                                } else if (eraseCount == 0 && prevCount == 1) {
                                    vm.flash("Nothing of yours under the eraser")
                                }
                                eraseCollected.clear(); eraseIds.clear(); eraseCount = 0
                            }
                        }
                        mode = GestureMode.NONE
                        prevCount = 0
                        lastDist = 0f
                        pinchInit = false
                    }
                }
            }
    ) {
        // gestures are handled in pointerInput above; canvas only draws
        val canvasColor = theme.canvas
        Canvas(Modifier.fillMaxSize()) {
            drawRect(canvasColor)
            val vpSizePx = size
            for (l in layouts) {
                val ro = originPx(l)
                val rSize = Size(l.w * pxPerPt, l.h * pxPerPt)
                val rect = Rect(ro, rSize)
                if (!rect.overlaps(Rect(Offset(-80f, -80f), Size(vpSizePx.width + 160f, vpSizePx.height + 160f)))) continue
                val center = Offset(ro.x + rSize.width / 2f, ro.y + rSize.height / 2f)
                val uSize = Size(l.info.displayW * pxPerPt, l.info.displayH * pxPerPt)
                val uOrigin = Offset(center.x - uSize.width / 2f, center.y - uSize.height / 2f)
                // best bitmap: exact bucket else nearest bucket for this page/version
                val exactKey = BitmapKey(doc.id, l.page, bucket, doc.opsVersion, rot)
                var bmp = bitmaps[exactKey]?.takeIf { !it.isRecycled }
                if (bmp == null) {
                    bmp = bitmaps.entries.filter {
                        it.key.docId == doc.id && it.key.page == l.page && it.key.version == doc.opsVersion &&
                            !(it.value.isRecycled)
                    }.minByOrNull { abs(it.key.bucket - bucket) }?.value
                }
                withTransform({
                    translate(center.x, center.y)
                    rotate(rot * 90f)
                    translate(-center.x, -center.y)
                    translate(uOrigin.x, uOrigin.y)
                    scale(pxPerPt, pxPerPt)
                }) {
                    if (bmp != null) {
                        drawImage(
                            bmp.asImageBitmap(),
                            dstOffset = androidx.compose.ui.unit.IntOffset.Zero,
                            dstSize = androidx.compose.ui.unit.IntSize(
                                max(1, l.info.displayW.toInt()), max(1, l.info.displayH.toInt())),
                        )
                    } else {
                        drawRect(theme.pagePlaceholder, Offset.Zero, Size(l.info.displayW, l.info.displayH))
                    }
                    drawRect(theme.border.copy(alpha = 0.5f), Offset.Zero, Size(l.info.displayW, l.info.displayH),
                        style = Stroke(width = 1f / pxPerPt))
                    drawPageOverlays(l)
                }
            }
            // reading ruler (screen space)
            if (doc.rulerVisible) {
                val bandH = with(density) { 56.dp.toPx() }
                val cy = vpSizePx.height * doc.rulerFraction
                val dim = Color.Black.copy(alpha = 0.32f)
                drawRect(dim, Offset(0f, 0f), Size(vpSizePx.width, (cy - bandH / 2f).coerceAtLeast(0f)))
                drawRect(dim, Offset(0f, cy + bandH / 2f), Size(vpSizePx.width, vpSizePx.height))
                drawLine(theme.accent, Offset(0f, cy - bandH / 2f), Offset(vpSizePx.width, cy - bandH / 2f), strokeWidth = 2f)
                drawLine(theme.accent, Offset(0f, cy + bandH / 2f), Offset(vpSizePx.width, cy + bandH / 2f), strokeWidth = 2f)
            }
        }

        // keyboard-proxy field for Direct-Write (invisible; page draws the text)
        val ws = doc.writeSession
        if (ws != null) {
            val caretScreen = ws.caretXY(context).let { (cx, top, _) ->
                pagePtToScreen(ws.page, Pt(cx, top))
            }
            if (caretScreen != null) {
                val focusRequester = remember(ws) { FocusRequester() }
                LaunchedEffect(ws) { focusRequester.requestFocus() }
                var proxy by remember(ws) {
                    mutableStateOf(TextFieldValue(ws.text, TextRange(ws.caret.coerceAtMost(ws.text.length))))
                }
                BasicTextField(
                    value = proxy,
                    onValueChange = { newValue ->
                        if (newValue.text != ws.text) {
                            // diff against the model text (IME edits land here)
                            var prefix = 0
                            val maxPrefix = min(newValue.text.length, ws.text.length)
                            while (prefix < maxPrefix && newValue.text[prefix] == ws.text[prefix]) prefix++
                            var suffix = 0
                            while (suffix < (newValue.text.length - prefix) &&
                                suffix < (ws.text.length - prefix) &&
                                newValue.text[newValue.text.length - 1 - suffix] == ws.text[ws.text.length - 1 - suffix]
                            ) suffix++
                            val from = prefix
                            val to = ws.text.length - suffix
                            val inserted = newValue.text.substring(prefix, newValue.text.length - suffix)
                            ws.applyImeDiff(context, from, to, inserted)
                        }
                        proxy = TextFieldValue(
                            ws.text,
                            TextRange(ws.caret.coerceIn(0, ws.text.length)),
                            composition = newValue.composition,
                        )
                    },
                    textStyle = TextStyle(fontSize = 1.sp, color = Color.Transparent),
                    modifier = Modifier
                        .offset { IntOffset(caretScreen.x.toInt(), caretScreen.y.toInt()) }
                        .size(4.dp)
                        .alpha(0f)
                        .focusRequester(focusRequester),
                )
            }
        }

        // visible field for style-matched text editing
        val es = doc.editSession
        if (es != null) {
            val s = es
            val origin = pagePtToScreen(s.page, Pt(s.bbox.x0, s.bbox.y0))
            val focusRequesterE = remember(s) { FocusRequester() }
            LaunchedEffect(s) { focusRequesterE.requestFocus() }
            if (origin != null) {
                val wPt = max(24f, s.bbox.width)
                val hPt = max(20f, s.bbox.height)
                val fontFamily = when {
                    s.mono -> FontFamily.Monospace
                    s.serif -> FontFamily.Serif
                    else -> FontFamily.SansSerif
                }
                BasicTextField(
                    value = s.text,
                    onValueChange = { s.text = it },
                    textStyle = TextStyle(
                        fontSize = with(density) { (s.size * pxPerPt).toSp() },
                        fontFamily = fontFamily,
                        fontWeight = if (s.bold) FontWeight.Bold else FontWeight.Normal,
                        fontStyle = if (s.italic) FontStyle.Italic else FontStyle.Normal,
                        color = parseColor(s.colorHex),
                        lineHeight = with(density) { (s.size * pxPerPt * 1.15f).toSp() },
                    ),
                    singleLine = false,
                    modifier = Modifier
                        .offset {
                            IntOffset(
                                origin.x.toInt(),
                                (origin.y - (s.size * 0.15f * pxPerPt)).toInt(),
                            )
                        }
                        .size(
                            width = with(density) { (wPt * pxPerPt).toDp() },
                            height = with(density) { (hPt * pxPerPt).toDp() },
                        )
                        .focusRequester(focusRequesterE),
                )
            }
        }
    }

    // functions used from the gesture block (declared as locals via remember captures)
    // NOTE: tool handlers are implemented as local functions on DocumentState extensions below
    // through the ToolHandlers holder to keep this composable readable.

    LaunchedEffect(Unit) { /* placeholder to keep scroll imports referenced */ }
}
