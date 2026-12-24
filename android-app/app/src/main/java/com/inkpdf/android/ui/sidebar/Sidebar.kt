package com.inkpdf.android.ui.sidebar

import android.graphics.Bitmap
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.Image
import com.inkpdf.android.pdf.hexToRgb
import com.inkpdf.android.theme.InkTheme
import com.inkpdf.android.ui.chrome.InkIconButton
import com.inkpdf.android.ui.icons.InkIcon
import com.inkpdf.android.viewmodel.BitmapKey
import com.inkpdf.android.viewmodel.DocumentState
import com.inkpdf.android.viewmodel.MainViewModel
import com.inkpdf.android.viewmodel.Sheet
import org.json.JSONObject

private enum class SideSection(val label: String, val icon: String) {
    PAGES("Pages", "pages"),
    OUTLINE("Outline", "outline"),
    MARKS("Marks", "marks"),
    NOTES("Notes", "notes"),
    FIND("Find", "find"),
    BLOCKS("Blocks", "blocks"),
}

/**
 * Document sidebar (desktop side panel section strip, phone-adapted): a rail
 * of labelled sections on top — Pages / Outline / Marks / Notes / Find /
 * Blocks — then the section content. Docked at >= 600dp wide, overlay drawer
 * below that.
 */
@Composable
fun Sidebar(
    vm: MainViewModel,
    doc: DocumentState,
    modifier: Modifier = Modifier,
    onNavigateClose: () -> Unit = {},
) {
    val theme = vm.theme
    var section by remember(doc.id) { mutableStateOf(SideSection.PAGES) }
    Column(
        modifier
            .fillMaxHeight()
            .background(theme.panel),
    ) {
        // section strip
        Row(
            Modifier
                .fillMaxWidth()
                .background(theme.panel)
                .padding(horizontal = 4.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.SpaceEvenly,
        ) {
            SideSection.entries.forEach { s ->
                val selected = section == s
                Column(
                    Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(8.dp))
                        .background(if (selected) theme.accentSoft else Color.Transparent)
                        .then(if (selected) Modifier.border(1.dp, theme.accentSoftBorder, RoundedCornerShape(8.dp)) else Modifier)
                        .clickable { section = s }
                        .padding(vertical = 6.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    InkIcon(s.icon, if (selected) theme.accent else theme.muted, Modifier.size(19.dp))
                    Text(
                        s.label,
                        style = TextStyle(
                            fontSize = 10.sp,
                            color = if (selected) theme.accent else theme.muted,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                        ),
                    )
                }
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(theme.border))
        when (section) {
            SideSection.PAGES -> PagesSection(vm, doc, theme, onNavigateClose)
            SideSection.OUTLINE -> OutlineSection(vm, doc, theme, onNavigateClose)
            SideSection.MARKS -> MarksSection(vm, doc, theme, onNavigateClose)
            SideSection.NOTES -> NotesSection(vm, doc, theme, onNavigateClose)
            SideSection.FIND -> FindSection(vm, doc, theme, onNavigateClose)
            SideSection.BLOCKS -> BlocksSection(vm, doc, theme, onNavigateClose)
        }
    }
}

@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
private fun PagesSection(vm: MainViewModel, doc: DocumentState, theme: InkTheme, onNavigateClose: () -> Unit) {
    val context = LocalContext.current
    val thumbs = remember(doc.id, doc.opsVersion) { mutableStateMapOf<Int, Bitmap>() }
    val requested = remember(doc.id, doc.opsVersion) { mutableSetOf<Int>() }
    var multiSelect by remember(doc.id) { mutableStateOf(false) }
    val selectedPages = remember(doc.id) { mutableStateListOf<Int>() }
    var menuForPage by remember { mutableStateOf<Int?>(null) }
    val density = androidx.compose.ui.platform.LocalDensity.current

    Column(Modifier.fillMaxSize()) {
        if (multiSelect) {
            Row(
                Modifier.fillMaxWidth().background(theme.chrome).padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "${selectedPages.size} selected",
                    style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = theme.text),
                    modifier = Modifier.weight(1f),
                )
                TextButtonLabel("Delete…", theme.accent) {
                    val pages = selectedPages.toList()
                    vm.sheet = Sheet.Confirm("Delete pages",
                        "Delete ${pages.size} page${if (pages.size == 1) "" else "s"} from this document?\n\nCtrl+Z restores them.", "Delete") {
                        vm.sheet = Sheet.None
                        vm.deletePages(doc, pages)
                        multiSelect = false; selectedPages.clear()
                    }
                }
                Spacer(Modifier.width(8.dp))
                TextButtonLabel("Cancel", theme.muted) {
                    multiSelect = false; selectedPages.clear()
                }
            }
            Box(Modifier.fillMaxWidth().height(1.dp).background(theme.border))
        }
        LazyVerticalGrid(
            columns = GridCells.Fixed(2),
            modifier = Modifier.fillMaxSize().padding(8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            items(doc.pageInfos.size, key = { it }) { page ->
                val info = doc.pageInfos[page]
                val isCurrent = page == doc.currentPage
                val isSelected = page in selectedPages
                var menuOpen by remember(page) { mutableStateOf(false) }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(
                        Modifier
                            .fillMaxWidth()
                            .aspectRatio(0.72f)
                            .clip(RoundedCornerShape(4.dp))
                            .background(theme.thumb)
                            .border(
                                if (isSelected) 2.dp else if (isCurrent) 2.dp else 1.dp,
                                if (isSelected || isCurrent) theme.accent else theme.border,
                                RoundedCornerShape(4.dp),
                            )
                            .combinedClickable(
                                onClick = {
                                    if (multiSelect) {
                                        if (page in selectedPages) selectedPages.remove(page) else selectedPages.add(page)
                                    } else {
                                        vm.gotoPage(doc, page)
                                        onNavigateClose()
                                    }
                                },
                                onLongClick = {
                                    if (!multiSelect) {
                                        multiSelect = true
                                        selectedPages.clear(); selectedPages.add(page)
                                    }
                                },
                            ),
                    ) {
                        val bmp = thumbs[page]
                        if (bmp != null && !bmp.isRecycled) {
                            Image(
                                bmp.asImageBitmap(),
                                contentDescription = "Page ${page + 1}",
                                modifier = Modifier.fillMaxSize(),
                                contentScale = ContentScale.FillBounds,
                            )
                        } else {
                            Text(
                                "${page + 1}",
                                style = TextStyle(fontSize = 22.sp, color = theme.thumbText),
                                modifier = Modifier.align(Alignment.Center),
                            )
                            LaunchedEffect(page, doc.opsVersion) {
                                if (page !in requested) {
                                    requested.add(page)
                                    with(density) {
                                        val bucket = (150.dp.toPx() / maxOf(1f, info.displayW))
                                        vm.engine.renderPage(doc.id, page, bucket) { b ->
                                            if (b != null && !b.isRecycled) thumbs[page] = b
                                        }
                                    }
                                }
                            }
                        }
                        Box(
                            Modifier
                                .align(Alignment.TopEnd)
                                .padding(4.dp)
                                .size(28.dp)
                                .clip(RoundedCornerShape(7.dp))
                                .background(theme.panel.copy(alpha = 0.92f))
                                .border(1.dp, theme.borderStrong, RoundedCornerShape(7.dp))
                                .clickable { menuOpen = true },
                            contentAlignment = Alignment.Center,
                        ) {
                            Text("⋮", style = TextStyle(fontSize = 16.sp, color = theme.text))
                        }
                        DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                            DropdownMenuItem(text = { Text("Insert blank page before…") },
                                onClick = { menuOpen = false; vm.sheet = Sheet.InsertPage(page, "before") })
                            DropdownMenuItem(text = { Text("Insert blank page after…") },
                                onClick = { menuOpen = false; vm.sheet = Sheet.InsertPage(page, "after") })
                            if (doc.pageCount > 1) {
                                DropdownMenuItem(text = { Text("Delete page…") },
                                    onClick = {
                                        menuOpen = false
                                        vm.sheet = Sheet.Confirm("Delete page",
                                            "Delete page ${page + 1} from this document?\n\nCtrl+Z restores it.", "Delete") {
                                            vm.sheet = Sheet.None
                                            vm.deletePages(doc, listOf(page))
                                        }
                                    })
                            }
                        }
                    }
                    Text(
                        "${page + 1}",
                        style = TextStyle(
                            fontSize = 12.sp,
                            color = if (isCurrent) theme.accent else theme.muted,
                            fontWeight = if (isCurrent) FontWeight.SemiBold else FontWeight.Normal,
                        ),
                        textAlign = TextAlign.Center,
                        modifier = Modifier.padding(top = 3.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun OutlineSection(vm: MainViewModel, doc: DocumentState, theme: InkTheme, onNavigateClose: () -> Unit) {
    LaunchedEffect(doc.id) { vm.loadOutline(doc) }
    Column(Modifier.fillMaxSize()) {
        when (doc.outlineSource) {
            "links" -> HintBar("From table of contents", theme)
            "headings" -> HintBar("Auto-detected outline", theme)
        }
        if (doc.outline.isEmpty()) {
            Text(
                if (doc.outlineLoaded) "No outline in this PDF" else "Scanning outline…",
                style = TextStyle(fontSize = 13.sp, color = theme.muted),
                modifier = Modifier.padding(16.dp),
            )
        } else {
            LazyColumn(Modifier.fillMaxSize()) {
                itemsIndexed(doc.outline, key = { i, _ -> i }) { _, entry ->
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clickable(enabled = entry.page >= 0) {
                                if (entry.page >= 0) {
                                    vm.gotoPage(doc, entry.page)
                                    onNavigateClose()
                                }
                            }
                            .padding(start = (10 + (entry.level - 1).coerceAtLeast(0) * 16).dp, end = 10.dp, top = 9.dp, bottom = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            entry.title.ifBlank { "Page ${entry.page + 1}" },
                            style = TextStyle(fontSize = 14.sp, color = theme.text),
                            maxLines = 2, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                        if (entry.page >= 0) {
                            Text(
                                "p. ${entry.page + 1}",
                                style = TextStyle(fontSize = 11.sp, color = theme.muted),
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HintBar(text: String, theme: InkTheme) {
    Text(
        text,
        style = TextStyle(fontSize = 11.sp, color = theme.muted),
        modifier = Modifier
            .fillMaxWidth()
            .background(theme.panel)
            .border(0.dp, Color.Transparent)
            .padding(horizontal = 10.dp, vertical = 6.dp),
    )
    Box(Modifier.fillMaxWidth().height(1.dp).background(theme.border))
}

@Composable
private fun MarksSection(vm: MainViewModel, doc: DocumentState, theme: InkTheme, onNavigateClose: () -> Unit) {
    var selectedIndex by remember(doc.id) { mutableIntStateOf(-1) }
    Column(Modifier.fillMaxSize().padding(8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            SidebarButton("Add", theme, Modifier.weight(1f)) {
                vm.sheet = Sheet.BookmarkAdd(doc.currentPage)
            }
            SidebarButton("Remove", theme, Modifier.weight(1f), enabled = selectedIndex in doc.bookmarks.indices) {
                if (selectedIndex in doc.bookmarks.indices) {
                    doc.bookmarks.removeAt(selectedIndex)
                    selectedIndex = -1
                    vm.flash("Bookmark removed")
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        if (doc.bookmarks.isEmpty()) {
            Text("No bookmarks yet. Add one for the current page.",
                style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.padding(8.dp))
        } else {
            LazyColumn(Modifier.fillMaxSize()) {
                itemsIndexed(doc.bookmarks, key = { i, _ -> i }) { index, bm ->
                    val title = bm.optString("title", "")
                    val page = bm.optInt("page", 0)
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(7.dp))
                            .background(if (index == selectedIndex) theme.accentSoft else Color.Transparent)
                            .clickable {
                                selectedIndex = index
                                vm.gotoPage(doc, page)
                                onNavigateClose()
                            }
                            .padding(horizontal = 10.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            "p. ${page + 1}  $title",
                            style = TextStyle(fontSize = 14.sp, color = theme.text),
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}

@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
private fun NotesSection(vm: MainViewModel, doc: DocumentState, theme: InkTheme, onNavigateClose: () -> Unit) {
    var menuFor by remember { mutableStateOf<com.inkpdf.android.pdf.AnnotEntry?>(null) }
    Column(Modifier.fillMaxSize()) {
        if (doc.annotEntries.isEmpty()) {
            Text("No annotations. Highlight, draw or add a note and it will list here.",
                style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.padding(16.dp))
        } else {
            LazyColumn(Modifier.fillMaxSize()) {
                itemsIndexed(doc.annotEntries, key = { _, e -> e.id + e.page }) { _, entry ->
                    var snippet = entry.text.replace(Regex("\\s+"), " ").trim()
                    if (snippet.length > 48) snippet = snippet.substring(0, 47) + "…"
                    val label = "p. ${entry.page + 1}  ·  ${entry.subtype}" + if (snippet.isNotEmpty()) " — $snippet" else ""
                    Box(Modifier.fillMaxWidth()) {
                        Row(
                            Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(7.dp))
                                .background(if (doc.selectedAnnotId == entry.id) theme.accentSoft else Color.Transparent)
                                .combinedClickable(
                                    onClick = {
                                        vm.gotoPage(doc, entry.page)
                                        doc.selectedAnnotId = entry.id
                                        onNavigateClose()
                                    },
                                    onLongClick = { menuFor = entry },
                                )
                                .padding(horizontal = 10.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Box(Modifier.size(12.dp).clip(RoundedCornerShape(3.dp))
                                .background(Color(android.graphics.Color.parseColor(entry.colorHex))))
                            Spacer(Modifier.width(10.dp))
                            Text(label, style = TextStyle(fontSize = 13.sp, color = theme.text),
                                maxLines = 2, overflow = TextOverflow.Ellipsis)
                        }
                        DropdownMenu(
                            expanded = menuFor?.id == entry.id && menuFor?.page == entry.page,
                            onDismissRequest = { menuFor = null },
                        ) {
                            DropdownMenuItem(text = { Text("Delete annotation") },
                                onClick = { menuFor = null; vm.deleteAnnot(doc, entry) })
                            DropdownMenuItem(text = { Text("Recolor…") },
                                onClick = {
                                    menuFor = null
                                    vm.colorPicker = com.inkpdf.android.viewmodel.ColorPickerRequest(
                                        "Annotation color", entry.colorHex) { hex ->
                                        vm.recolourAnnot(doc, entry, hex)
                                    }
                                })
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun FindSection(vm: MainViewModel, doc: DocumentState, theme: InkTheme, onNavigateClose: () -> Unit) {
    Column(Modifier.fillMaxSize()) {
        if (doc.searchHits.isEmpty()) {
            Text("No search results. Tap Find in the header to search.",
                style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.padding(16.dp))
        } else {
            LazyColumn(Modifier.fillMaxSize()) {
                itemsIndexed(doc.searchHits, key = { _, h -> h.number }) { index, hit ->
                    Text(
                        "${hit.number}.  p. ${hit.page + 1}  ${hit.snippet.trim()}",
                        style = TextStyle(
                            fontSize = 13.sp,
                            color = if (index == doc.searchIndex) theme.accent else theme.text,
                            fontWeight = if (index == doc.searchIndex) FontWeight.SemiBold else FontWeight.Normal,
                        ),
                        maxLines = 2, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                doc.searchIndex = index
                                vm.gotoPage(doc, hit.page)
                                onNavigateClose()
                            }
                            .padding(horizontal = 12.dp, vertical = 9.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun BlocksSection(vm: MainViewModel, doc: DocumentState, theme: InkTheme, onNavigateClose: () -> Unit) {
    LaunchedEffect(doc.id) { vm.scanQuestions(doc) }
    Column(Modifier.fillMaxSize()) {
        if (doc.questions.isEmpty()) {
            Text(
                if (doc.activeQuestionsScan) "Scanning answer blocks…" else "No answer blocks found.",
                style = TextStyle(fontSize = 13.sp, color = theme.muted), modifier = Modifier.padding(16.dp),
            )
        } else {
            LazyColumn(Modifier.fillMaxSize()) {
                itemsIndexed(doc.questions, key = { i, _ -> i }) { _, (label, page) ->
                    Text(
                        label,
                        style = TextStyle(fontSize = 14.sp, color = theme.text),
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                vm.gotoPage(doc, page)
                                onNavigateClose()
                            }
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun SidebarButton(
    label: String,
    theme: InkTheme,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    onClick: () -> Unit,
) {
    Box(
        modifier
            .clip(RoundedCornerShape(8.dp))
            .background(theme.card)
            .border(1.dp, theme.borderStrong, RoundedCornerShape(8.dp))
            .clickable(enabled = enabled, onClick = onClick)
            .padding(vertical = 9.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(label, style = TextStyle(fontSize = 13.sp, color = if (enabled) theme.text else theme.muted))
    }
}

@Composable
private fun TextButtonLabel(label: String, color: Color, onClick: () -> Unit) {
    Text(
        label,
        style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = color),
        modifier = Modifier.clickable(onClick = onClick).padding(horizontal = 6.dp, vertical = 6.dp),
    )
}
