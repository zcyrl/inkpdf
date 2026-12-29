package com.inkpdf.android

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import java.io.File
import kotlinx.coroutines.delay

/** Colours for the few Material parts in use (menus, tick boxes). */
@Composable
private fun InkColors(app: InkApp, content: @Composable () -> Unit) {
    val ink = app.theme
    val base = if (ink.dark) darkColorScheme() else lightColorScheme()
    val colors = base.copy(primary = ink.accent, onPrimary = ink.accentText, surface = ink.dialog,
        onSurface = ink.text, onSurfaceVariant = ink.muted, background = ink.dialog, onBackground = ink.text,
        outline = ink.borderStrong)
    MaterialTheme(colors) {
        CompositionLocalProvider(LocalInk provides ink, LocalFaces provides app.typefaces, content = content)
    }
}

/** The whole window: the page behind, bars above and below, sheets on top. */
@Composable
fun Screen(app: InkApp) = InkColors(app) {
    val ink = LocalInk.current
    val problem = app.problem
    BoxWithConstraints(Modifier.fillMaxSize().background(ink.dialog)) {
        when {
            problem != null -> Message("InkPDF could not start", problem)
            !app.ready -> Message("InkPDF", "Starting…")
            else -> Workspace(app, maxWidth, maxHeight)
        }
    }
}

@Composable
private fun Message(title: String, text: String) = Column(
    Modifier.fillMaxSize().systemBarsPadding().padding(32.dp), Arrangement.spacedBy(10.dp, Alignment.CenterVertically),
    Alignment.CenterHorizontally,
) {
    Words(title, size = 24.sp, weight = FontWeight.Bold)
    Words(text, color = LocalInk.current.muted, style = TextStyle(textAlign = TextAlign.Center))
}

@Composable
private fun BoxScope.Workspace(app: InkApp, wide: Dp, high: Dp) {
    val ink = LocalInk.current
    val density = LocalDensity.current
    val keyboard = WindowInsets.ime.getBottom(density)
    val writing = keyboard > WindowInsets.navigationBars.getBottom(density)
    val open = app.current != null
    val bars = !app.presenting
    // On its side a phone has no room for a keyboard, all bars and the page.
    val tight = writing && high - with(density) { keyboard.toDp() } < 300.dp
    var top by remember { mutableIntStateOf(0) }
    var bottom by remember { mutableIntStateOf(0) }
    val sides = WindowInsets.systemBars.union(WindowInsets.displayCutout)
    val second = app.splitDoc?.let(app::doc)

    if (open) {
        // Two documents share the longer side of the screen.
        val beside = wide > high
        val half = if (beside) wide / 2 else high / 2
        val above = if (bars) top.toFloat() else 0f
        val below = if (writing) keyboard.toFloat() else if (bars) bottom.toFloat() else 0f
        val halfPixels = with(density) { half.toPx() }
        Box(Modifier.fillMaxSize().background(ink.canvas))
        // The first view stays the same one whether or not there is a second.
        AndroidView(
            { DocView(it, app, reading = false) },
            Modifier.align(Alignment.TopStart).then(when {
                second == null -> Modifier.fillMaxSize()
                beside -> Modifier.width(half).fillMaxHeight()
                else -> Modifier.fillMaxWidth().height(half)
            }),
        ) { view ->
            app.settings; app.theme; app.tabs       // redraw when these change
            view.show(app.doc(app.current))
            view.setInsets(above, if (second == null || beside) below else (below - halfPixels).coerceAtLeast(0f))
            view.invalidate()
        }
        if (second != null) {
            AndroidView(
                { DocView(it, app, reading = true) },
                Modifier.align(Alignment.BottomEnd).then(
                    if (beside) Modifier.width(half).fillMaxHeight() else Modifier.fillMaxWidth().height(high - half)),
            ) { view ->
                app.settings; app.theme
                view.show(second)
                view.setInsets(if (beside) above else 0f, below)
                view.invalidate()
            }
            Box(Modifier.align(Alignment.Center).background(ink.borderStrong)
                .then(if (beside) Modifier.width(2.dp).fillMaxHeight() else Modifier.fillMaxWidth().height(2.dp)))
        }
    } else {
        Welcome(app, with(density) { top.toDp() })
    }

    if (bars) {
        Column(
            Modifier.align(Alignment.TopCenter).fillMaxWidth().onSizeChanged { top = it.height }.barBackground(ink)
                .windowInsetsPadding(sides.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal)),
        ) {
            val oneRow = wide >= 900.dp
            if (!tight) {
                Header(app, oneRow)
                if (!oneRow && open) ToolBar(app)
            }
            if (open && app.tool in setOf("write", "edit")) FormatBar(app)
            // A keyboard takes half the screen: leave the rest to the page.
            if (open && !writing) TabBar(app)
            Box(Modifier.fillMaxWidth().height(1.dp).background(ink.border))
        }
        if (!writing && open) Column(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth().onSizeChanged { bottom = it.height }
                .barBackground(ink)
                .windowInsetsPadding(sides.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal)),
        ) {
            Box(Modifier.fillMaxWidth().height(1.dp).background(ink.border))
            StatusBar(app)
        }
    }

    // What floats over the page, between the bars.
    Box(Modifier.fillMaxSize().padding(top = with(density) { if (bars) top.toDp() else 0.dp },
        bottom = with(density) { (if (writing) keyboard else if (bars && open) bottom else 0).toDp() })) {
        if (app.findOpen && open) Box(Modifier.align(Alignment.TopCenter)) { FindBar(app) }
        if (app.timer.visible) TimerPanel(app.timer, Modifier.align(Alignment.TopEnd).padding(10.dp))
        Column(Modifier.align(Alignment.BottomCenter), horizontalAlignment = Alignment.CenterHorizontally) {
            app.flash?.let { flash ->
                LaunchedEffect(flash) {
                    delay(4000)
                    if (app.flash === flash) app.flash = null
                }
                Box(Modifier.padding(horizontal = 16.dp, vertical = 8.dp).widthIn(max = 520.dp).clip(CircleShape)
                    .background(ink.dialog).border(1.dp, ink.borderStrong, CircleShape)
                    .clickable { app.flash = null }.padding(horizontal = 16.dp, vertical = 9.dp)) {
                    Words(flash.text, size = 13.sp, lines = 3)
                }
            }
            if (open && !app.typing && bars && (app.answerSelected || app.status.optBoolean("selection"))) {
                SelectionChip(app) { app.selectionMenu() }
            }
        }
    }

    // The keyboard makes room for whatever opens over the page, and comes back to
    // the text afterwards. Sheets with a text field take it over themselves.
    val sheet = app.sheet
    val ask = app.ask?.takeIf { it.getString("kind") !in setOf("save_file", "folder") }
    val covered = app.panelOpen || sheet != null || ask != null
    val types = sheet is Sheet.Number || sheet == Sheet.Palette || ask?.getString("kind") in setOf("text", "number")
    var lowered by remember { mutableStateOf(false) }
    LaunchedEffect(covered, types) {
        if (covered && writing && app.typing) {
            lowered = true
            if (!types) app.writer?.hide()
        } else if (!covered && lowered) {
            lowered = false
            if (app.typing) app.writer?.show()
        }
    }

    val quiet = remember { MutableInteractionSource() }
    AnimatedVisibility(app.panelOpen && open, enter = fadeIn(), exit = fadeOut()) {
        Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.3f))
            .clickable(quiet, null) { app.panelOpen = false })
    }
    AnimatedVisibility(app.panelOpen && open, enter = slideInHorizontally { -it }, exit = slideOutHorizontally { -it }) {
        SidePanel(app, Modifier.width(minOf(330.dp, wide * 0.88f)).background(ink.dialog)
            .clickable(quiet, null) {}
            .windowInsetsPadding(sides.only(WindowInsetsSides.Vertical + WindowInsetsSides.Start)))
    }

    // Back undoes the last thing that opened, one at a time.
    BackHandler(app.typing || app.answerSelected) { app.link.send("key", "key" to "Escape") }
    BackHandler(app.fullscreen) { app.fullscreen = false }
    BackHandler(app.presenting) { app.present(false) }
    BackHandler(app.findOpen) { app.closeFind() }
    BackHandler(app.panelOpen) { app.panelOpen = false }

    // The handler registered last comes first, so menus can go back one level.
    if (sheet != null) {
        BackHandler { app.sheet = null }
        AppSheet(app, sheet)
    }
    if (ask != null) {
        BackHandler { app.reply(null) }
        AskSheet(app, ask)
    }
}

/** The desktop's bar colour lets the window behind through, but pages must not show. */
private fun Modifier.barBackground(ink: InkTheme) =
    background(ink.dialog).background(ink.canvas).background(ink.chrome)

@Composable
private fun Welcome(app: InkApp, top: Dp) = Box(
    Modifier.fillMaxSize().padding(top = top).verticalScroll(rememberScrollState()).systemBarsPadding(),
    contentAlignment = Alignment.TopCenter,
) {
    val ink = LocalInk.current
    val shape = RoundedCornerShape(14.dp)
    Column(
        Modifier.padding(horizontal = 18.dp, vertical = 40.dp).widthIn(max = 520.dp).fillMaxWidth().clip(shape)
            .background(ink.panel).border(1.dp, ink.borderStrong, shape).padding(24.dp),
        Arrangement.spacedBy(12.dp), Alignment.CenterHorizontally,
    ) {
        Words("InkPDF", size = 26.sp, weight = FontWeight.Bold)
        Words("Fast PDF reader with Direct-Write handwriting, annotations and style-matched text editing.",
            style = TextStyle(textAlign = TextAlign.Center))
        PushButton("Open PDF…", Modifier.fillMaxWidth(), main = true) { app.host?.pickPdf() }
        Words("Or share a PDF from any other app to InkPDF.", color = ink.muted, size = 13.sp,
            style = TextStyle(textAlign = TextAlign.Center))
        val recent = remember(app.settings, app.tabs) { app.recent() }
        if (recent.isNotEmpty()) {
            Words("Recent files", Modifier.fillMaxWidth().padding(top = 8.dp), weight = FontWeight.SemiBold)
            for (path in recent) Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp))
                .clickable { app.openRecent(path) }.padding(horizontal = 10.dp, vertical = 12.dp)) {
                Words(File(path).name, lines = 1)
            }
        }
    }
}
