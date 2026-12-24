package com.inkpdf.android.pdf

import android.content.Context
import com.tom_roush.pdfbox.cos.COSArray
import com.tom_roush.pdfbox.cos.COSDictionary
import com.tom_roush.pdfbox.cos.COSFloat
import com.tom_roush.pdfbox.cos.COSName
import com.tom_roush.pdfbox.cos.COSString
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.pdmodel.PDPage
import com.tom_roush.pdfbox.pdmodel.PDPageContentStream
import com.tom_roush.pdfbox.pdmodel.common.PDRectangle
import com.tom_roush.pdfbox.pdmodel.font.PDFont
import com.tom_roush.pdfbox.pdmodel.font.PDType0Font
import com.tom_roush.pdfbox.pdmodel.font.PDType1Font
import com.tom_roush.pdfbox.pdmodel.graphics.color.PDColor
import com.tom_roush.pdfbox.pdmodel.graphics.color.PDDeviceRGB
import com.tom_roush.pdfbox.pdmodel.graphics.state.PDExtendedGraphicsState
import com.tom_roush.pdfbox.pdmodel.graphics.state.RenderingMode
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotation
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationLine
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationMarkup
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationSquareCircle
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationText
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAnnotationTextMarkup
import com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDBorderStyleDictionary
import com.tom_roush.pdfbox.util.Matrix
import com.inkpdf.android.session.Operation
import com.inkpdf.android.session.WriteLine
import com.inkpdf.android.session.currentPageMap
import org.json.JSONArray
import java.io.File
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

fun rgb01(c: Triple<Int, Int, Int>): FloatArray =
    floatArrayOf(c.first / 255f, c.second / 255f, c.third / 255f)

fun pdColor(c: Triple<Int, Int, Int>): PDColor = PDColor(rgb01(c), PDDeviceRGB.INSTANCE)

fun hexToRgb(hex: String): Triple<Int, Int, Int>? {
    val clean = hex.trim().removePrefix("#")
    if (clean.length != 6) return null
    return try {
        Triple(clean.substring(0, 2).toInt(16), clean.substring(2, 4).toInt(16), clean.substring(4, 6).toInt(16))
    } catch (_: Exception) { null }
}

fun rgbToHex(c: Triple<Int, Int, Int>): String = "#%02x%02x%02x".format(c.first, c.second, c.third)

fun pageInfoOf(doc: PDDocument, index: Int): PageInfo {
    val page = doc.pages.get(index)
    val crop = page.cropBox
    val rot = ((page.rotation % 360) + 360) % 360
    return PageInfo(index, crop.width, crop.height, crop.lowerLeftX, crop.lowerLeftY, rot)
}

fun allPageInfos(doc: PDDocument): List<PageInfo> = (0 until doc.numberOfPages).map { pageInfoOf(doc, it) }

/**
 * Applies InkPDF operations to a PDFBox document — the Android counterpart of
 * `pdf_ops.apply_operation`. Geometry in ops is display space (y down);
 * everything here converts to PDF user space (y up) via [PageInfo].
 */
class OpsApplier(
    private val context: Context,
    private val doc: PDDocument,
) {
    // op-id -> annotation objects created by annot ops during this build
    val annotMap: MutableMap<String, MutableList<PDAnnotation>> = mutableMapOf()
    // "orig:<n>" -> (page, annotation) snapshot of the base doc, taken before ops
    val origAnnots: MutableList<Pair<Int, PDAnnotation>> = mutableListOf()
    private val fontCache = mutableMapOf<String, PDFont>()

    init {
        doc.pages.forEachIndexed { pageIdx, page ->
            try {
                page.annotations.forEach { origAnnots.add(pageIdx to it) }
            } catch (_: Exception) { }
        }
    }

    fun apply(op: Operation) {
        when (op.kind) {
            "write", "rewrite" -> applyWrite(op)
            "edit_text" -> applyEdit(op)
            "form" -> applyForm(op)
            "ocr" -> applyOcr(op)
            "annot" -> applyAnnot(op, forcedId = op.id)
            "modify_annot" -> applyModify(op)
            "delete_annot" -> applyDelete(op)
            "page_insert" -> insertPages(op)
            "page_delete" -> deletePages(op)
            "page_rotate" -> rotatePages(op)
        }
    }

    // -- fonts ------------------------------------------------------------
    fun fontFor(fontfile: String?, fontname: String, bold: Boolean = false, italic: Boolean = false): PDFont {
        val asset = fontfile?.substringAfterLast('/')?.substringAfterLast('\\')
        val key = "${asset ?: ""}|$fontname|$bold|$italic"
        fontCache[key]?.let { return it }
        var font: PDFont? = null
        if (!asset.isNullOrBlank()) {
            try {
                context.assets.open("handwriting/$asset").use { input ->
                    font = PDType0Font.load(doc, input)
                }
            } catch (_: Exception) {
                font = null
            }
        }
        if (font == null) {
            val low = fontname.lowercase()
            font = when {
                listOf("courier", "mono", "consol").any { it in low } -> when {
                    bold && italic -> PDType1Font.COURIER_BOLD_OBLIQUE
                    bold -> PDType1Font.COURIER_BOLD
                    italic -> PDType1Font.COURIER_OBLIQUE
                    else -> PDType1Font.COURIER
                }
                listOf("times", "serif", "georgia", "garamond").any { it in low } -> when {
                    bold && italic -> PDType1Font.TIMES_BOLD_ITALIC
                    bold -> PDType1Font.TIMES_BOLD
                    italic -> PDType1Font.TIMES_ITALIC
                    else -> PDType1Font.TIMES_ROMAN
                }
                else -> when {
                    bold && italic -> PDType1Font.HELVETICA_BOLD_OBLIQUE
                    bold -> PDType1Font.HELVETICA_BOLD
                    italic -> PDType1Font.HELVETICA_OBLIQUE
                    else -> PDType1Font.HELVETICA
                }
            }
        }
        fontCache[key] = font!!
        return font!!
    }

    fun textWidth(font: PDFont, text: String, size: Float): Float =
        try { font.getStringWidth(text).toFloat() / 1000f * size } catch (_: Exception) { text.length * size * 0.5f }

    // -- low-level drawing in display space -------------------------------
    private fun userRect(info: PageInfo, x: Float, y: Float, w: Float, h: Float): FloatArray =
        info.displayRectToUserRect(x, y, w, h)

    private fun fillRect(cs: PDPageContentStream, info: PageInfo, x: Float, y: Float, w: Float, h: Float,
                         color: Triple<Int, Int, Int>, alpha: Float = 1f) {
        val u = userRect(info, x, y, w, h)
        cs.saveGraphicsState()
        if (alpha < 1f) {
            val gs = PDExtendedGraphicsState()
            gs.nonStrokingAlphaConstant = alpha
            gs.strokingAlphaConstant = alpha
            cs.setGraphicsStateParameters(gs)
        }
        cs.setNonStrokingColor(rgb01(color))
        cs.fillRect(u[0] + info.cropX, u[1] + info.cropY, u[2], u[3])
        cs.restoreGraphicsState()
    }

    private fun strokeLine(cs: PDPageContentStream, info: PageInfo, x1: Float, y1: Float, x2: Float, y2: Float,
                           color: Triple<Int, Int, Int>, widthPt: Float, alpha: Float = 1f) {
        val (ux1, uy1) = info.displayToUser(x1, y1)
        val (ux2, uy2) = info.displayToUser(x2, y2)
        cs.saveGraphicsState()
        if (alpha < 1f) {
            val gs = PDExtendedGraphicsState()
            gs.nonStrokingAlphaConstant = alpha
            gs.strokingAlphaConstant = alpha
            cs.setGraphicsStateParameters(gs)
        }
        cs.setStrokingColor(rgb01(color))
        cs.setLineWidth(widthPt)
        cs.moveTo(ux1 + info.cropX, uy1 + info.cropY)
        cs.lineTo(ux2 + info.cropX, uy2 + info.cropY)
        cs.stroke()
        cs.restoreGraphicsState()
    }

    /** Text matrix placing glyphs upright-as-displayed, per page rotation. */
    private fun textMatrix(info: PageInfo, dx: Float, dy: Float, slant: Float = 0f): Matrix {
        // glyph-right (a,b) and glyph-up (c,d) expressed in user space
        val parts = when (info.rotation) {
            90 -> listOf(0f, 1f, -1f, 0f, dy, dx)
            180 -> listOf(-1f, 0f, 0f, -1f, info.userW - dx, dy)
            270 -> listOf(0f, -1f, 1f, 0f, info.userW - dy, info.userH - dx)
            else -> listOf(1f, 0f, 0f, 1f, dx, info.userH - dy)
        }
        val a = parts[0]; val b = parts[1]; val c0 = parts[2]; val d0 = parts[3]
        val ox = parts[4]; val oy = parts[5]
        val c = c0 + slant * a
        val d = d0 + slant * b
        return Matrix(a, b, c, d, ox + info.cropX, oy + info.cropY)
    }

    /**
     * Show one line of text at display baseline origin (x, y).
     * Mirrors pdf_ops.insert_line_text: bold = fill+stroke (render mode 2),
     * italic = shear 0.22 for embedded fonts (Type1 fonts use oblique faces).
     */
    fun drawTextLine(
        cs: PDPageContentStream,
        info: PageInfo,
        text: String,
        x: Float,
        y: Float,
        font: PDFont,
        size: Float,
        color: Triple<Int, Int, Int>,
        opacity: Float = 1f,
        bold: Boolean = false,
        italic: Boolean = false,
        charSpacing: Float = 0f,
        hscale: Float = 1f,
        renderingMode: RenderingMode = RenderingMode.FILL,
    ) {
        if (text.isEmpty()) return
        val slant = if (italic && font is PDType0Font) 0.22f else 0f
        cs.saveGraphicsState()
        if (opacity < 1f) {
            val gs = PDExtendedGraphicsState()
            gs.nonStrokingAlphaConstant = opacity
            gs.strokingAlphaConstant = opacity
            cs.setGraphicsStateParameters(gs)
        }
        cs.setNonStrokingColor(rgb01(color))
        cs.setStrokingColor(rgb01(color))
        if (bold && renderingMode == RenderingMode.FILL) {
            cs.setRenderingMode(RenderingMode.FILL_STROKE)
            cs.setLineWidth(max(0.4f, size * 0.045f))
        } else if (renderingMode != RenderingMode.FILL) {
            cs.setRenderingMode(renderingMode)
        }
        cs.beginText()
        cs.setFont(font, size)
        if (abs(charSpacing) > 0.001f) cs.setCharacterSpacing(charSpacing)
        if (abs(hscale - 1f) < 0.001f && abs(charSpacing) < 0.001f) {
            cs.setTextMatrix(textMatrix(info, x, y, slant))
            cs.showText(text)
        } else {
            // per-character placement with horizontal compression (edit_text path)
            var cx = x
            for (ch in text) {
                val s = ch.toString()
                cs.setTextMatrix(textMatrix(info, cx, y, slant))
                cs.showText(s)
                cx += textWidth(font, s, size) * hscale + charSpacing
            }
        }
        cs.endText()
        cs.restoreGraphicsState()
    }

    // -- write ------------------------------------------------------------
    private fun applyWrite(op: Operation) {
        val pageIdx = op.page
        if (pageIdx !in 0 until doc.numberOfPages) return
        val page = doc.pages.get(pageIdx)
        val info = pageInfoOf(doc, pageIdx)
        val data = op.data
        val linesArr = data.optJSONArray("lines") ?: return
        val lines = (0 until linesArr.length()).mapNotNull { i ->
            val o = linesArr.optJSONObject(i) ?: return@mapNotNull null
            val text = o.optString("text")
            if (text.isEmpty()) null else WriteLine(text, o.optDouble("x").toFloat(), o.optDouble("y").toFloat(), o.optDouble("size", 12.0).toFloat())
        }
        if (lines.isEmpty()) return
        val fontfile = if (data.isNull("fontfile")) null else data.optString("fontfile").ifBlank { null }
        val fontname = data.optString("fontname", "Caveat")
        val bold = data.optBoolean("bold", false)
        val italic = data.optBoolean("italic", false)
        val underline = data.optBoolean("underline", false)
        val strikeout = data.optBoolean("strikeout", false)
        val color = op.rgb("color")
        val opacity = data.optDouble("opacity", 1.0).toFloat()
        val realism = data.optBoolean("realism", false)
        val seed = data.optInt("seed", 0)
        val font = fontFor(fontfile, fontname, bold = false, italic = false)
        val hlHex = data.optString("highlight", "")
        val hlRgb = if (hlHex.isNotEmpty()) hexToRgb(hlHex) else null

        PDPageContentStream(doc, page, PDPageContentStream.AppendMode.APPEND, true, true).use { cs ->
            // highlight / whiteout shading first (widths per pdf_ops._draw_write_decorations)
            if (hlRgb != null) {
                val alpha = if (hlHex.equals("#ffffff", true)) 1f else 0.55f
                for (line in lines) {
                    val w = textWidth(font, line.text, line.size)
                    fillRect(cs, info, line.x - 2f, line.y - line.size * 0.88f, w + 4f, line.size * 1.15f, hlRgb, alpha)
                }
            }
            val rng = java.util.Random((seed.takeIf { it != 0 } ?: 1).toLong())
            for (line in lines) {
                if (!realism) {
                    drawTextLine(cs, info, line.text, line.x, line.y, font, line.size, color, opacity, bold, italic)
                } else {
                    // per-token jitter exactly like pdf_ops._write_lines (seeded)
                    var cx = line.x
                    line.text.split(Regex("(?<=\\s)|(?=\\s)")).filter { it.isNotEmpty() }.forEach { token ->
                        if (token.isBlank()) {
                            cx += textWidth(font, token, line.size)
                        } else {
                            val fs = line.size * (1f + rng.nextFloat() * 0.04f - 0.02f)
                            val px = cx + (rng.nextFloat() * 0.7f - 0.35f)
                            val py = line.y + (rng.nextFloat() * 1.1f - 0.55f)
                            val jc = Triple(
                                (color.first + (rng.nextInt(13) - 6)).coerceIn(0, 255),
                                (color.second + (rng.nextInt(13) - 6)).coerceIn(0, 255),
                                (color.third + (rng.nextInt(13) - 6)).coerceIn(0, 255),
                            )
                            drawTextLine(cs, info, token, px, py, font, fs, jc, opacity, bold, italic)
                            cx += textWidth(font, token, fs) + (rng.nextFloat() * 0.5f - 0.25f)
                        }
                    }
                }
            }
            if (underline || strikeout) {
                for (line in lines) {
                    val w = textWidth(font, line.text, line.size)
                    val sw = max(0.75f, line.size * 0.065f)
                    if (underline) strokeLine(cs, info, line.x, line.y + line.size * 0.14f, line.x + w, line.y + line.size * 0.14f, color, sw, opacity)
                    if (strikeout) strokeLine(cs, info, line.x, line.y - line.size * 0.30f, line.x + w, line.y - line.size * 0.30f, color, sw, opacity)
                }
            }
        }
    }

    // -- edit text ----------------------------------------------------------
    private fun applyEdit(op: Operation) {
        val pageIdx = op.page
        if (pageIdx !in 0 until doc.numberOfPages) return
        val page = doc.pages.get(pageIdx)
        val info = pageInfoOf(doc, pageIdx)
        val data = op.data
        val bbox = data.optJSONArray("bbox") ?: return
        val bx0 = bbox.optDouble(0).toFloat(); val by0 = bbox.optDouble(1).toFloat()
        val bx1 = bbox.optDouble(2).toFloat(); val by1 = bbox.optDouble(3).toFloat()
        val bg = op.rgb("background", Triple(255, 255, 255))
        val newText = data.optString("new_text", "")
        val fontfile = if (data.isNull("fontfile")) null else data.optString("fontfile").ifBlank { null }
        val fontname = data.optString("fontname", "helv")
        val size = data.optDouble("size", 11.0).toFloat()
        val color = op.rgb("color")
        val bold = data.optBoolean("bold", false)
        val italic = data.optBoolean("italic", false)
        val font = fontFor(fontfile, fontname, bold, italic)

        PDPageContentStream(doc, page, PDPageContentStream.AppendMode.APPEND, true, true).use { cs ->
            // Phone adaptation of the PC redaction: paint the resolved page
            // background over the old glyphs (paper-whiteout), then write the
            // replacement at the original baseline. Visually identical; the
            // masked glyphs remain in the text layer underneath.
            fillRect(cs, info, bx0, by0, bx1 - bx0, by1 - by0, bg, 1f)
            if (newText.isNotEmpty()) {
                val origin = data.optJSONArray("origin")
                val ox = origin?.optDouble(0)?.toFloat() ?: bx0
                val oy = origin?.optDouble(1)?.toFloat() ?: by1
                val available = max(1f, abs(bx1 - bx0))
                val baseWidth = textWidth(font, newText, size)
                var spacing = data.optDouble("char_spacing", 0.0).toFloat()
                if (baseWidth > available && newText.length > 1) {
                    spacing = max(-0.06f * size, (available - baseWidth) / max(1, newText.length - 1))
                }
                val widthAfter = baseWidth + spacing * max(0, newText.length - 1)
                var hscale = 1f
                if (widthAfter > available) hscale = max(0.92f, available / max(1f, widthAfter))
                drawTextLine(cs, info, newText, ox, oy, font, size, color, 1f, bold, italic, spacing, hscale)
            }
        }
    }

    // -- ocr invisible layer --------------------------------------------------
    private fun applyOcr(op: Operation) {
        val pageIdx = op.page
        if (pageIdx !in 0 until doc.numberOfPages) return
        val page = doc.pages.get(pageIdx)
        val info = pageInfoOf(doc, pageIdx)
        val items = op.data.optJSONArray("items") ?: return
        PDPageContentStream(doc, page, PDPageContentStream.AppendMode.APPEND, true, true).use { cs ->
            for (i in 0 until items.length()) {
                val it = items.optJSONObject(i) ?: continue
                val text = it.optString("text"); if (text.isBlank()) continue
                drawTextLine(
                    cs, info, text,
                    it.optDouble("x").toFloat(), it.optDouble("y").toFloat(),
                    PDType1Font.HELVETICA, it.optDouble("size", 8.0).toFloat(),
                    Triple(0, 0, 0), 1f, renderingMode = RenderingMode.NEITHER,
                )
            }
        }
    }

    // -- forms ------------------------------------------------------------------
    private fun applyForm(op: Operation) {
        val values = op.data.optJSONObject("values") ?: return
        try {
            val acro = doc.documentCatalog.acroForm ?: return
            values.keys().forEach { name ->
                try {
                    val field = acro.getField(name) ?: return@forEach
                    when (val v = values.get(name)) {
                        is Boolean -> field.setValue(if (v) "Yes" else "Off")
                        else -> field.setValue(v.toString())
                    }
                } catch (_: Exception) { }
            }
            acro.needAppearances = true
        } catch (_: Exception) { }
    }

    // -- annotations -------------------------------------------------------------
    private fun addAnnot(page: PDPage, annot: PDAnnotation, mapId: String) {
        try {
            val list = page.annotations.toMutableList()
            list.add(annot)
            page.setAnnotations(list)
        } catch (_: Exception) {
            val dict = page.cosObject
            var arr = dict.getItem(COSName.getPDFName("Annots")) as? COSArray
            if (arr == null) {
                arr = COSArray()
                dict.setItem(COSName.getPDFName("Annots"), arr)
            }
            arr.add(annot.cosObject)
        }
        annotMap.getOrPut(mapId) { mutableListOf() }.add(annot)
    }

    private fun removeAnnot(pageIdx: Int, annot: PDAnnotation) {
        if (pageIdx !in 0 until doc.numberOfPages) return
        try {
            val page = doc.pages.get(pageIdx)
            val list = page.annotations.filterNot { it.cosObject === annot.cosObject }
            page.setAnnotations(list)
        } catch (_: Exception) { }
    }

    private fun styleAnnot(annot: PDAnnotation, data: org.json.JSONObject) {
        val subtype = data.optString("subtype", "")
        val color = data.optJSONArray("color")?.let {
            Triple(it.optInt(0), it.optInt(1), it.optInt(2))
        }
        if (color != null && subtype != "FreeText") {
            try { annot.color = pdColor(color) } catch (_: Exception) { }
        }
        val opacity = if (data.has("opacity")) data.optDouble("opacity", 1.0).toFloat()
            else if (subtype == "Highlight") 0.4f else 1f
        try {
            if (annot is PDAnnotationMarkup) annot.constantOpacity = opacity.coerceIn(0.05f, 1f)
        } catch (_: Exception) { }
        try { annot.contents = data.optString("content", "") } catch (_: Exception) { }
        if (data.has("width") && subtype !in listOf("FreeText", "Stamp", "Text")) {
            try {
                val bs = PDBorderStyleDictionary()
                bs.style = PDBorderStyleDictionary.STYLE_SOLID
                bs.width = data.optDouble("width", 1.0).toFloat()
                (annot as? PDAnnotationMarkup)?.borderStyle = bs
            } catch (_: Exception) { }
        }
    }

    fun rectJson(data: org.json.JSONObject): FloatArray? {
        val r = data.optJSONArray("rect") ?: return null
        if (r.length() < 4) return null
        return floatArrayOf(r.optDouble(0).toFloat(), r.optDouble(1).toFloat(), r.optDouble(2).toFloat(), r.optDouble(3).toFloat())
    }

    fun userRectArr(info: PageInfo, r: FloatArray): PDRectangle {
        val u = info.displayRectToUserRect(r[0], r[1], r[2] - r[0], r[3] - r[1])
        return PDRectangle(u[0] + info.cropX, u[1] + info.cropY, u[2], u[3])
    }

    fun applyAnnot(op: Operation, forcedId: String = op.id) {
        val pageIdx = op.page
        if (pageIdx !in 0 until doc.numberOfPages) return
        val page = doc.pages.get(pageIdx)
        val info = pageInfoOf(doc, pageIdx)
        val data = op.data
        val subtype = data.optString("subtype", "Highlight")
        val color = data.optJSONArray("color")?.let { Triple(it.optInt(0), it.optInt(1), it.optInt(2)) }
            ?: Triple(255, 220, 0)

        val annot: PDAnnotation? = when (subtype) {
            "Highlight", "Underline", "StrikeOut", "Squiggly" -> {
                val a = PDAnnotationTextMarkup(when (subtype) {
                    "Underline" -> PDAnnotationTextMarkup.SUB_TYPE_UNDERLINE
                    "StrikeOut" -> PDAnnotationTextMarkup.SUB_TYPE_STRIKEOUT
                    "Squiggly" -> PDAnnotationTextMarkup.SUB_TYPE_SQUIGGLY
                    else -> PDAnnotationTextMarkup.SUB_TYPE_HIGHLIGHT
                })
                val quadsArr = data.optJSONArray("quads")
                val pts = mutableListOf<Float>()
                var union: FloatArray? = null
                fun addQuad(q: FloatArray) {
                    // display TL,TR,BL,BR -> user points in PDF quad order
                    val corners = listOf(
                        q[0] to q[1], q[2] to q[1], q[0] to q[3], q[2] to q[3],
                    )
                    corners.forEach { (dx, dy) ->
                        val (ux, uy) = info.displayToUser(dx, dy)
                        pts.add(ux + info.cropX); pts.add(uy + info.cropY)
                    }
                    union = if (union == null) q.copyOf() else floatArrayOf(
                        min(union!![0], q[0]), min(union!![1], q[1]),
                        max(union!![2], q[2]), max(union!![3], q[3]),
                    )
                }
                if (quadsArr != null) {
                    for (i in 0 until quadsArr.length()) {
                        val q = quadsArr.optJSONArray(i) ?: continue
                        if (q.length() >= 4) addQuad(floatArrayOf(
                            q.optDouble(0).toFloat(), q.optDouble(1).toFloat(),
                            q.optDouble(2).toFloat(), q.optDouble(3).toFloat()))
                    }
                }
                if (pts.isEmpty()) {
                    rectJson(data)?.let { addQuad(it) }
                }
                if (pts.isEmpty()) null else {
                    a.setQuadPoints(pts.toFloatArray())
                    union?.let { a.rectangle = userRectArr(info, it) }
                    a
                }
            }
            "Text" -> {
                val point = data.optJSONArray("point") ?: JSONArray(listOf(0, 0))
                val a = PDAnnotationText()
                val (ux, uy) = info.displayToUser(point.optDouble(0).toFloat(), point.optDouble(1).toFloat())
                a.rectangle = PDRectangle(ux + info.cropX, uy + info.cropY - 18f, 18f, 18f)
                a.titlePopup = data.optString("title", "InkPDF")
                a.setOpen(false)
                a
            }
            "FreeText" -> {
                val r = rectJson(data) ?: return
                val a = PDAnnotationMarkup()
                a.cosObject.setItem(COSName.getPDFName("Subtype"), COSName.getPDFName("FreeText"))
                a.rectangle = userRectArr(info, r)
                buildFreeTextAppearance(page, info, r, data, a)
                styleAnnot(a, data)
                // fill bg was applied via appearance; skip generic color set
                a.cosObject.setItem(COSName.getPDFName("InkPDFOp"), COSString(forcedId))
                addAnnot(page, a, forcedId)
                null
            }
            "Ink" -> {
                val a = PDAnnotationMarkup()
                a.cosObject.setItem(COSName.getPDFName("Subtype"), COSName.getPDFName("Ink"))
                val inkList = COSArray()
                var minX = Float.MAX_VALUE; var minY = Float.MAX_VALUE
                var maxX = -Float.MAX_VALUE; var maxY = -Float.MAX_VALUE
                val strokes = data.optJSONArray("strokes") ?: JSONArray()
                for (s in 0 until strokes.length()) {
                    val stroke = strokes.optJSONArray(s) ?: continue
                    val arr = COSArray()
                    for (p in 0 until stroke.length()) {
                        val pt = stroke.optJSONArray(p) ?: continue
                        val (ux, uy) = info.displayToUser(pt.optDouble(0).toFloat(), pt.optDouble(1).toFloat())
                        val px = ux + info.cropX; val py = uy + info.cropY
                        arr.add(COSFloat(px)); arr.add(COSFloat(py))
                        minX = min(minX, px); minY = min(minY, py)
                        maxX = max(maxX, px); maxY = max(maxY, py)
                    }
                    if (arr.size() > 0) inkList.add(arr)
                }
                if (minX == Float.MAX_VALUE) null else {
                    a.cosObject.setItem(COSName.getPDFName("InkList"), inkList)
                    a.rectangle = PDRectangle(minX - 2f, minY - 2f, (maxX - minX) + 4f, (maxY - minY) + 4f)
                    a
                }
            }
            "Line" -> {
                val p1 = data.optJSONArray("p1") ?: return
                val p2 = data.optJSONArray("p2") ?: return
                val a = PDAnnotationLine()
                val (x1, y1) = info.displayToUser(p1.optDouble(0).toFloat(), p1.optDouble(1).toFloat())
                val (x2, y2) = info.displayToUser(p2.optDouble(0).toFloat(), p2.optDouble(1).toFloat())
                a.setLine(floatArrayOf(x1 + info.cropX, y1 + info.cropY, x2 + info.cropX, y2 + info.cropY))
                a.startPointEndingStyle = PDAnnotationLine.LE_NONE
                a.endPointEndingStyle = if (data.optBoolean("arrow", false)) PDAnnotationLine.LE_OPEN_ARROW else PDAnnotationLine.LE_NONE
                a
            }
            "Rect", "Ellipse" -> {
                val r = rectJson(data) ?: return
                val a = PDAnnotationSquareCircle(
                    if (subtype == "Rect") PDAnnotationSquareCircle.SUB_TYPE_SQUARE
                    else PDAnnotationSquareCircle.SUB_TYPE_CIRCLE)
                a.rectangle = userRectArr(info, r)
                a.borderStyle = PDBorderStyleDictionary().apply {
                    style = PDBorderStyleDictionary.STYLE_SOLID
                    width = data.optDouble("width", 1.5).toFloat()
                }
                a
            }
            "Stamp" -> {
                val r = rectJson(data) ?: return
                val code = data.optInt("stamp", 0)
                val label = com.inkpdf.android.tools.STAMP_KINDS.firstOrNull { it.code == code }?.label ?: "Approved"
                val a = PDAnnotationMarkup()
                a.cosObject.setItem(COSName.getPDFName("Subtype"), COSName.getPDFName("Stamp"))
                a.cosObject.setItem(COSName.getPDFName("Name"), COSName.getPDFName(label.replace(" ", "")))
                a.rectangle = userRectArr(info, r)
                buildStampAppearance(info, r, label, color, data.optDouble("opacity", 1.0).toFloat(), a)
                a.cosObject.setItem(COSName.getPDFName("InkPDFOp"), COSString(forcedId))
                addAnnot(page, a, forcedId)
                null
            }
            else -> null
        }
        if (annot != null) {
            styleAnnot(annot, data)
            annot.cosObject.setItem(COSName.getPDFName("InkPDFOp"), COSString(forcedId))
            addAnnot(page, annot, forcedId)
        }
    }

    private fun buildFreeTextAppearance(
        page: PDPage, info: PageInfo, r: FloatArray, data: org.json.JSONObject, annot: PDAnnotationMarkup,
    ) {
        try {
            val w = abs(r[2] - r[0]); val h = abs(r[3] - r[1])
            val appearance = com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAppearanceStream(doc)
            appearance.setBBox(PDRectangle(0f, 0f, w, h))
            val bg = data.optJSONArray("background")?.let { Triple(it.optInt(0), it.optInt(1), it.optInt(2)) } ?: Triple(255, 255, 255)
            val fg = data.optJSONArray("color")?.let { Triple(it.optInt(0), it.optInt(1), it.optInt(2)) } ?: Triple(0, 0, 0)
            val size = data.optDouble("fontsize", 11.0).toFloat()
            val font = PDType1Font.HELVETICA
            val resources = appearance.resources ?: com.tom_roush.pdfbox.pdmodel.PDResources().also { appearance.resources = it }
            resources.put(COSName.getPDFName("Helv"), font)
            // DA string so other readers regenerate the appearance consistently
            annot.cosObject.setItem(COSName.getPDFName("DA"),
                COSString("/Helv $size Tf ${rgb01(fg).joinToString(" ") { "%.3f".format(it) }} rg"))
            annot.cosObject.setItem(COSName.getPDFName("Q"), COSName.getPDFName("0"))
            val apDict = com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAppearanceDictionary()
            apDict.setNormalAppearance(appearance)
            annot.cosObject.setItem(COSName.getPDFName("AP"), apDict.cosObject)
            PDPageContentStream(doc, appearance).use { cs ->
                cs.setNonStrokingColor(rgb01(bg))
                cs.fillRect(0f, 0f, w, h)
                cs.setNonStrokingColor(rgb01(fg))
                cs.beginText()
                cs.setFont(font, size)
                val text = data.optString("content", "")
                val lines = wrapText(font, text, size, w - 8f)
                var ty = h - size - 4f
                for (line in lines) {
                    if (ty < size * 0.4f) break
                    cs.setTextMatrix(Matrix(1f, 0f, 0f, 1f, 4f, ty))
                    cs.showText(line)
                    ty -= size * 1.25f
                }
                cs.endText()
            }
        } catch (_: Exception) { }
    }

    private fun buildStampAppearance(
        info: PageInfo, r: FloatArray, label: String, color: Triple<Int, Int, Int>, opacity: Float,
        annot: PDAnnotationMarkup,
    ) {
        try {
            val w = abs(r[2] - r[0]); val h = abs(r[3] - r[1])
            val appearance = com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAppearanceStream(doc)
            appearance.setBBox(PDRectangle(0f, 0f, w, h))
            val resources = appearance.resources ?: com.tom_roush.pdfbox.pdmodel.PDResources().also { appearance.resources = it }
            resources.put(COSName.getPDFName("HelvB"), PDType1Font.HELVETICA_BOLD)
            val apDict = com.tom_roush.pdfbox.pdmodel.interactive.annotation.PDAppearanceDictionary()
            apDict.setNormalAppearance(appearance)
            annot.cosObject.setItem(COSName.getPDFName("AP"), apDict.cosObject)
            PDPageContentStream(doc, appearance).use { cs ->
                val gs = PDExtendedGraphicsState()
                gs.nonStrokingAlphaConstant = opacity.coerceIn(0.05f, 1f)
                gs.strokingAlphaConstant = opacity.coerceIn(0.05f, 1f)
                cs.setGraphicsStateParameters(gs)
                cs.saveGraphicsState()
                cs.transform(Matrix.getTranslateInstance(0f, 0f))
                // border box + rotated label (stamp-like, like MuPDF stamp annots)
                cs.setStrokingColor(rgb01(color))
                cs.setNonStrokingColor(rgb01(color))
                cs.setLineWidth(2f)
                cs.fillRect(1f, 1f, w - 2f, h - 2f) // placeholder replaced below by stroke-only path
                cs.restoreGraphicsState()
                cs.saveGraphicsState()
                cs.setNonStrokingColor(1f, 1f, 1f)
                cs.fillRect(3f, 3f, w - 6f, h - 6f)
                cs.restoreGraphicsState()
                cs.beginText()
                cs.setFont(PDType1Font.HELVETICA_BOLD, min(16f, h * 0.42f))
                cs.setNonStrokingColor(rgb01(color))
                val tw = try { PDType1Font.HELVETICA_BOLD.getStringWidth(label).toFloat() / 1000f * min(16f, h * 0.42f) } catch (_: Exception) { label.length * 8f }
                cs.setTextMatrix(Matrix(1f, 0f, 0f, 1f, ((w - tw) / 2f).coerceAtLeast(2f), (h - min(16f, h * 0.42f)) / 2f + 1f))
                cs.showText(label)
                cs.endText()
            }
        } catch (_: Exception) { }
    }

    private fun wrapText(font: PDFont, text: String, size: Float, maxW: Float): List<String> {
        val out = mutableListOf<String>()
        for (para in text.split("\n")) {
            var line = ""
            for (word in para.split(" ")) {
                val trial = if (line.isEmpty()) word else "$line $word"
                if (textWidth(font, trial, size) <= maxW || line.isEmpty()) line = trial else { out.add(line); line = word }
            }
            out.add(line)
        }
        return out
    }

    private fun targetsOf(targetId: String): List<Pair<Int, PDAnnotation>> {
        annotMap[targetId]?.let { list ->
            // find page per annot by scanning pages is costly; we stored only annots.
            // removeAnnot needs page: locate by searching doc pages annots identity.
            val found = mutableListOf<Pair<Int, PDAnnotation>>()
            doc.pages.forEachIndexed { idx, page ->
                try {
                    page.annotations.forEach { a ->
                        if (list.any { it.cosObject === a.cosObject }) found.add(idx to a)
                    }
                } catch (_: Exception) { }
            }
            return found
        }
        if (targetId.startsWith("orig:")) {
            val n = targetId.removePrefix("orig:").toIntOrNull() ?: return emptyList()
            origAnnots.getOrNull(n)?.let { return listOf(it) }
        }
        return emptyList()
    }

    private fun deleteTarget(targetId: String) {
        val targets = targetsOf(targetId)
        targets.forEach { (pageIdx, annot) -> removeAnnot(pageIdx, annot) }
        annotMap.remove(targetId)
    }

    private fun applyModify(op: Operation) {
        val targetId = op.data.optString("target", "")
        deleteTarget(targetId)
        val dataCopy = org.json.JSONObject(op.data.toString())
        dataCopy.remove("target")
        val newOp = Operation("annot", op.page, dataCopy, id = op.id)
        applyAnnot(newOp, forcedId = targetId.ifBlank { op.id })
        // PC bookkeeping: the replacement takes over the target's map slot.
        annotMap[targetId] = annotMap.remove(op.id) ?: mutableListOf()
    }

    private fun applyDelete(op: Operation) {
        deleteTarget(op.data.optString("target", ""))
    }

    // -- page structure ---------------------------------------------------------
    private fun insertPages(op: Operation) {
        val index = op.page.coerceIn(0, doc.numberOfPages)
        val count = op.int("count", 1).coerceIn(1, 20)
        val w = op.dbl("width", 595.0).toFloat()
        val h = op.dbl("height", 842.0).toFloat()
        val grid = op.data.optJSONObject("grid") ?: org.json.JSONObject()
        val newPages = (0 until count).map { PDPage(PDRectangle(w, h)) }
        // insert in order: each new page goes after the previous one
        var prev: PDPage? = if (index > 0 && doc.numberOfPages > 0) doc.pages.get(index - 1) else null
        for (np in newPages) {
            if (prev != null) {
                doc.pages.insertAfter(np, prev)
            } else if (doc.numberOfPages > 0) {
                doc.pages.insertBefore(np, doc.pages.get(0))
            } else {
                doc.pages.add(np)
            }
            prev = np
        }
        newPages.forEach { drawGrid(doc, it, grid) }
    }

    private fun deletePages(op: Operation) {
        if (doc.numberOfPages <= 1) return
        val pages = op.arr("pages")?.let { a -> (0 until a.length()).map { a.optInt(it) }.filter { it in 0 until doc.numberOfPages } } ?: return
        // leave at least one page (UI also enforces)
        if (pages.size >= doc.numberOfPages) return
        // offsets in ops are creation-time; replay order handles shifts (same as PC)
        pages.sortedDescending().forEach { idx ->
            try { doc.pages.remove(doc.pages.get(idx)) } catch (_: Exception) { }
        }
    }

    private fun rotatePages(op: Operation) {
        val degs = op.int("degrees", 90)
        val pages = op.arr("pages")?.let { a -> (0 until a.length()).map { a.optInt(it) } } ?: listOf(op.page)
        pages.forEach { idx ->
            if (idx in 0 until doc.numberOfPages) {
                val p = doc.pages.get(idx)
                p.rotation = ((p.rotation + degs) % 360 + 360) % 360
            }
        }
    }

    companion object {
        fun drawGrid(doc: PDDocument, page: PDPage, grid: org.json.JSONObject) {
            if (grid.length() == 0) return
            val pattern = grid.optString("pattern", "blank")
            val width = page.cropBox.width
            val height = page.cropBox.height
            val mm = 72f / 25.4f
            fun clamp(v: Float, lo: Float, hi: Float) = v.coerceIn(lo, hi)
            val spacing = clamp(grid.optDouble("spacing_mm", 5.0).toFloat(), 1.5f, 50f) * mm
            val margin = clamp(grid.optDouble("margin_mm", 10.0).toFloat(), 0f, min(width, height) / 3f) * mm
            val colorArr = grid.optJSONArray("color")
            val color = if (colorArr != null && colorArr.length() >= 3)
                Triple(colorArr.optInt(0), colorArr.optInt(1), colorArr.optInt(2)) else Triple(138, 143, 152)
            val lineWidth = clamp(grid.optDouble("line_width", 0.5).toFloat(), 0.1f, 3f)
            val left = margin; val right = width - margin
            var topD = margin; val bottomD = height - margin // display coords (y down)
            fun uy(dy: Float) = height - dy

            PDPageContentStream(doc, page, PDPageContentStream.AppendMode.APPEND, true, true).use { cs ->
                cs.saveGraphicsState()
                cs.setStrokingColor(rgb01(color))
                cs.setLineWidth(lineWidth)
                fun hline(dy: Float) {
                    cs.moveTo(left, uy(dy)); cs.lineTo(right, uy(dy))
                }
                fun vline(x: Float) {
                    cs.moveTo(x, uy(topD)); cs.lineTo(x, uy(bottomD))
                }
                when (pattern) {
                    "lined" -> {
                        var y = topD + spacing
                        while (y <= bottomD + 0.1f) { hline(y); y += spacing }
                        cs.stroke()
                    }
                    "squared" -> {
                        var y = topD
                        while (y <= bottomD + 0.1f) { hline(y); y += spacing }
                        var x = left
                        while (x <= right + 0.1f) { vline(x); x += spacing }
                        cs.stroke()
                    }
                    "dotted" -> {
                        // batched tiny filled squares = dotted rules (the PC painter
                        // uses a dash pattern; filled squares render identically)
                        cs.saveGraphicsState()
                        cs.setNonStrokingColor(rgb01(color))
                        var y = topD
                        while (y <= bottomD + 0.1f) {
                            var x = left
                            while (x <= right + 0.1f) {
                                cs.fillRect(x, uy(y) - 0.35f, 0.7f, 0.7f)
                                x += spacing
                            }
                            y += spacing
                        }
                        cs.restoreGraphicsState()
                    }
                                        "graph" -> {
                        val minor = spacing / 5f
                        val minorColor = Triple(
                            (color.first + (255 - color.first) * 0.55).toInt(),
                            (color.second + (255 - color.second) * 0.55).toInt(),
                            (color.third + (255 - color.third) * 0.55).toInt(),
                        )
                        cs.setStrokingColor(rgb01(color))
                        cs.setLineWidth(lineWidth * 0.5f)
                        var y = topD
                        while (y <= bottomD + 0.1f) { hline(y); y += minor }
                        var x = left
                        while (x <= right + 0.1f) { vline(x); x += minor }
                        cs.stroke()
                        cs.setLineWidth(lineWidth)
                        y = topD
                        while (y <= bottomD + 0.1f) { hline(y); y += spacing }
                        x = left
                        while (x <= right + 0.1f) { vline(x); x += spacing }
                        cs.stroke()
                    }
                    "staff" -> {
                        val staveGap = spacing // pattern spacing for staff is stave pitch
                        val lineGap = staveGap / 6f
                        var y = topD
                        while (y + 4f * lineGap <= bottomD) {
                            for (l in 0 until 5) hline(y + l * lineGap)
                            y += max(staveGap, 5f * lineGap)
                        }
                        cs.stroke()
                    }
                    else -> Unit
                }
                cs.restoreGraphicsState()
                if (grid.optBoolean("header", false)) {
                    val title = grid.optString("title", "").trim()
                    var row = margin
                    if (title.isNotEmpty()) {
                        val font = PDType1Font.HELVETICA_BOLD
                        val tw = try { font.getStringWidth(title).toFloat() / 1000f * 12f } catch (_: Exception) { title.length * 7f }
                        cs.saveGraphicsState()
                        cs.setNonStrokingColor(0.18f, 0.18f, 0.2f)
                        cs.beginText()
                        cs.setFont(font, 12f)
                        cs.setTextMatrix(Matrix(1f, 0f, 0f, 1f, left + ((right - left - tw) / 2f).coerceAtLeast(0f), uy(row + 12f)))
                        cs.showText(title)
                        cs.endText()
                        cs.restoreGraphicsState()
                        row += 24f
                    }
                    if (grid.optBoolean("name_date", false)) {
                        val font = PDType1Font.HELVETICA
                        cs.saveGraphicsState()
                        cs.setNonStrokingColor(0.42f, 0.42f, 0.45f)
                        cs.beginText()
                        cs.setFont(font, 9f)
                        cs.setTextMatrix(Matrix(1f, 0f, 0f, 1f, left, uy(row + 10f)))
                        cs.showText("Name: ______________________    Date: ______________")
                        cs.endText()
                        cs.restoreGraphicsState()
                        row += 20f
                    }
                    topD = row + 4f
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Document builds (rebuild working copy, answers-only export)
// ---------------------------------------------------------------------------

fun loadDoc(file: File, password: String = ""): PDDocument =
    if (password.isNotBlank()) PDDocument.load(file, password) else PDDocument.load(file)

/** Build the working (baked) PDF: pristine base + every op replayed. */
fun buildWorkingDoc(
    context: Context,
    baseFile: File,
    ops: List<Operation>,
    destFile: File,
    password: String = "",
    includeWrites: Boolean = true,
) {
    val doc = loadDoc(baseFile, password)
    val applier = OpsApplier(context, doc)
    for (op in com.inkpdf.android.session.effectiveOps(ops)) {
        if (!includeWrites && (op.kind == "write" || op.kind == "rewrite")) continue
        try { applier.apply(op) } catch (_: Exception) { }
    }
    destFile.parentFile?.mkdirs()
    val tmp = File(destFile.parentFile, destFile.name + ".tmp")
    doc.save(tmp.absolutePath)
    doc.close()
    if (!tmp.renameTo(destFile)) {
        tmp.inputStream().use { i -> destFile.outputStream().use { i.copyTo(it) } }
        tmp.delete()
    }
}

val ANSWER_ANNOT_SUBTYPES = setOf("Ink", "FreeText", "Text", "Line", "Rect", "Ellipse", "Stamp")
val ANSWER_KINDS = setOf("write", "rewrite", "annot", "modify_annot", "delete_annot")

/** Blank-page copy carrying only typed answers + ink/notes/shapes (PC parity). */
fun buildAnswersOnlyDoc(
    context: Context,
    pageSizes: List<Pair<Float, Float>>,
    ops: List<Operation>,
    destFile: File,
): Int {
    val doc = PDDocument()
    pageSizes.forEach { (w, h) -> doc.pages.add(PDPage(PDRectangle(w, h))) }
    val applier = OpsApplier(context, doc)
    val pageMap = currentPageMap(ops)
    var exported = 0
    for (op in com.inkpdf.android.session.effectiveOps(ops)) {
        if (op.kind !in ANSWER_KINDS) continue
        val targetPage = pageMap[op.id] ?: continue
        if (targetPage !in 0 until doc.numberOfPages) continue
        val targeted = Operation(op.kind, targetPage, op.data, op.id, op.created)
        when (op.kind) {
            "write", "rewrite" -> {
                val linesCount = op.data.optJSONArray("lines")?.length() ?: 0
                applier.apply(targeted); exported += linesCount
            }
            "annot" -> if (op.data.optString("subtype") in ANSWER_ANNOT_SUBTYPES) {
                applier.apply(targeted); exported++
            }
            "modify_annot" -> if (op.data.optString("subtype") in ANSWER_ANNOT_SUBTYPES) {
                applier.apply(targeted); exported++
            }
            "delete_annot" -> {
                if (applier.annotMap.containsKey(op.data.optString("target"))) exported = max(0, exported - 1)
                applier.apply(targeted)
            }
        }
    }
    destFile.parentFile?.mkdirs()
    val tmp = File(destFile.parentFile, destFile.name + ".tmp")
    doc.save(tmp.absolutePath)
    doc.close()
    if (!tmp.renameTo(destFile)) {
        tmp.inputStream().use { i -> destFile.outputStream().use { i.copyTo(it) } }
        tmp.delete()
    }
    return exported
}

/** Insert/delete page ops shift saved bookmarks (PC session model). */
fun shiftBookmarks(bookmarks: List<org.json.JSONObject>, ops: List<Operation>): List<org.json.JSONObject> {
    var result = bookmarks
    for (op in ops) {
        when (op.kind) {
            "page_insert" -> {
                val at = op.page; val count = op.int("count", 1)
                result = result.map { bm ->
                    val page = bm.optInt("page", 0)
                    org.json.JSONObject(bm.toString()).apply {
                        if (page >= at) put("page", page + count)
                    }
                }
            }
            "page_delete" -> {
                val deleted = op.arr("pages")?.let { a -> (0 until a.length()).map { a.optInt(it) }.toSet() } ?: emptySet()
                result = result.mapNotNull { bm ->
                    val page = bm.optInt("page", 0)
                    if (page in deleted) null else org.json.JSONObject(bm.toString()).apply {
                        put("page", page - deleted.count { it < page })
                    }
                }
            }
        }
    }
    return result
}
