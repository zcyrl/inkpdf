package com.inkpdf.android

import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import android.print.PrintManager
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.LaunchedEffect
import androidx.core.content.IntentCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import java.io.File

class MainActivity : ComponentActivity(), Host {
    private val app get() = (application as InkApplication).ink

    private val opener = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) app.open(uri) else app.pickCancelled()
    }
    private val creator = registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) {
        app.savePlaceChosen(it, folder = false)
    }
    private val folder = registerForActivityResult(ActivityResultContracts.OpenDocumentTree()) {
        app.savePlaceChosen(it, folder = true)
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        enableEdgeToEdge()
        val restarted = saved != null && !app.ready
        app.host = this
        if (saved == null) open(intent) else if (restarted) app.restore()
        setContent {
            LaunchedEffect(app.theme, app.fullscreen, app.presenting) {
                // The app's own theme decides, not whether Android is in dark mode.
                val style = if (app.theme.dark) SystemBarStyle.dark(Color.TRANSPARENT)
                            else SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
                enableEdgeToEdge(style, style)
                val bars = WindowCompat.getInsetsController(window, window.decorView)
                bars.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                val all = WindowInsetsCompat.Type.systemBars()
                if (app.fullscreen || app.presenting) bars.hide(all) else bars.show(all)
            }
            Screen(app)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        open(intent)
    }

    private fun open(intent: Intent?) {
        val uri = when (intent?.action) {
            Intent.ACTION_VIEW -> intent.data
            Intent.ACTION_SEND -> IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java)
            else -> null
        }
        if (uri != null) app.open(uri)
    }

    /** From here on Android may end the app without another word. */
    override fun onStop() {
        super.onStop()
        app.link.send("pause")
    }

    override fun onDestroy() {
        super.onDestroy()
        if (app.host === this) app.host = null
    }

    /** Keys nobody wanted: the menu's shortcuts work wherever the focus is. */
    override fun onKeyDown(code: Int, event: KeyEvent): Boolean =
        app.shortcut(event, app.typing) || super.onKeyDown(code, event)

    override fun pickPdf() = opener.launch(arrayOf("application/pdf"))
    override fun createFile(name: String) = creator.launch(name)
    override fun pickFolder() = folder.launch(null)
    override fun leave() = finish()

    override fun print(path: String, name: String) {
        val manager = getSystemService(Context.PRINT_SERVICE) as PrintManager
        manager.print(name, PdfPrinter(File(path), name), null)
    }
}

/** Hands the finished PDF to Android's print dialog as it is. */
private class PdfPrinter(private val file: File, private val name: String) : PrintDocumentAdapter() {
    override fun onLayout(old: PrintAttributes?, new: PrintAttributes?, cancel: CancellationSignal?,
                          callback: LayoutResultCallback, extras: Bundle?) {
        if (cancel?.isCanceled == true) callback.onLayoutCancelled()
        else callback.onLayoutFinished(PrintDocumentInfo.Builder(name)
            .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT).build(), old != new)
    }

    override fun onWrite(pages: Array<out PageRange>?, to: ParcelFileDescriptor, cancel: CancellationSignal?,
                         callback: WriteResultCallback) {
        try {
            ParcelFileDescriptor.AutoCloseOutputStream(to).use { out -> file.inputStream().use { it.copyTo(out) } }
            callback.onWriteFinished(arrayOf(PageRange.ALL_PAGES))
        } catch (error: Exception) {
            callback.onWriteFailed(error.message)
        }
    }
}
