package com.inkpdf.android.ui

import android.graphics.pdf.PdfDocument
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import kotlinx.coroutines.runBlocking
import java.io.FileOutputStream
import com.inkpdf.android.viewmodel.DocumentState
import com.inkpdf.android.viewmodel.MainViewModel

/** Prints the baked working document (ops applied), like the desktop printer. */
class InkPdfPrintAdapter(
    private val vm: MainViewModel,
    private val doc: DocumentState,
) : PrintDocumentAdapter() {

    override fun onLayout(
        oldAttributes: PrintAttributes?,
        newAttributes: PrintAttributes,
        cancellationSignal: CancellationSignal?,
        callback: LayoutResultCallback,
        extras: Bundle?,
    ) {
        val pageCount = maxOf(1, doc.pageCount)
        val info = PrintDocumentInfo.Builder("inkpdf-${doc.displayName}")
            .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT)
            .setPageCount(pageCount)
            .build()
        callback.onLayoutFinished(info, false)
    }

    override fun onWrite(
        pages: Array<out PageRange>?,
        destination: ParcelFileDescriptor,
        cancellationSignal: CancellationSignal?,
        callback: WriteResultCallback,
    ) {
        val allPages = pages?.let { ranges ->
            val set = sortedSetOf<Int>()
            for (range in ranges) {
                if (range == PageRange.ALL_PAGES) {
                    for (p in 0 until doc.pageCount) set.add(p)
                } else {
                    for (p in range.start until range.end + 1) set.add(p)
                }
            }
            set.toList()
        } ?: (0 until doc.pageCount).toList()

        val pdf = PdfDocument()
        try {
            for (page in allPages) {
                if (cancellationSignal?.isCanceled == true) break
                val info = doc.pageInfos.getOrNull(page) ?: continue
                val pageInfo = PdfDocument.PageInfo.Builder(
                    info.displayW.toInt().coerceAtLeast(1),
                    info.displayH.toInt().coerceAtLeast(1),
                    page,
                ).create()
                val pageObj = pdf.startPage(pageInfo)
                val bitmap = runBlocking {
                    vm.renderPageBitmap(doc, page, 2f)
                }
                if (bitmap != null) {
                    val canvas = pageObj.canvas
                    canvas.drawColor(android.graphics.Color.WHITE)
                    canvas.drawBitmap(
                        bitmap, null,
                        android.graphics.Rect(0, 0, pageInfo.pageWidth, pageInfo.pageHeight),
                        android.graphics.Paint().apply { isFilterBitmap = true },
                    )
                    bitmap.recycle()
                }
                pdf.finishPage(pageObj)
            }
            FileOutputStream(destination.fileDescriptor).use { out ->
                pdf.writeTo(out)
            }
            callback.onWriteFinished(arrayOf(PageRange.ALL_PAGES))
        } catch (e: Exception) {
            callback.onWriteFailed(e.message)
        } finally {
            pdf.close()
        }
    }
}
