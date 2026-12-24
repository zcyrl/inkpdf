package com.inkpdf.android.ui.dialogs

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.theme.InkTheme
import kotlinx.coroutines.delay

/**
 * Exam countdown overlay — desktop `timer_overlay.py` adapted: same warning
 * colours (amber at 10 min, red at 2 min), Start/Pause/Resume/Reset/Set/✕.
 */
@Composable
fun TimerOverlayCard(
    theme: InkTheme,
    initialMinutes: Int,
    onMinutesChanged: (Int) -> Unit,
    onClose: () -> Unit,
    onAskMinutes: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var minutes by remember(initialMinutes) { mutableIntStateOf(initialMinutes) }
    var remaining by remember(initialMinutes) { mutableIntStateOf(initialMinutes * 60) }
    var running by remember { mutableStateOf(false) }

    LaunchedEffect(running) {
        while (running) {
            delay(1000)
            if (remaining > 0) {
                remaining--
                if (remaining == 0) {
                    running = false
                }
            }
        }
    }
    val textColor = when {
        remaining <= 120 -> Color(0xFFFF5555)
        remaining <= 600 -> Color(0xFFFFB347)
        else -> theme.timerText
    }
    val mm = remaining / 60; val ss = remaining % 60
    Box(
        modifier
            .widthIn(max = 230.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(theme.timerBg)
            .border(1.dp, theme.timerBorder, RoundedCornerShape(10.dp))
            .padding(horizontal = 10.dp, vertical = 8.dp),
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(
                "%02d:%02d".format(mm, ss),
                style = TextStyle(fontSize = 24.sp, fontWeight = FontWeight.Bold, color = textColor),
                textAlign = TextAlign.Center,
                modifier = Modifier.fillMaxWidth(),
            )
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TimerButton(
                    label = when {
                        remaining == 0 -> "Done"
                        running -> "Pause"
                        remaining < minutes * 60 -> "Resume"
                        else -> "Start"
                    },
                    theme = theme,
                ) {
                    if (remaining > 0) running = !running
                }
                TimerButton("Reset", theme) {
                    remaining = minutes * 60; running = false
                }
                TimerButton("Set", theme) {
                    onAskMinutes()
                }
                TimerButton("✕", theme) { onClose() }
            }
            if (remaining == 0) {
                Text("Time's up", style = TextStyle(fontSize = 12.sp, color = Color(0xFFFF5555)))
            }
        }
    }
}

@Composable
private fun TimerButton(label: String, theme: InkTheme, onClick: () -> Unit) {
    Box(
        Modifier
            .clip(RoundedCornerShape(8.dp))
            .background(theme.card)
            .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 9.dp, vertical = 6.dp),
    ) {
        Text(label, style = TextStyle(fontSize = 13.sp, color = theme.text))
    }
}

/** "Set minutes" sheet used by the timer's Set button. */
@Composable
fun TimerSetDialog(theme: InkTheme, current: Int, onDismiss: () -> Unit, onSet: (Int) -> Unit) {
    var text by remember { mutableStateOf(current.toString()) }
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = theme.dialogBg,
        title = { Text("Exam timer", color = theme.text) },
        text = {
            Column {
                Text("Minutes (1–600):", style = TextStyle(color = theme.muted, fontSize = 13.sp))
                Spacer(Modifier.height(8.dp))
                androidx.compose.foundation.text.BasicTextField(
                    value = text,
                    onValueChange = { text = it.filter { c -> c.isDigit() } },
                    textStyle = TextStyle(fontSize = 20.sp, color = theme.text),
                    keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(
                        keyboardType = androidx.compose.ui.text.input.KeyboardType.Number),
                    singleLine = true,
                )
            }
        },
        confirmButton = {
            TextButtonTheme("Set", theme) {
                val v = text.toIntOrNull()?.coerceIn(1, 600) ?: current
                onSet(v); onDismiss()
            }
        },
        dismissButton = { TextButtonTheme("Cancel", theme) { onDismiss() } },
    )
}

@Composable
fun TextButtonTheme(label: String, theme: InkTheme, onClick: () -> Unit) {
    Text(
        label,
        style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = theme.accent),
        modifier = Modifier.clickable(onClick = onClick).padding(horizontal = 10.dp, vertical = 8.dp),
    )
}
