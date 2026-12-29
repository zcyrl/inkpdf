package com.inkpdf.android

import android.annotation.SuppressLint
import android.content.Context
import android.content.res.Configuration
import android.graphics.Canvas
import android.graphics.Paint
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.VelocityTracker
import android.view.View
import android.view.ViewConfiguration
import android.view.inputmethod.EditorInfo
import android.widget.OverScroller
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt
import org.json.JSONObject

/** Tools for which a finger drag is the input. With all others it scrolls. */
private val DRAG_TOOLS = setOf("highlight", "underline", "strikeout", "squiggly", "draw", "eraser",
    "line", "arrow", "rect", "ellipse", "snapshot")

/**
 * The page area: scrolling, pinching, pictures of the pages, and fingers.
 *
 * With ``reading`` it only shows a document (the lower half of a split
 * screen); the tools and the engine's idea of the current page stay with the
 * other view.
 */
@SuppressLint("ViewConstructor")
class DocView(context: Context, private val app: InkApp, private val reading: Boolean) : View(context) {
    private var density = resources.displayMetrics.density
    private val gap get() = 12 * density
    private val margin get() = 8 * density
    private var painter = PagePainter(density, app.typefaces)
    private val shade = Paint().apply { color = 0x78000000 }
    val typing = Typing(this, app.link).also { it.shortcut = ::shortcut }

    private var doc: Doc? = null
    private var scene = Scene(emptyList(), 0f, 0f, 0)
    private var insetTop = 0f
    private var insetBottom = 0f
    private val scroller = OverScroller(context)
    private var lastCaret: JSONObject? = null
    private var rulerY = -1f

    init {
        isFocusable = true
        isFocusableInTouchMode = true
        defaultFocusHighlightEnabled = false
    }

    // -- document ---------------------------------------------------------
    fun show(next: Doc?) {
        if (doc === next) return
        doc?.let { if (it.view === this) it.view = null }
        doc = next
        scroller.forceFinished(true)
        if (next == null) {
            invalidate()
            return
        }
        next.view = this
        relayout()
        catchUp()
        cameraMoved()
    }

    /** Carries out what arrived before this view was there and had a size. */
    private fun catchUp() {
        val doc = doc ?: return
        if (width == 0 || height == 0) return
        doc.waiting.toList().also { doc.waiting.clear() }.forEach(::perform)
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (!reading) app.writer = typing
    }

    override fun onDetachedFromWindow() {
        super.onDetachedFromWindow()
        if (app.writer === typing) app.writer = null
        doc?.let { if (it.view === this) it.view = null }
        doc = null
        removeCallbacks(reportCamera)
        removeCallbacks(requestPages)
        removeCallbacks(longPress)
    }

    fun setInsets(top: Float, bottom: Float) {
        if (abs(top - insetTop) < 0.5f && abs(bottom - insetBottom) < 0.5f) return
        val doc = doc
        val atTop = doc != null && doc.scrollY <= -insetTop + 1
        insetTop = top
        insetBottom = bottom
        if (doc == null || width == 0) return
        if (doc.fit == "page") refit() else {
            if (atTop) doc.scrollY = -top
            bound()
        }
        // The keyboard just came up: keep the line being written in view.
        if (typing.active) lastCaret?.let { follow(it) }
        cameraMoved()
    }

    override fun onSizeChanged(width: Int, height: Int, oldWidth: Int, oldHeight: Int) {
        super.onSizeChanged(width, height, oldWidth, oldHeight)
        if (doc?.fit != null) refit() else bound()
        catchUp()
        cameraMoved()
    }

    /** "Display size" in Android's settings, or a fold opening to another screen. */
    override fun onConfigurationChanged(next: Configuration) {
        super.onConfigurationChanged(next)
        val now = resources.displayMetrics.density
        if (now == density) return
        density = now
        painter = PagePainter(now, app.typefaces)
        if (doc?.fit != null) refit() else relayout()
        cameraMoved()
    }

    /** What the engine asks of the view; see ``MobileView`` in parts.py. */
    fun perform(event: JSONObject) {
        val doc = doc ?: return
        if (width == 0 || height == 0) {
            doc.waiting.add(event)      // scrolling to a place needs a size
            return
        }
        when (event.getString("do")) {
            "pages" -> if (event.getBoolean("fresh")) {
                doc.current = event.optInt("keep")
                if (doc.fit != null) refit() else relayout()
                goTo(doc.current)
            }
            "go" -> goTo(event.getInt("page"))
            "show" -> showRect(event)
            "follow" -> {
                lastCaret = event
                follow(event)
            }
            "fit" -> {
                doc.fit = event.getString("mode")
                refit()
            }
            "zoom" -> {
                zoomTo(event.getDouble("zoom").toFloat(), width / 2f, middle())
                // A reopened document only remembers a number. If that is the page
                // width, it has to stay the width when the phone is turned.
                doc.fit = "width"
                if (!sameScale(fitted(doc), doc.zoom)) doc.fit = null
            }
            "mode" -> anchored(width / 2f, middle()) {
                doc.mode = event.getString("mode")
                if (doc.fit != null) doc.zoom = fitted(doc)
            }
            "rotate" -> anchored(width / 2f, middle()) {
                doc.rotation = event.getInt("degrees")
                if (doc.fit != null) doc.zoom = fitted(doc)
            }
            "keyboard" -> if (!reading) {
                if (event.getBoolean("shown")) typing.show() else {
                    lastCaret = null
                    typing.hide()
                }
            }
        }
        cameraMoved()
    }

    // -- camera -----------------------------------------------------------
    private fun scale(doc: Doc) = doc.zoom * density

    private fun middle() = insetTop + (height - insetTop - insetBottom) / 2

    private fun relayout() {
        val doc = doc ?: return
        scene = arrange(doc.sizes, doc.mode, doc.current, scale(doc), gap, margin, doc.rotation)
        bound()
    }

    private fun bound() {
        val doc = doc ?: return
        doc.scrollX = boundScroll(doc.scrollX, scene.width, width.toFloat(), 0f, 0f)
        doc.scrollY = boundScroll(doc.scrollY, scene.height, height.toFloat(), insetTop, insetBottom)
    }

    private fun fitted(doc: Doc): Float {
        val page = doc.sizes.getOrNull(doc.current) ?: return doc.zoom
        return fitZoom(page, doc.mode, doc.fit ?: "width", doc.rotation, density, width.toFloat(),
            height - insetTop - insetBottom, gap, margin)
    }

    private fun refit() {
        val doc = doc ?: return
        if (width == 0) return
        anchored(width / 2f, insetTop) { doc.zoom = fitted(doc) }
    }

    /** Changes the layout while the page point under ``x, y`` stays there. */
    private fun anchored(x: Float, y: Float, change: () -> Unit) {
        val doc = doc ?: return
        val before = scene.toStrip(x + doc.scrollX, y + doc.scrollY)
        val page = scene.nearest(before[0], before[1])
        val box = scene.boxes.getOrNull(page)
        val old = box?.let { it.width / doc.sizes[page][0] } ?: 1f
        change()
        if (doc.mode == "single" && page >= 0) doc.current = page
        relayout()
        val now = scene.boxes.getOrNull(page) ?: return
        if (box != null) {
            val factor = scale(doc) / old
            val place = scene.toView(now.x + (before[0] - box.x) * factor, now.y + (before[1] - box.y) * factor)
            doc.scrollX = place[0] - x
            doc.scrollY = place[1] - y
            bound()
        }
    }

    private fun zoomTo(zoom: Float, x: Float, y: Float) {
        val doc = doc ?: return
        val next = zoom.coerceIn(MIN_ZOOM, MAX_ZOOM)
        doc.fit = null
        if (abs(next - doc.zoom) < 1e-5f) return
        anchored(x, y) { doc.zoom = next }
        cameraMoved()
    }

    fun zoomBy(factor: Float) = zoomTo((doc?.zoom ?: 1f) * factor, width / 2f, middle())

    fun jump(page: Int) {
        goTo(page)
        cameraMoved()
    }

    private fun goTo(page: Int) {
        val doc = doc ?: return
        if (page !in doc.sizes.indices) return
        scroller.forceFinished(true)
        doc.current = page
        if (doc.mode == "single") relayout()
        val box = scene.boxes[page] ?: return
        val view = scene.rectToView(box.x, box.y, box.right, box.bottom)
        doc.scrollY = view[1] - margin - insetTop
        if (scene.width <= width || view[0] < doc.scrollX || view[0] > doc.scrollX + width) {
            doc.scrollX = view[0] - margin
        }
        bound()
    }

    private fun rectOnView(event: JSONObject): FloatArray? {
        val doc = doc ?: return null
        val page = event.getInt("page")
        val box = scene.boxes.getOrNull(page) ?: return null
        val rect = event.getJSONArray("rect").floats()
        val s = scale(doc)
        return scene.rectToView(box.x + rect[0] * s, box.y + rect[1] * s, box.x + rect[2] * s, box.y + rect[3] * s)
    }

    private fun showRect(event: JSONObject) {
        val doc = doc ?: return
        if (doc.mode == "single" && doc.current != event.getInt("page")) {
            doc.current = event.getInt("page")
            relayout()
        }
        val rect = rectOnView(event) ?: return
        scroller.forceFinished(true)
        doc.current = event.getInt("page")
        doc.scrollX = (rect[0] + rect[2]) / 2 - width / 2f
        doc.scrollY = (rect[1] + rect[3]) / 2 - insetTop - max(40f, height - insetTop - insetBottom) * 0.42f
        bound()
    }

    /** Scrolls just far enough to show the caret. */
    private fun follow(event: JSONObject) {
        val doc = doc ?: return
        val rect = rectOnView(event) ?: return
        val room = 28 * density
        fun shift(low: Float, high: Float, from: Float, to: Float) =
            if (high > to) high - to else if (low < from) low - from else 0f
        doc.scrollX += shift(rect[0], rect[2], doc.scrollX + room, doc.scrollX + width - room)
        doc.scrollY += shift(rect[1], rect[3], doc.scrollY + insetTop + room,
            doc.scrollY + height - insetBottom - room)
        bound()
    }

    override fun computeScroll() {
        val doc = doc ?: return
        if (scroller.computeScrollOffset()) {
            doc.scrollX = scroller.currX.toFloat()
            doc.scrollY = scroller.currY.toFloat()
            bound()
            cameraMoved()
        }
    }

    private fun visible(): List<Int> {
        val doc = doc ?: return emptyList()
        return scene.boxes.indices.filter { index ->
            val box = scene.boxes[index] ?: return@filter false
            val rect = scene.rectToView(box.x, box.y, box.right, box.bottom)
            rect[0] < doc.scrollX + width && rect[2] > doc.scrollX &&
                rect[1] < doc.scrollY + height && rect[3] > doc.scrollY
        }
    }

    private fun cameraMoved() {
        invalidate()
        val doc = doc ?: return
        if (doc.sizes.isEmpty() || width == 0) return
        val centre = scene.toStrip(doc.scrollX + width / 2f, doc.scrollY + middle())
        if (doc.mode != "single") doc.current = scene.nearest(centre[0], centre[1]).coerceAtLeast(0)
        if (!reported) {
            reported = true
            postDelayed(reportCamera, 80)
        }
        removeCallbacks(requestPages)
        // Pictures are asked for once a pinch rests, but at once while scrolling.
        if (pinching) postDelayed(requestPages, 150) else post(requestPages)
    }

    private var reported = false
    private val reportCamera = Runnable {
        reported = false
        val doc = doc ?: return@Runnable
        if (!reading) app.link.send("moved", "doc" to doc.id, "page" to doc.current, "zoom" to doc.zoom,
            "fit" to doc.fit, "visible" to visible())
        app.pageShown(doc)
    }

    // -- pictures ---------------------------------------------------------
    private val requestPages = Runnable { request() }

    private fun request() {
        val doc = doc ?: return
        if (doc.sizes.isEmpty() || width == 0) return
        if (!scroller.isFinished && abs(scroller.currVelocity) > 6000 * density / 2) {
            postDelayed(requestPages, 60)       // flying past: not worth a picture
            return
        }
        val seen = visible()
        if (seen.isEmpty()) return
        val near = (max(0, seen.first() - 1)..min(doc.pages.lastIndex, seen.last() + 1)).toList()
        for (index in near.sortedBy { it !in seen }) {
            val page = doc.pages[index]
            val full = scale(doc)
            val pixels = page.width * page.height * full * full
            val deep = pixels > WHOLE_PAGE_PIXELS
            val base = if (deep) min(full, sqrt(BACKDROP_PIXELS / (page.width * page.height))) else full
            if (!app.awaited(page.imageToken) && (page.image == null || page.imageVersion != page.version
                    || !sameScale(page.imageScale, base))) {
                page.imageToken = app.askPicture(doc, index, base, null, index in seen)
            }
            if (!deep) {
                page.tile = null
                page.tileClip = null
            } else if (index in seen && !app.awaited(page.tileToken)) {
                val need = clip(doc, index, 0f) ?: continue
                val have = page.tileClip
                if (page.tile == null || have == null || page.tileVersion != page.version
                    || !sameScale(page.tileScale, full) || have[0] > need[0] + 1 || have[1] > need[1] + 1
                    || have[2] < need[2] - 1 || have[3] < need[3] - 1) {
                    page.tileToken = app.askPicture(doc, index, full, clip(doc, index, 0.12f), true)
                }
            }
        }
        // Let go of the pages furthest away once the budget is used up.
        val budget = min(app.settings.optInt("cache_mb", 512), 256) * 1024L * 1024L
        var used = doc.pages.sumOf { it.bytes }
        if (used > budget) {
            for (index in doc.pages.indices.sortedByDescending { abs(it - doc.current) }) {
                if (used <= budget || index in near) break
                used -= doc.pages[index].bytes
                doc.pages[index].forget()
            }
        }
    }

    /** The visible part of a page in points, a little larger if ``extra``. */
    private fun clip(doc: Doc, index: Int, extra: Float): FloatArray? {
        val box = scene.boxes[index] ?: return null
        val a = scene.toStrip(doc.scrollX, doc.scrollY)
        val b = scene.toStrip(doc.scrollX + width, doc.scrollY + height)
        val s = scale(doc)
        val x0 = (min(a[0], b[0]) - box.x) / s
        val y0 = (min(a[1], b[1]) - box.y) / s
        val x1 = (max(a[0], b[0]) - box.x) / s
        val y1 = (max(a[1], b[1]) - box.y) / s
        val padX = (x1 - x0) * extra
        val padY = (y1 - y0) * extra
        val page = doc.pages[index]
        val out = floatArrayOf(max(0f, floor(x0 - padX)), max(0f, floor(y0 - padY)),
            min(page.width, ceil(x1 + padX)), min(page.height, ceil(y1 + padY)))
        return out.takeIf { it[2] - it[0] >= 2 && it[3] - it[1] >= 2 }
    }

    /** Called by the app when a picture arrived, or was skipped by the engine. */
    fun pictureChanged(retry: Boolean) {
        invalidate()
        removeCallbacks(requestPages)
        postDelayed(requestPages, if (retry) 120 else 0)
    }

    override fun onDraw(canvas: Canvas) {
        val doc = doc ?: return
        val s = scale(doc)
        canvas.save()
        canvas.translate(-doc.scrollX, -doc.scrollY)
        when (scene.rotation) {
            90 -> canvas.translate(scene.stripHeight, 0f)
            180 -> canvas.translate(scene.stripWidth, scene.stripHeight)
            270 -> canvas.translate(0f, scene.stripWidth)
        }
        canvas.rotate(scene.rotation.toFloat())
        for (index in visible()) {
            val box = scene.boxes[index] ?: continue
            canvas.save()
            canvas.translate(box.x, box.y)
            painter.shadow(canvas, box.width, box.height)
            canvas.clipRect(-6 * density, -6 * density, box.width + 6 * density, box.height + 6 * density)
            painter.page(canvas, doc.pages[index], s, app.paper)
            canvas.restore()
        }
        canvas.restore()
        if (!reading && app.settings.optBoolean("reading_ruler")) {
            val y = if (rulerY < 0) middle() else rulerY
            val band = 34 * density
            canvas.drawRect(0f, 0f, width.toFloat(), max(0f, y - band), shade)
            canvas.drawRect(0f, y + band, width.toFloat(), height.toFloat(), shade)
        }
    }

    // -- fingers ----------------------------------------------------------
    private enum class Role { NONE, PENDING, TOOL, SCROLL, PINCH, HELD }

    private var role = Role.NONE
    private val pinching get() = role == Role.PINCH
    private val slop = ViewConfiguration.get(context).scaledTouchSlop.toFloat()
    private var downX = 0f
    private var downY = 0f
    private var lastX = 0f
    private var lastY = 0f
    private var span = 0f
    private var movedFar = false
    /** The engine was told about this finger and waits for "up". */
    private var pressed = false
    private var pulled = 0f
    private var tapTime = 0L
    private var tapX = 0f
    private var tapY = 0f
    private var stylusSeen = false
    private var velocity: VelocityTracker? = null

    private class Spot(val page: Int?, val x: Float, val y: Float)

    private fun spot(x: Float, y: Float): Spot {
        val doc = doc ?: return Spot(null, 0f, 0f)
        val at = scene.toStrip(x + doc.scrollX, y + doc.scrollY)
        val page = scene.pageAt(at[0], at[1])
        val box = scene.boxes.getOrNull(page) ?: return Spot(null, 0f, 0f)
        return Spot(page, (at[0] - box.x) / scale(doc), (at[1] - box.y) / scale(doc))
    }

    private fun pointer(phase: String, x: Float, y: Float, tap: Boolean = false, held: Boolean = false) {
        val at = spot(x, y)
        app.link.send("pointer", "phase" to phase, "page" to at.page, "x" to at.x, "y" to at.y, "tap" to tap,
            "held" to held)
    }

    private fun press(phase: String, x: Float, y: Float, held: Boolean = false) {
        pressed = true
        pointer(phase, x, y, held = held)
    }

    private fun lift(x: Float, y: Float) {
        if (pressed) pointer("up", x, y)
        pressed = false
    }

    /** Would a drag from here move or select something instead of scrolling? */
    private fun grabs(x: Float, y: Float): Boolean {
        val at = spot(x, y)
        val page = at.page?.let { doc?.page(it) } ?: return false
        val slack = 10 * density / scale(doc!!)
        return if (typing.active) page.onWriting(at.x, at.y, slack)
               else app.tool == "select" && page.onWriteBox(at.x, at.y, slack)
    }

    private val longPress = Runnable {
        if (role != Role.PENDING || reading) return@Runnable
        performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
        role = Role.HELD
        movedFar = false
        // Holding picks a word where words can be picked; elsewhere it only
        // opens the menu, and must not start an answer or a mark.
        val word = typing.active && grabs(downX, downY)
        if (word) press("double", downX, downY) else if (app.tool == "select") press("down", downX, downY, held = true)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(event: MotionEvent): Boolean {
        val doc = doc ?: return false
        if (doc.sizes.isEmpty()) return true
        val x = event.x
        val y = event.y
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                scroller.forceFinished(true)
                velocity = VelocityTracker.obtain().also { it.addMovement(event) }
                downX = x; downY = y; lastX = x; lastY = y
                pulled = 0f
                role = Role.PENDING
                if (event.getToolType(0) == MotionEvent.TOOL_TYPE_STYLUS) stylusSeen = true
                postDelayed(longPress, ViewConfiguration.getLongPressTimeout().toLong())
                if (rulerY != y) {
                    rulerY = y
                    if (app.settings.optBoolean("reading_ruler")) invalidate()
                }
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                removeCallbacks(longPress)
                // A second finger always scrolls and zooms. What the first one
                // drew just before was the start of the pinch, not a mark.
                if (pressed && role == Role.TOOL && app.tool in DRAG_TOOLS && event.eventTime - event.downTime < 400) {
                    pressed = false
                    pointer("cancel", lastX, lastY)
                } else lift(lastX, lastY)
                role = Role.PINCH
                startPinch(event, -1)
            }
            MotionEvent.ACTION_MOVE -> {
                velocity?.addMovement(event)
                move(event, x, y)
            }
            MotionEvent.ACTION_POINTER_UP -> {
                if (event.pointerCount > 2) startPinch(event, event.actionIndex) else {
                    val rest = 1 - event.actionIndex
                    lastX = event.getX(rest); lastY = event.getY(rest)
                    role = Role.SCROLL
                    velocity?.clear()
                    cameraMoved()
                }
            }
            MotionEvent.ACTION_UP -> {
                removeCallbacks(longPress)
                release(event, x, y)
                finish()
            }
            MotionEvent.ACTION_CANCEL -> {
                removeCallbacks(longPress)
                lift(lastX, lastY)
                finish()
            }
        }
        return true
    }

    private fun finish() {
        role = Role.NONE
        velocity?.recycle()
        velocity = null
        cameraMoved()
    }

    private fun startPinch(event: MotionEvent, without: Int) {
        val fingers = (0 until event.pointerCount).filter { it != without }
        lastX = fingers.map(event::getX).average().toFloat()
        lastY = fingers.map(event::getY).average().toFloat()
        span = hypot(event.getX(fingers[0]) - event.getX(fingers[1]), event.getY(fingers[0]) - event.getY(fingers[1]))
    }

    private fun move(event: MotionEvent, x: Float, y: Float) {
        val doc = doc ?: return
        when (role) {
            Role.PENDING -> {
                val draws = !reading && app.tool in DRAG_TOOLS
                if (hypot(x - downX, y - downY) < (if (draws) slop / 2 else slop)) return
                removeCallbacks(longPress)
                // Once a pen was used, fingers only move the paper.
                val palm = stylusSeen && event.getToolType(0) != MotionEvent.TOOL_TYPE_STYLUS
                if (!reading && ((draws && !palm) || grabs(downX, downY))) {
                    role = Role.TOOL
                    press("down", downX, downY)
                    drag(event)
                } else {
                    role = Role.SCROLL
                    parent?.requestDisallowInterceptTouchEvent(true)
                    lastX = x; lastY = y
                }
            }
            Role.TOOL -> drag(event)
            Role.HELD -> {
                if (!movedFar && hypot(x - downX, y - downY) < slop) return
                movedFar = true
                if (pressed) drag(event)
            }
            Role.SCROLL -> {
                scrollBy(doc, lastX - x, lastY - y)
                lastX = x; lastY = y
            }
            Role.PINCH -> {
                if (event.pointerCount < 2) return
                val oldX = lastX
                val oldY = lastY
                val oldSpan = span
                startPinch(event, -1)
                scrollBy(doc, oldX - lastX, oldY - lastY)
                if (oldSpan > 24 * density && span > 24 * density) {
                    val factor = (span / oldSpan).coerceIn(0.5f, 2f)
                    if (abs(factor - 1) > 0.001f) zoomTo(doc.zoom * factor, lastX, lastY)
                }
            }
            Role.NONE -> {}
        }
    }

    /** Every point the screen measured, so quick strokes stay round. */
    private fun drag(event: MotionEvent) {
        for (i in 0 until event.historySize) pointer("move", event.getHistoricalX(0, i), event.getHistoricalY(0, i))
        pointer("move", event.x, event.y)
        lastX = event.x
        lastY = event.y
    }

    private fun scrollBy(doc: Doc, dx: Float, dy: Float) {
        doc.scrollX += dx
        doc.scrollY += dy
        val wanted = doc.scrollY
        bound()
        pulled += wanted - doc.scrollY
        cameraMoved()
    }

    private fun release(event: MotionEvent, x: Float, y: Float) {
        val doc = doc ?: return
        when (role) {
            Role.PENDING -> if (reading) performClick() else tap(event, x, y)
            Role.TOOL -> lift(x, y)
            Role.HELD -> {
                lift(x, y)
                if (!movedFar) pointer("menu", x, y)
            }
            Role.SCROLL -> {
                val speed = velocity ?: return
                speed.addMovement(event)
                speed.computeCurrentVelocity(1000, ViewConfiguration.get(context).scaledMaximumFlingVelocity.toFloat())
                val vx = -speed.xVelocity
                val vy = -speed.yVelocity
                if (doc.mode == "single" && turnPage(doc, x, vx)) return
                if (hypot(vx, vy) > ViewConfiguration.get(context).scaledMinimumFlingVelocity) {
                    val wide = scene.width > width
                    scroller.fling(doc.scrollX.toInt(), doc.scrollY.toInt(), if (wide) vx.toInt() else 0, vy.toInt(),
                        if (wide) 0 else doc.scrollX.toInt(), if (wide) (scene.width - width).toInt() else doc.scrollX.toInt(),
                        -insetTop.toInt(), max(-insetTop, scene.height + insetBottom - height).toInt())
                }
            }
            else -> {}
        }
    }

    /** One page at a time: pulling past an edge or swiping sideways turns it. */
    private fun turnPage(doc: Doc, x: Float, speed: Float): Boolean {
        val reach = 64 * density
        val sideways = scene.width <= width && abs(x - downX) > reach && abs(speed) > 300 * density
        val step = when {
            sideways -> if (x < downX) 1 else -1
            pulled > reach -> 1
            pulled < -reach -> -1
            else -> return false
        }
        if (doc.current + step !in doc.sizes.indices) return false
        goTo(doc.current + step)
        cameraMoved()
        return true
    }

    private fun tap(event: MotionEvent, x: Float, y: Float) {
        performClick()
        requestFocus()
        if (app.tapped(x / width)) return
        val twice = event.eventTime - tapTime < ViewConfiguration.getDoubleTapTimeout()
            && hypot(x - tapX, y - tapY) < 24 * density
        if (!twice) {
            tapTime = event.eventTime
            tapX = x
            tapY = y
            pointer("down", x, y)
            pointer("up", x, y, tap = true)
            if (typing.active) typing.show()
            return
        }
        tapTime = 0
        val doc = doc ?: return
        if (app.tool == "scroll") {
            // Reading: twice is closer, twice again is back.
            if (doc.fit == null) {
                doc.fit = "width"
                anchored(x, y) { doc.zoom = fitted(doc) }
                cameraMoved()
            } else zoomTo(doc.zoom * 2, x, y)
        } else {
            pointer("double", x, y)
            pointer("up", x, y)
        }
    }

    override fun performClick(): Boolean = super.performClick()

    override fun onGenericMotionEvent(event: MotionEvent): Boolean {
        val doc = doc
        if (doc == null || event.actionMasked != MotionEvent.ACTION_SCROLL) return super.onGenericMotionEvent(event)
        val turn = event.getAxisValue(MotionEvent.AXIS_VSCROLL)
        if (event.metaState and KeyEvent.META_CTRL_ON != 0) {
            zoomTo(doc.zoom * (if (turn > 0) 1.15f else 1 / 1.15f), event.x, event.y)
        } else {
            scrollBy(doc, 0f, -turn * 64 * density)
        }
        return true
    }

    // -- keyboards --------------------------------------------------------
    override fun onCheckIsTextEditor() = !reading && typing.active

    override fun onCreateInputConnection(info: EditorInfo) =
        if (!reading && typing.active) typing.connect(info) else null

    private fun shortcut(letter: String) {
        app.link.send("key", "key" to letter, "modifiers" to 2,
            "clipboard" to if (letter == "V") app.clipboardText() else null)
    }

    override fun onKeyDown(code: Int, event: KeyEvent): Boolean {
        if (reading || doc == null || event.isSystem) return super.onKeyDown(code, event)
        val control = event.isCtrlPressed
        val modifiers = (if (event.isShiftPressed) 1 else 0) or (if (control) 2 else 0) or
            (if (event.isAltPressed) 4 else 0)
        if (typing.active && !control && !event.isAltPressed) {
            when (code) {
                KeyEvent.KEYCODE_DEL -> { typing.erase(); return true }
                KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> { typing.type("\n"); return true }
            }
            val char = event.unicodeChar
            if (char and android.view.KeyCharacterMap.COMBINING_ACCENT == 0 && char >= 32) {
                typing.type(String(Character.toChars(char)))
                return true
            }
        }
        // App shortcuts first, unless the letters belong to the open text.
        if (app.shortcut(event, typing.active)) return true
        if (!typing.active && browse(code, event)) return true
        val name = KEY_NAMES[code]
            ?: if (code in KeyEvent.KEYCODE_A..KeyEvent.KEYCODE_Z) ('A' + (code - KeyEvent.KEYCODE_A)).toString()
            else if (code in KeyEvent.KEYCODE_0..KeyEvent.KEYCODE_9) ('0' + (code - KeyEvent.KEYCODE_0)).toString()
            else return super.onKeyDown(code, event)
        app.link.send("key", "key" to name, "modifiers" to modifiers,
            "clipboard" to if (control && name == "V") app.clipboardText() else null)
        return true
    }

    private var lastG = 0L

    /** Reading keys, as on the desktop (arrows move a selected answer instead). */
    private fun browse(code: Int, event: KeyEvent): Boolean {
        val doc = doc ?: return false
        if (app.answerSelected || event.isCtrlPressed || event.isAltPressed) return false
        val screen = height - insetTop - insetBottom
        when (code) {
            KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_PAGE_UP -> goTo(doc.current - 1)
            KeyEvent.KEYCODE_DPAD_RIGHT, KeyEvent.KEYCODE_PAGE_DOWN -> goTo(doc.current + 1)
            KeyEvent.KEYCODE_DPAD_UP -> scrollBy(doc, 0f, -64 * density)
            KeyEvent.KEYCODE_DPAD_DOWN -> scrollBy(doc, 0f, 64 * density)
            KeyEvent.KEYCODE_SPACE -> scrollBy(doc, 0f, if (event.isShiftPressed) -screen * 0.9f else screen * 0.9f)
            KeyEvent.KEYCODE_MOVE_HOME -> goTo(0)
            KeyEvent.KEYCODE_MOVE_END -> goTo(doc.sizes.lastIndex)
            KeyEvent.KEYCODE_J, KeyEvent.KEYCODE_K, KeyEvent.KEYCODE_G -> {
                if (!app.settings.optBoolean("vim_keys")) return false
                when {
                    code == KeyEvent.KEYCODE_J -> scrollBy(doc, 0f, 64 * density)
                    code == KeyEvent.KEYCODE_K -> scrollBy(doc, 0f, -64 * density)
                    event.isShiftPressed -> goTo(doc.sizes.lastIndex)
                    event.eventTime - lastG < 600 -> goTo(0)
                    else -> lastG = event.eventTime
                }
            }
            else -> return false
        }
        cameraMoved()
        return true
    }

    private companion object {
        /** Up to this size a page is one sharp picture (as on the desktop). */
        const val WHOLE_PAGE_PIXELS = 4_500_000f
        const val BACKDROP_PIXELS = 2_400_000f

        val KEY_NAMES = mapOf(
            KeyEvent.KEYCODE_ESCAPE to "Escape", KeyEvent.KEYCODE_TAB to "Tab",
            KeyEvent.KEYCODE_DEL to "Backspace", KeyEvent.KEYCODE_FORWARD_DEL to "Delete",
            KeyEvent.KEYCODE_ENTER to "Return", KeyEvent.KEYCODE_NUMPAD_ENTER to "Enter",
            KeyEvent.KEYCODE_INSERT to "Insert", KeyEvent.KEYCODE_MOVE_HOME to "Home",
            KeyEvent.KEYCODE_MOVE_END to "End", KeyEvent.KEYCODE_DPAD_LEFT to "Left",
            KeyEvent.KEYCODE_DPAD_RIGHT to "Right", KeyEvent.KEYCODE_DPAD_UP to "Up",
            KeyEvent.KEYCODE_DPAD_DOWN to "Down", KeyEvent.KEYCODE_SPACE to "Space",
            KeyEvent.KEYCODE_LEFT_BRACKET to "BracketLeft", KeyEvent.KEYCODE_RIGHT_BRACKET to "BracketRight",
            KeyEvent.KEYCODE_PLUS to "Plus", KeyEvent.KEYCODE_MINUS to "Minus", KeyEvent.KEYCODE_EQUALS to "Equal",
        )
    }
}
