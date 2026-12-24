package com.inkpdf.android

import android.app.Application
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.viewmodel.compose.viewModel
import com.inkpdf.android.theme.inkColorScheme
import com.inkpdf.android.ui.InkPdfRoot
import com.inkpdf.android.viewmodel.MainViewModel

class InkPdfApp : Application()

/**
 * Single-activity shell. The window is `adjustResize` (see manifest) and the
 * Compose root takes the IME inset, so the keyboard never covers the caret,
 * the format bar or the find bar. PDF intents (VIEW/SEND) are forwarded into
 * the same open pipeline as the file picker.
 */
class MainActivity : ComponentActivity() {

    private var pendingUriState by mutableStateOf<Uri?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        pendingUriState = extractPdfUri(intent)
        setContent {
            val vm: MainViewModel = viewModel()
            val theme = vm.theme
            // system-bar visibility for the PC "fullscreen" (F11) adaptation
            LaunchedEffect(vm.fullscreenUi, vm.presentation) {
                val controller = WindowInsetsControllerCompat(window, window.decorView)
                if (vm.fullscreenUi || vm.presentation) {
                    controller.hide(WindowInsetsCompat.Type.systemBars())
                    controller.systemBarsBehavior =
                        WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                } else {
                    controller.show(WindowInsetsCompat.Type.systemBars())
                }
            }
            MaterialTheme(colorScheme = inkColorScheme(theme)) {
                Surface(Modifier.fillMaxSize(), color = theme.dialogBg) {
                    InkPdfRoot(
                        vm = vm,
                        pendingIntentUri = pendingUriState,
                        onIntentConsumed = { pendingUriState = null },
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pendingUriState = extractPdfUri(intent)
    }

    private fun extractPdfUri(intent: Intent?): Uri? {
        if (intent == null) return null
        val uri: Uri? = when (intent.action) {
            Intent.ACTION_VIEW -> intent.data
            Intent.ACTION_SEND -> {
                if (android.os.Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_STREAM)
                }
            }
            else -> null
        }
        return uri?.takeIf {
            it.scheme == "content" || it.scheme == "file" || it.scheme == "android.resource"
        }
    }
}
