package com.inkpdf.android

import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.ceil

/**
 * The exam countdown. It runs on the clock, not by counting ticks, so it is
 * still right after the phone slept.
 */
class ExamTimer(private val app: InkApp) {
    var visible by mutableStateOf(false)
    var minutes by mutableStateOf(105); private set
    var remaining by mutableStateOf(105 * 60); private set
    var running by mutableStateOf(false); private set
    var label by mutableStateOf("Start"); private set
    private var end = 0L
    private val clock = Handler(Looper.getMainLooper())

    fun toggle(length: Int) {
        if (!running && remaining == minutes * 60) {
            minutes = length
            remaining = length * 60
        }
        visible = !visible
    }

    private val tick: Runnable = object : Runnable {
        override fun run() {
            if (!running) return
            remaining = ceil((end - SystemClock.elapsedRealtime()) / 1000.0).toInt().coerceAtLeast(0)
            if (remaining == 0) {
                running = false
                label = "Done"
                visible = true
                app.flash = Flash("Time is up")
            } else clock.postDelayed(this, 250)
        }
    }

    fun pause() {
        if (remaining <= 0) return
        running = !running
        label = if (running) "Pause" else "Resume"
        clock.removeCallbacks(tick)
        if (running) {
            end = SystemClock.elapsedRealtime() + remaining * 1000L
            clock.post(tick)
        }
    }

    fun reset(length: Int = minutes) {
        minutes = length
        remaining = length * 60
        running = false
        label = "Start"
    }

    fun askLength() {
        app.sheet = Sheet.Number("Exam timer", "Minutes:", minutes.toDouble(), 1.0..600.0, 0) {
            reset(it.toInt())
            app.setting("timer_minutes", it.toInt())
        }
    }
}

@Composable
fun TimerPanel(timer: ExamTimer, modifier: Modifier = Modifier) {
    val ink = LocalInk.current
    var moved by remember { mutableStateOf(Offset.Zero) }
    val shape = RoundedCornerShape(10.dp)
    Column(
        modifier.offset { IntOffset(moved.x.toInt(), moved.y.toInt()) }
            .pointerInput(Unit) { detectDragGestures { change, by -> change.consume(); moved += by } }
            .clip(shape).background(ink.timerBack).border(1.dp, ink.timerBorder, shape)
            .padding(horizontal = 10.dp, vertical = 8.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        val color = when {
            timer.remaining <= 120 -> Color(0xFFFF5555)
            timer.remaining <= 600 -> Color(0xFFFFB347)
            else -> ink.timerText
        }
        Words("%02d:%02d".format(timer.remaining / 60, timer.remaining % 60), color = color, size = 26.sp,
            weight = FontWeight.Bold)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            PushButton(timer.label) { timer.pause() }
            PushButton("Reset") { timer.reset() }
            PushButton("Set") { timer.askLength() }
            PushButton("✕") { timer.visible = false }
        }
    }
}
