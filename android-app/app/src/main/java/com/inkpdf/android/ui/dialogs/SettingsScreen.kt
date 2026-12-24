package com.inkpdf.android.ui.dialogs

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.inkpdf.android.theme.InkTheme
import com.inkpdf.android.theme.THEMES
import com.inkpdf.android.ui.icons.InkIcon
import com.inkpdf.android.viewmodel.MainViewModel

/**
 * Settings as a full-screen page (the desktop dialog becomes a phone page):
 * same fields as SettingsDialog — theme, page layout, default zoom, rulers,
 * answers, sync, dehyphenate, persist size, realism, timer, cache.
 */
@Composable
fun SettingsScreen(vm: MainViewModel, onClose: () -> Unit) {
    val theme = vm.theme
    val s = vm.settings
    // local edit state, applied on Done (PC dialog applies on OK)
    var themeId by remember { mutableStateOf(s.theme) }
    var pageLayout by remember { mutableStateOf(s.pageMode) }
    var defaultZoom by remember { mutableStateOf(s.defaultZoom) }
    var vim by remember { mutableStateOf(s.vimKeys) }
    var ruler by remember { mutableStateOf(s.readingRuler) }
    var answers by remember { mutableStateOf(s.showAnswers) }
    var synced by remember { mutableStateOf(s.syncedScroll) }
    var dehyph by remember { mutableStateOf(s.dehyphenateCopy) }
    var persistSize by remember { mutableStateOf(s.handwritingPersistSize) }
    var realism by remember { mutableStateOf(s.handwritingRealism) }
    var timerMin by remember { mutableIntStateOf(s.timerMinutes) }
    var cacheMb by remember { mutableIntStateOf(s.cacheMb) }

    Column(
        Modifier
            .fillMaxSize()
            .background(theme.dialogBg)
            .imePadding(),
    ) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 6.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                Modifier.size(40.dp).clip(RoundedCornerShape(8.dp)).clickable { onClose() },
                contentAlignment = Alignment.Center,
            ) {
                InkIcon("chevron_left", theme.text, Modifier.size(22.dp))
            }
            Text(
                "InkPDF settings",
                style = TextStyle(fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = theme.text),
                modifier = Modifier.weight(1f),
            )
            TextButtonTheme("Done", theme) {
                s.theme = themeId
                s.pageMode = pageLayout
                s.defaultZoom = defaultZoom
                s.vimKeys = vim
                s.readingRuler = ruler
                s.showAnswers = answers
                s.syncedScroll = synced
                s.dehyphenateCopy = dehyph
                s.handwritingPersistSize = persistSize
                s.handwritingRealism = realism
                s.timerMinutes = timerMin.coerceIn(1, 600)
                s.cacheMb = cacheMb.coerceIn(64, 4096)
                vm.persistSettings()
                vm.settingsVersion++
                vm.flash("Settings saved")
                onClose()
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(theme.border))
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 10.dp),
        ) {
            FieldLabel("Theme", theme)
            THEMES.values.forEach { t ->
                val selected = themeId == t.id
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(if (selected) theme.accentSoft else Color.Transparent)
                        .clickable { themeId = t.id }
                        .padding(horizontal = 12.dp, vertical = 11.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(t.name, style = TextStyle(fontSize = 15.sp, color = theme.text), modifier = Modifier.weight(1f))
                    if (selected) InkIcon("check", theme.accent, Modifier.size(19.dp))
                }
            }
            Spacer(Modifier.height(12.dp))
            FieldLabel("Default page layout", theme)
            ChoiceRow(listOf("continuous", "single", "two", "book"), pageLayout, theme) { pageLayout = it }
            Spacer(Modifier.height(12.dp))
            FieldLabel("Default zoom", theme)
            ChoiceRow(listOf("fit-width", "fit-page", "actual"), defaultZoom, theme) { defaultZoom = it }
            Spacer(Modifier.height(14.dp))
            SwitchRow("Enable vim keys (j/k/gg/G) — external keyboard", vim, theme) { vim = it }
            SwitchRow("Reading ruler / line focus", ruler, theme) { ruler = it }
            SwitchRow("Show written answers when opening", answers, theme) { answers = it }
            SwitchRow("Sync split-view scrolling", synced, theme) { synced = it }
            SwitchRow("Join hyphenated line breaks when copying", dehyph, theme) { dehyph = it }
            SwitchRow("Keep handwriting size between sessions", persistSize, theme) { persistSize = it }
            SwitchRow("Handwriting realism jitter", realism, theme) { realism = it }
            Spacer(Modifier.height(12.dp))
            IntStepperRow("Exam timer length", timerMin, "min", theme) { timerMin = it.coerceIn(1, 600) }
            IntStepperRow("Render cache budget", cacheMb, "MB", theme) { cacheMb = it.coerceIn(64, 4096) }
            Spacer(Modifier.height(24.dp))
            Text(
                "Recent files are remembered (up to ${vm.settings.recentLimit}) and each document reopens at its last page and zoom.",
                style = TextStyle(fontSize = 12.sp, color = theme.muted),
            )
            Spacer(Modifier.height(24.dp))
        }
    }
}

@Composable
private fun FieldLabel(text: String, theme: InkTheme) {
    Text(text, style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.padding(bottom = 6.dp, top = 4.dp))
}

@Composable
private fun ChoiceRow(options: List<String>, selected: String, theme: InkTheme, onSelect: (String) -> Unit) {
    Row(
        Modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        options.forEach { opt ->
            val isSel = opt == selected
            Box(
                Modifier
                    .clip(RoundedCornerShape(999.dp))
                    .background(if (isSel) theme.accentSoft else theme.card)
                    .border(1.dp, if (isSel) theme.accentSoftBorder else theme.borderStrong, RoundedCornerShape(999.dp))
                    .clickable { onSelect(opt) }
                    .padding(horizontal = 14.dp, vertical = 8.dp),
            ) {
                Text(opt, style = TextStyle(fontSize = 13.sp,
                    color = if (isSel) theme.accent else theme.text,
                    fontWeight = if (isSel) FontWeight.SemiBold else FontWeight.Normal))
            }
        }
    }
}

@Composable
private fun SwitchRow(label: String, checked: Boolean, theme: InkTheme, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(vertical = 3.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = TextStyle(fontSize = 14.sp, color = theme.text), modifier = Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}

@Composable
private fun IntStepperRow(label: String, value: Int, suffix: String, theme: InkTheme, onChange: (Int) -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = TextStyle(fontSize = 14.sp, color = theme.text), modifier = Modifier.weight(1f))
        StepSmall("−", theme) { onChange(value - if (suffix == "MB") 64 else 1) }
        Text(
            "$value $suffix",
            style = TextStyle(fontSize = 14.sp, color = theme.text),
            modifier = Modifier.width(76.dp),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
        StepSmall("+", theme) { onChange(value + if (suffix == "MB") 64 else 1) }
    }
}

@Composable
private fun StepSmall(label: String, theme: InkTheme, onClick: () -> Unit) {
    Box(
        Modifier
            .size(36.dp)
            .clip(RoundedCornerShape(8.dp))
            .background(theme.card)
            .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Text(label, style = TextStyle(fontSize = 17.sp, color = theme.text))
    }
}
