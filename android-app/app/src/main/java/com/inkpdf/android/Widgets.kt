package com.inkpdf.android

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.geometry.Offset

val LocalInk = staticCompositionLocalOf { InkTheme(null) }

private class Glyph(val mode: Char, val width: Float, val path: Path)

private val glyphs = HashMap<String, List<Glyph>>()

/** A desktop icon: see tools/export_icons.py for the format. */
private fun glyph(name: String): List<Glyph> = glyphs.getOrPut(name) {
    ICON_PATHS[name].orEmpty().split("|").filter { it.isNotEmpty() }.map {
        val (mode, width, data) = it.split(":")
        Glyph(mode[0], width.toFloat(), PathParser().parsePathString(data).toPath())
    }
}

@Composable
fun Icon(name: String, color: Color = LocalInk.current.text, size: Dp = 20.dp) {
    val parts = glyph(name)
    val erases = parts.any { it.mode == 'x' }
    Canvas(Modifier.size(size).then(
        if (erases) Modifier.graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen } else Modifier)) {
        scale(this.size.width / 18f, pivot = Offset.Zero) {
            for (part in parts) when (part.mode) {
                'f' -> drawPath(part.path, color)
                'x' -> drawPath(part.path, color, blendMode = BlendMode.Clear)
                else -> drawPath(part.path, color, style = Stroke(part.width,
                    cap = if (part.mode == 's') StrokeCap.Round else StrokeCap.Square, join = StrokeJoin.Round))
            }
        }
    }
}

@Composable
fun Words(text: String, modifier: Modifier = Modifier, color: Color = LocalInk.current.text, size: TextUnit = 14.sp,
          weight: FontWeight = FontWeight.Normal, lines: Int = Int.MAX_VALUE, style: TextStyle = TextStyle.Default) =
    Text(text, modifier, color, fontSize = size, fontWeight = weight, maxLines = lines, overflow = TextOverflow.Ellipsis,
        style = style)

/** A button on the bars: an icon or a short text, lit up while it is on. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun BarButton(label: String, icon: String? = null, text: String? = null, on: Boolean = false, enabled: Boolean = true,
              width: Dp = 40.dp, more: Boolean = false, hold: (() -> Unit)? = null, click: () -> Unit) {
    val ink = LocalInk.current
    val shape = RoundedCornerShape(9.dp)
    Box(
        Modifier.height(38.dp).defaultMinSize(minWidth = width).clip(shape)
            .background(if (on) ink.accentSoft else Color.Transparent)
            .border(1.dp, if (on) ink.accentSoftBorder else Color.Transparent, shape)
            .combinedClickable(enabled = enabled, onLongClick = hold, onClick = click)
            .alpha(if (enabled) 1f else 0.4f)
            .semantics { contentDescription = label; selected = on },
        contentAlignment = Alignment.Center,
    ) {
        val color = if (on) ink.accent else ink.text
        if (icon != null) Icon(icon, color) else Words(text.orEmpty(), Modifier.padding(horizontal = 6.dp), color,
            weight = if (on) FontWeight.SemiBold else FontWeight.Medium, lines = 1)
        // A small corner says: hold for more.
        if (more) Canvas(Modifier.align(Alignment.BottomEnd).padding(5.dp).size(4.dp)) {
            drawPath(Path().apply {
                moveTo(size.width, 0f); lineTo(size.width, size.height); lineTo(0f, size.height); close()
            }, ink.muted)
        }
    }
}

@Composable
fun BarLine() = Box(Modifier.padding(horizontal = 5.dp).width(1.dp).height(22.dp).background(LocalInk.current.border))

@Composable
fun PushButton(text: String, modifier: Modifier = Modifier, main: Boolean = false, enabled: Boolean = true,
               click: () -> Unit) {
    val ink = LocalInk.current
    val shape = RoundedCornerShape(8.dp)
    Box(
        modifier.alpha(if (enabled) 1f else 0.45f).defaultMinSize(minHeight = 42.dp).clip(shape)
            .background(if (main) ink.accent else ink.card)
            .border(BorderStroke(1.dp, if (main) ink.accent else ink.borderStrong), shape)
            .clickable(enabled = enabled, onClick = click).padding(horizontal = 16.dp, vertical = 9.dp),
        contentAlignment = Alignment.Center,
    ) {
        Words(text, color = if (main) ink.accentText else ink.text, lines = 1,
            weight = if (main) FontWeight.SemiBold else FontWeight.Normal)
    }
}

@Composable
fun Field(value: String, change: (String) -> Unit, modifier: Modifier = Modifier, hint: String = "",
          single: Boolean = true, enabled: Boolean = true, options: KeyboardOptions = KeyboardOptions.Default,
          actions: KeyboardActions = KeyboardActions.Default, look: VisualTransformation = VisualTransformation.None) {
    val ink = LocalInk.current
    BasicTextField(
        value, change, modifier.alpha(if (enabled) 1f else 0.45f), enabled, singleLine = single,
        minLines = if (single) 1 else 4, maxLines = if (single) 1 else 10,
        textStyle = TextStyle(color = ink.text, fontSize = 15.sp), cursorBrush = SolidColor(ink.accent),
        keyboardOptions = options, keyboardActions = actions, visualTransformation = look,
        decorationBox = { inner ->
            Box(
                Modifier.clip(RoundedCornerShape(8.dp)).background(ink.card)
                    .border(1.dp, ink.borderStrong, RoundedCornerShape(8.dp))
                    .padding(horizontal = 10.dp, vertical = 9.dp),
            ) {
                if (value.isEmpty()) Words(hint, color = ink.muted, size = 15.sp, lines = 1)
                inner()
            }
        })
}

@Composable
fun Tick(text: String, on: Boolean, enabled: Boolean = true, change: (Boolean) -> Unit) {
    Row(Modifier.clip(RoundedCornerShape(8.dp)).clickable(enabled = enabled) { change(!on) }.padding(end = 8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Checkbox(on, onCheckedChange = change, enabled = enabled)
        Words(text, Modifier.alpha(if (enabled) 1f else 0.45f))
    }
}

/** A labelled row of a form. */
@Composable
fun FormRow(label: String, content: @Composable RowScope.() -> Unit) {
    Row(Modifier.padding(vertical = 4.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        Words(label, Modifier.width(118.dp), color = LocalInk.current.muted, size = 13.sp)
        content()
    }
}

/** The current choice; a tap opens all of them. */
@Composable
fun <T> Choice(options: List<Pair<String, T>>, value: T, modifier: Modifier = Modifier, enabled: Boolean = true,
               pick: (T) -> Unit) {
    val ink = LocalInk.current
    val open = androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(false) }
    Box(modifier) {
        Row(
            Modifier.alpha(if (enabled) 1f else 0.45f).clip(RoundedCornerShape(8.dp)).background(ink.card)
                .border(1.dp, ink.borderStrong, RoundedCornerShape(8.dp))
                .clickable(enabled = enabled) { open.value = true }.padding(horizontal = 10.dp, vertical = 10.dp),
            Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
        ) {
            Words(options.find { it.second == value }?.first ?: value.toString(), Modifier.weight(1f, false), lines = 1)
            Canvas(Modifier.size(11.dp, 7.dp)) {
                drawPath(Path().apply {
                    moveTo(size.width * .2f, size.height * .3f); lineTo(size.width / 2, size.height * .75f)
                    lineTo(size.width * .8f, size.height * .3f)
                }, ink.muted, style = Stroke(1.5.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
            }
        }
        androidx.compose.material3.DropdownMenu(open.value, { open.value = false }, containerColor = ink.dialog) {
            for ((name, option) in options) androidx.compose.material3.DropdownMenuItem(
                text = { Words(name, color = if (option == value) ink.accent else ink.text) },
                onClick = { open.value = false; pick(option) })
        }
    }
}

/** − value +, as on the desktop's number boxes; a tap on the value types it. */
@Composable
fun Stepper(text: String, enabled: Boolean = true, less: () -> Unit, more: () -> Unit, edit: () -> Unit = {}) {
    val ink = LocalInk.current
    Row(
        Modifier.alpha(if (enabled) 1f else 0.45f).clip(RoundedCornerShape(8.dp)).background(ink.card)
            .border(1.dp, ink.borderStrong, RoundedCornerShape(8.dp)),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        BarButton("Less", text = "−", enabled = enabled, click = less)
        Box(Modifier.defaultMinSize(minWidth = 64.dp).clickable(enabled = enabled, onClick = edit)
            .padding(vertical = 9.dp), contentAlignment = Alignment.Center) { Words(text, lines = 1) }
        BarButton("More", text = "+", enabled = enabled, click = more)
    }
}

@Composable
fun Swatch(color: Color, on: Boolean, label: String, text: String? = null, size: Dp = 24.dp, click: () -> Unit) {
    val ink = LocalInk.current
    // The touch target is larger than the dot.
    Box(Modifier.size(size + 10.dp).clip(CircleShape).clickable(onClick = click)
        .semantics { contentDescription = label; selected = on }, contentAlignment = Alignment.Center) {
        Box(Modifier.size(size).clip(CircleShape).background(color)
            .border(if (on) 2.dp else 1.dp, if (on) ink.text else ink.borderStrong, CircleShape),
            contentAlignment = Alignment.Center) {
            if (text != null) Words(text, color = if (on) Color.White else ink.text, weight = FontWeight.Bold)
        }
    }
}

fun hex(color: String): Color = parseColor(color)?.let { Color(it) } ?: Color.Transparent
