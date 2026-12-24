package com.inkpdf.android.session

import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

/**
 * Serializable editing operations — identical JSON shape to the desktop
 * `inkipdf/session/ops.py` so an InkPDF sidecar written on PC replays here
 * (and vice versa). The PDF is never the source of truth: every write run,
 * text replacement and annotation is an [Operation]; undo removes the last.
 */
data class Operation(
    val kind: String,
    val page: Int,
    val data: JSONObject,
    val id: String = UUID.randomUUID().toString().replace("-", ""),
    val created: Double = System.currentTimeMillis() / 1000.0,
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("id", id); put("kind", kind); put("page", page)
        put("created", created); put("data", data)
    }

    companion object {
        fun fromJson(raw: JSONObject): Operation = Operation(
            kind = raw.optString("kind"),
            page = raw.optInt("page", 0),
            data = raw.optJSONObject("data") ?: JSONObject(),
            id = raw.optString("id").ifBlank { UUID.randomUUID().toString().replace("-", "") },
            created = raw.optDouble("created", System.currentTimeMillis() / 1000.0),
        )
    }

    // -- typed accessors over `data` (mirror the Python dataclass fields) --
    fun str(key: String, def: String = "") = data.optString(key, def)
    fun bool(key: String, def: Boolean = false) = data.optBoolean(key, def)
    fun dbl(key: String, def: Double = 0.0) = data.optDouble(key, def)
    fun int(key: String, def: Int = 0) = data.optInt(key, def)
    fun arr(key: String): JSONArray? = data.optJSONArray(key)
    fun rgb(key: String, def: Triple<Int, Int, Int> = Triple(0, 0, 0)): Triple<Int, Int, Int> {
        val a = data.optJSONArray(key) ?: return def
        return Triple(a.optInt(0, def.first), a.optInt(1, def.second), a.optInt(2, def.third))
    }
}

/** Line map for a write op: keys text/x/y/size exactly as the PC commits them. */
data class WriteLine(val text: String, val x: Float, val y: Float, val size: Float)

fun writeOp(
    page: Int,
    lines: List<WriteLine>,
    fontfile: String?,
    fontname: String,
    color: Triple<Int, Int, Int>,
    opacity: Float = 1f,
    rotation: Int = 0,
    realism: Boolean = false,
    seed: Int = 0,
    bold: Boolean = false,
    italic: Boolean = false,
    underline: Boolean = false,
    strikeout: Boolean = false,
    highlight: String = "",
    align: String = "left",
    lineSpacing: Float = 1f,
    sourceText: String? = null,
    boxX0: Float? = null,
    boxX1: Float? = null,
): Operation {
    val arr = JSONArray()
    lines.forEach { l ->
        arr.put(JSONObject().apply {
            put("text", l.text); put("x", l.x.toDouble()); put("y", l.y.toDouble()); put("size", l.size.toDouble())
        })
    }
    val d = JSONObject().apply {
        put("lines", arr)
        put("fontfile", fontfile ?: JSONObject.NULL)
        put("fontname", fontname)
        put("color", JSONArray(listOf(color.first, color.second, color.third)))
        put("opacity", opacity.toDouble())
        put("rotation", rotation)
        put("realism", realism)
        put("seed", seed)
        if (bold) put("bold", true)
        if (italic) put("italic", true)
        if (underline) put("underline", true)
        if (strikeout) put("strikeout", true)
        if (highlight.isNotEmpty()) put("highlight", highlight)
        if (align != "left") put("align", align)
        if (kotlin.math.abs(lineSpacing - 1f) > 1e-3f) put("line_spacing", lineSpacing.toDouble())
        if (sourceText != null) put("source_text", sourceText)
        if (boxX0 != null) put("box_x0", boxX0.toDouble())
        if (boxX1 != null) put("box_x1", boxX1.toDouble())
    }
    return Operation("write", page, d)
}

fun rewriteOp(targetId: String, base: Operation, lines: List<WriteLine>, newSize: Float? = null): Operation {
    val src = base.data
    val op = writeOp(
        page = base.page,
        lines = lines,
        fontfile = if (src.isNull("fontfile")) null else src.optString("fontfile"),
        fontname = src.optString("fontname", "Caveat"),
        color = base.rgb("color"),
        opacity = src.optDouble("opacity", 1.0).toFloat(),
        rotation = src.optInt("rotation", 0),
        realism = src.optBoolean("realism", false),
        seed = src.optInt("seed", 0),
        bold = src.optBoolean("bold", false),
        italic = src.optBoolean("italic", false),
        underline = src.optBoolean("underline", false),
        strikeout = src.optBoolean("strikeout", false),
        highlight = src.optString("highlight", ""),
        align = src.optString("align", "left"),
        lineSpacing = src.optDouble("line_spacing", 1.0).toFloat(),
        sourceText = src.optString("source_text").ifBlank { null },
        boxX0 = if (src.has("box_x0")) src.optDouble("box_x0").toFloat() else null,
        boxX1 = if (src.has("box_x1")) src.optDouble("box_x1").toFloat() else null,
    )
    val kind = "rewrite"
    val d = op.data
    d.put("target", targetId)
    if (newSize != null) {
        // restyle/resize paths in the PC app scale every line's size
        val la = d.optJSONArray("lines") ?: JSONArray()
        for (i in 0 until la.length()) la.optJSONObject(i)?.put("size", newSize.toDouble())
    }
    return Operation(kind, op.page, d)
}

fun editOp(
    page: Int,
    oldText: String,
    newText: String,
    bbox: FloatArray,
    origin: Pair<Float, Float>,
    fontfile: String?,
    fontname: String,
    size: Float,
    color: Triple<Int, Int, Int>,
    background: Triple<Int, Int, Int>,
    rotation: Int,
    bold: Boolean = false,
    italic: Boolean = false,
    charSpacing: Float = 0f,
): Operation {
    val d = JSONObject().apply {
        put("old_text", oldText); put("new_text", newText)
        put("bbox", JSONArray(bbox.map { it.toDouble() }))
        put("origin", JSONArray(listOf(origin.first.toDouble(), origin.second.toDouble())))
        put("fontfile", fontfile ?: JSONObject.NULL)
        put("fontname", fontname); put("size", size.toDouble())
        put("color", JSONArray(listOf(color.first, color.second, color.third)))
        put("background", JSONArray(listOf(background.first, background.second, background.third)))
        put("rotation", rotation); put("bold", bold); put("italic", italic)
        put("char_spacing", charSpacing.toDouble())
    }
    return Operation("edit_text", page, d)
}

fun formOp(page: Int, values: Map<String, Any>): Operation {
    val v = JSONObject()
    values.forEach { (k, value) ->
        when (value) {
            is Boolean -> v.put(k, value)
            else -> v.put(k, value.toString())
        }
    }
    return Operation("form", page, JSONObject().put("values", v))
}

fun annotOp(page: Int, subtype: String, data: JSONObject = JSONObject()): Operation {
    data.put("subtype", subtype)
    return Operation("annot", page, data)
}

fun annotModifyOp(page: Int, targetId: String, changes: JSONObject): Operation {
    changes.put("target", targetId)
    return Operation("modify_annot", page, changes)
}

fun annotDeleteOp(page: Int, targetId: String): Operation =
    Operation("delete_annot", page, JSONObject().put("target", targetId))

fun pageInsertOp(index: Int, count: Int, width: Float, height: Float, grid: JSONObject): Operation =
    Operation("page_insert", index, JSONObject().apply {
        put("count", count); put("width", width.toDouble()); put("height", height.toDouble()); put("grid", grid)
    })

fun pageDeleteOp(pages: List<Int>): Operation {
    val sorted = pages.distinct().sorted()
    return Operation("page_delete", sorted.firstOrNull() ?: 0,
        JSONObject().put("pages", JSONArray(sorted)))
}

fun pageRotateOp(pages: List<Int>, degrees: Int): Operation =
    Operation("page_rotate", pages.firstOrNull() ?: 0, JSONObject().apply {
        put("pages", JSONArray(pages.sorted())); put("degrees", degrees)
    })

fun ocrOp(page: Int, items: List<JSONObject>): Operation =
    Operation("ocr", page, JSONObject().put("items", JSONArray(items)))

/**
 * Map every content op id to its page in the *current* page structure.
 * Ops store creation-time page numbers so replay stays correct; inserts and
 * deletes later in the stack shift/remove those pages (port of Python).
 */
fun currentPageMap(ops: List<Operation>): Map<String, Int?> {
    val result = mutableMapOf<String, Int?>()
    for (op in ops) {
        when (op.kind) {
            "page_insert" -> {
                val index = maxOf(0, op.page)
                val count = maxOf(0, op.int("count", 1))
                for (id in result.keys.toList()) {
                    val p = result[id]
                    if (p != null && p >= index) result[id] = p + count
                }
            }
            "page_delete" -> {
                val deleted = op.arr("pages")?.let { a -> (0 until a.length()).map { a.optInt(it) }.toSet() } ?: emptySet()
                for (id in result.keys.toList()) {
                    val p = result[id] ?: continue
                    result[id] = if (p in deleted) null else p - deleted.count { it < p }
                }
            }
            "page_rotate" -> Unit
            else -> result[op.id] = op.page
        }
    }
    return result
}

/**
 * Ops that actually paint: a write op superseded by a later rewrite (its id
 * is the rewrite's target) is dropped — the desktop worker's `_effective_ops`.
 */
fun effectiveOps(ops: List<Operation>): List<Operation> {
    val replaced = ops.filter { it.kind == "rewrite" }
        .map { it.data.optString("target", "") }.toSet()
    return ops.filter { it.id !in replaced }
}

/** Currently-live write ops (rewrite chains resolved), as in document_tab. */
fun activeWriteOps(ops: List<Operation>): List<Operation> {
    val current = mutableListOf<Operation>()
    for (op in ops) {
        when (op.kind) {
            "write" -> current.add(op)
            "rewrite" -> {
                val target = op.data.optString("target", "")
                current.removeAll { it.id == target }
                current.add(op)
            }
        }
    }
    return current.filter { (it.data.optJSONArray("lines")?.length() ?: 0) > 0 }
}

/** Small explicit undo/redo stack over operations (port of session/undo.py). */
class UndoStack(initial: List<Operation> = emptyList()) {
    val ops: MutableList<Operation> = initial.toMutableList()
    val redoOps: MutableList<Operation> = mutableListOf()
    val canUndo get() = ops.isNotEmpty()
    val canRedo get() = redoOps.isNotEmpty()
    fun push(op: Operation) { ops.add(op); redoOps.clear() }
    fun undo(): Operation? { if (ops.isEmpty()) return null; val op = ops.removeAt(ops.lastIndex); redoOps.add(op); return op }
    fun redo(): Operation? { if (redoOps.isEmpty()) return null; val op = redoOps.removeAt(redoOps.lastIndex); ops.add(op); return op }
    fun clear() { ops.clear(); redoOps.clear() }
    fun replaceAll(newOps: List<Operation>) { ops.clear(); ops.addAll(newOps); redoOps.clear() }
}
