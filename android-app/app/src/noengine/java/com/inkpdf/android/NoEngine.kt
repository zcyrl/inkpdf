package com.inkpdf.android

import android.content.Context

/** Used until tools/build_engine.sh has been run: the app opens and says why it can do no more. */
fun createEngine(@Suppress("UNUSED_PARAMETER") context: Context): Engine = object : Engine {
    override fun start(listener: EngineListener, files: String, cache: String) {
        error("This build has no PDF engine yet. Run android-app/tools/build_engine.sh and build the app again.")
    }

    override fun send(message: String) {}
}
