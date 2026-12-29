package com.inkpdf.android

import android.util.Log
import java.util.concurrent.Executors
import org.json.JSONArray
import org.json.JSONObject

/** InkPDF's logic. It speaks JSON, so this interface never has to grow. */
interface Engine {
    fun start(listener: EngineListener, files: String, cache: String)
    fun send(message: String)
}

/** Called on background threads. Kept public: Python calls it by name. */
interface EngineListener {
    fun onEvent(json: String, blob: ByteArray?)
}

/**
 * Sends messages from a thread of its own, in order. A call into Python may
 * have to wait until a page has finished rendering; the screen must not.
 */
class EngineLink(private val engine: Engine) {
    private val sender = Executors.newSingleThreadExecutor { Thread(it, "inkpdf-send") }

    fun start(listener: EngineListener, files: String, cache: String, failed: (Throwable) -> Unit) {
        sender.execute {
            try {
                engine.start(listener, files, cache)
            } catch (error: Throwable) {
                Log.e("InkPDF", "The engine did not start", error)
                failed(error)
            }
        }
    }

    fun send(type: String, vararg fields: Pair<String, Any?>) {
        val message = JSONObject().put("type", type)
        for ((name, value) in fields) message.put(name, json(value))
        val text = message.toString()
        sender.execute {
            try {
                engine.send(text)
            } catch (error: Throwable) {
                Log.e("InkPDF", "Could not send $type", error)
            }
        }
    }
}

/** Kotlin values as org.json wants them; null is sent as JSON null. */
fun json(value: Any?): Any = when (value) {
    null -> JSONObject.NULL
    is Map<*, *> -> JSONObject().also { for ((k, v) in value) it.put(k.toString(), json(v)) }
    is Collection<*> -> JSONArray().also { for (item in value) it.put(json(item)) }
    is Float -> value.toDouble()
    else -> value
}

// -- reading JSON ---------------------------------------------------------
fun JSONObject.text(name: String): String? = if (isNull(name)) null else optString(name)

fun JSONArray.objects(): List<JSONObject> = List(length()) { getJSONObject(it) }

fun JSONArray.floats(): FloatArray = FloatArray(length()) { getDouble(it).toFloat() }

fun JSONArray?.boxes(): List<FloatArray> =
    if (this == null) emptyList() else List(length()) { getJSONArray(it).floats() }
