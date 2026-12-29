package com.inkpdf.android

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

fun createEngine(context: Context): Engine = PythonEngine(context)

/** The desktop app's own Python code, see inkipdf/mobile/api.py. */
private class PythonEngine(private val context: Context) : Engine {
    private lateinit var api: PyObject

    override fun start(listener: EngineListener, files: String, cache: String) {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context))
        api = Python.getInstance().getModule("inkipdf.mobile.api")
        api.callAttr("start", listener, files, cache)
    }

    override fun send(message: String) {
        api.callAttr("send", message)
    }
}
