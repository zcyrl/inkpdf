package com.inkpdf.android

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

private val SECTIONS = listOf("pages" to "Pages", "outline" to "Outline", "marks" to "Marks", "notes" to "Notes",
    "find" to "Find", "blocks" to "Blocks")

/** Thumbnails, outline, bookmarks, annotations, search results, answer blocks. */
@Composable
fun SidePanel(app: InkApp, modifier: Modifier = Modifier) {
    val ink = LocalInk.current
    Column(modifier.fillMaxHeight().background(ink.dialog)) {
        Row(Modifier.fillMaxWidth().padding(4.dp), Arrangement.SpaceEvenly) {
            SECTIONS.forEachIndexed { index, (icon, label) ->
                BarButton(label, icon, on = app.section == index) { app.pickSection(index) }
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(ink.border))
        // Tapping an entry shows the page, so get out of its way.
        fun go(what: String, value: Any?) {
            app.panel(what, value)
            app.panelOpen = false
        }
        when (app.section) {
            0 -> Thumbnails(app, ::go)
            1 -> Outline(app, ::go)
            2 -> Bookmarks(app, ::go)
            3 -> Rows(app.annotations, "No annotations yet", { row ->
                val text = row.optString("text").split(Regex("\\s+")).joinToString(" ").trim()
                "p. ${row.getInt("page") + 1}  ·  ${row.optString("subtype", "Note")}" +
                    if (text.isEmpty()) "" else " — " + if (text.length > 48) text.take(47) + "…" else text
            }, hold = { row ->
                val id = row.getString("id")
                app.sheet = Sheet.Menu("Annotation", listOf(
                    Entry("Delete annotation") { app.panel("annotation_delete", id) },
                    Entry("Recolor…") { app.panel("annotation_recolor", id) }))
            }) { row ->
                app.panel("page", row.getInt("page"))
                row.text("id")?.takeIf { it.isNotEmpty() }?.let { app.panel("annotation", it) }
                app.panelOpen = false
            }
            4 -> SearchResults(app, ::go)
            5 -> Rows(app.questions, "No answer blocks found", { it.optString("label") }) {
                go("question", it.getInt("page"))
            }
        }
    }
}

@Composable
private fun Empty(text: String) = Box(Modifier.fillMaxSize().padding(20.dp), Alignment.Center) {
    Words(text, color = LocalInk.current.muted)
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ListRow(text: String, on: Boolean = false, start: Int = 0, weight: FontWeight = FontWeight.Normal,
                    hold: (() -> Unit)? = null, click: () -> Unit) {
    val ink = LocalInk.current
    Box(Modifier.fillMaxWidth().padding(horizontal = 6.dp).clip(RoundedCornerShape(7.dp))
        .background(if (on) ink.accentSoft else androidx.compose.ui.graphics.Color.Transparent)
        .combinedClickable(onLongClick = hold, onClick = click)
        .padding(start = (8 + start * 16).dp, end = 8.dp, top = 11.dp, bottom = 11.dp)) {
        Words(text, size = 14.sp, weight = weight, lines = 3)
    }
}

@Composable
private fun Rows(rows: List<JSONObject>, empty: String, label: (JSONObject) -> String,
                 hold: ((JSONObject) -> Unit)? = null, click: (JSONObject) -> Unit) {
    if (rows.isEmpty()) Empty(empty) else LazyColumn(Modifier.fillMaxSize().padding(vertical = 4.dp)) {
        itemsIndexed(rows) { _, row -> ListRow(label(row), hold = hold?.let { { it(row) } }) { click(row) } }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Thumbnails(app: InkApp, go: (String, Any?) -> Unit) {
    val ink = LocalInk.current
    val current = app.status.optInt("page")
    val picked = remember(app.current, app.pageCount) { mutableStateListOf<Int>() }
    val grid = rememberLazyGridState((current - 2).coerceAtLeast(0))
    Column {
        if (picked.isNotEmpty()) Row(Modifier.fillMaxWidth().padding(6.dp), Arrangement.spacedBy(6.dp),
            Alignment.CenterVertically) {
            Words("${picked.size} selected", Modifier.weight(1f))
            PushButton("Delete…", enabled = picked.size < app.pageCount) {
                app.panel("delete_pages", picked.sorted())
                picked.clear()
            }
            PushButton("Done") { picked.clear() }
        }
        LazyVerticalGrid(GridCells.Fixed(2), Modifier.fillMaxSize().padding(horizontal = 8.dp), grid,
            verticalArrangement = Arrangement.spacedBy(6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(app.pageCount) { page ->
                val picture = app.thumbnails[page]
                LaunchedEffect(page, picture == null, app.current) {
                    if (picture == null) app.panel("thumbnail", page)
                }
                val shape = RoundedCornerShape(7.dp)
                Column(
                    Modifier.clip(shape).background(if (page in picked) ink.accentSoft else ink.dialog)
                        .border(1.dp, if (page == current || page in picked) ink.accent else ink.border, shape)
                        .combinedClickable(onLongClick = {
                            app.sheet = Sheet.Menu("Page ${page + 1}", listOf(
                                Entry("Insert blank page before…") {
                                    app.link.send("panel", "what" to "insert", "value" to page, "position" to "before")
                                },
                                Entry("Insert blank page after…") {
                                    app.link.send("panel", "what" to "insert", "value" to page, "position" to "after")
                                },
                                Entry("Select several pages") { if (page !in picked) picked.add(page) },
                                Entry("Delete page…", enabled = app.pageCount > 1) {
                                    app.panel("delete_pages", listOf(page))
                                }))
                        }) {
                            if (picked.isEmpty()) go("page", page)
                            else if (!picked.remove(page)) picked.add(page)
                        }.padding(6.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    if (picture != null) Image(picture, "Page ${page + 1}", Modifier.fillMaxWidth().height(172.dp),
                        contentScale = ContentScale.Fit)
                    else Box(Modifier.height(172.dp).aspectRatio(0.71f).background(ink.thumb))
                    Words("${page + 1}", Modifier.padding(top = 4.dp), size = 12.sp)
                }
            }
        }
    }
}

@Composable
private fun Outline(app: InkApp, go: (String, Any?) -> Unit) {
    val rows = app.outline?.optJSONArray("rows")?.objects().orEmpty()
    if (rows.isEmpty()) {
        Empty(if (app.outlineLoading) "Scanning outline…" else "No outline in this PDF")
        return
    }
    val ink = LocalInk.current
    // Two levels are open at first, like the desktop's tree.
    val open = remember(app.outline) { mutableStateMapOf<Int, Boolean>() }
    val shown = ArrayList<Int>()
    var hidden = Int.MAX_VALUE
    rows.forEachIndexed { index, row ->
        val level = row.getInt("level")
        if (level <= hidden) {
            hidden = Int.MAX_VALUE
            shown.add(index)
            if (!(open[index] ?: (level <= 1))) hidden = level
        }
    }
    Column {
        val hint = when (app.outline?.optString("source")) {
            "links" -> "From table of contents"
            "headings" -> "Auto-detected outline"
            else -> null
        }
        if (hint != null) Words(hint, Modifier.padding(10.dp, 6.dp), ink.muted, 11.sp)
        LazyColumn(Modifier.fillMaxSize()) {
            itemsIndexed(shown) { _, index ->
                val row = rows[index]
                val level = row.getInt("level")
                val parent = (rows.getOrNull(index + 1)?.getInt("level") ?: 0) > level
                val opened = open[index] ?: (level <= 1)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) {
                        ListRow(row.getString("title"), start = level - 1,
                            weight = if (level == 1) FontWeight.Medium else FontWeight.Normal) {
                            // A heading without a page leads to the first one below it.
                            val page = rows.drop(index).takeWhile { it === row || it.getInt("level") > level }
                                .map { it.getInt("page") }.firstOrNull { it >= 0 }
                            if (page != null) go("page", page)
                        }
                    }
                    if (parent) BarButton(if (opened) "Close" else "Open", text = if (opened) "−" else "+") {
                        open[index] = !opened
                    }
                }
            }
        }
    }
}

@Composable
private fun Bookmarks(app: InkApp, go: (String, Any?) -> Unit) = Column {
    Row(Modifier.fillMaxWidth().padding(8.dp)) {
        PushButton("Add", Modifier.weight(1f)) { app.panel("bookmark_add") }
    }
    if (app.bookmarks.isEmpty()) Empty("No bookmarks yet") else LazyColumn(Modifier.fillMaxSize()) {
        itemsIndexed(app.bookmarks) { index, row ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) {
                    ListRow("p. ${row.optInt("page") + 1}  ${row.optString("title")}") { go("page", row.optInt("page")) }
                }
                BarButton("Remove bookmark", text = "×") { app.panel("bookmark_remove", index) }
            }
        }
    }
}

@Composable
private fun SearchResults(app: InkApp, go: (String, Any?) -> Unit) {
    if (app.hits.isEmpty()) {
        Empty("Search results appear here")
        return
    }
    val list = rememberLazyListState()
    LaunchedEffect(app.hitRow) { if (app.hitRow in app.hits.indices) list.scrollToItem(app.hitRow) }
    LazyColumn(Modifier.fillMaxSize(), list) {
        itemsIndexed(app.hits) { index, hit ->
            ListRow("${hit.number}.  p. ${hit.page + 1}  ${hit.snippet.trim()}", on = index == app.hitRow) {
                go("search", index)
            }
        }
    }
}
