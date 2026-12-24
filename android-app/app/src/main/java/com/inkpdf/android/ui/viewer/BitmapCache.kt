package com.inkpdf.android.ui.viewer

import android.graphics.Bitmap
import com.inkpdf.android.viewmodel.BitmapKey

/**
 * LRU bitmap cache with a byte budget (PC Settings.cache_mb equivalent).
 * Evicted bitmaps are recycled. All access happens on the main thread
 * (render callbacks are posted there by the engine).
 */
class LruBitmapCache(private var maxBytes: Long) {
    private val map = object : LinkedHashMap<BitmapKey, Bitmap>(32, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<BitmapKey, Bitmap>): Boolean =
            sizeBytes() > maxBytes
    }
    private var bytes: Long = 0

    fun setBudget(mb: Int) {
        maxBytes = mb.toLong() * 1024 * 1024
        trimToBudget()
    }

    private fun sizeBytes(): Long = bytes

    @Synchronized
    fun get(key: BitmapKey): Bitmap? = map[key]

    @Synchronized
    fun put(key: BitmapKey, bmp: Bitmap) {
        val old = map.put(key, bmp)
        if (old != null && old !== bmp) {
            bytes -= old.allocationByteCount.toLong()
            if (!old.isRecycled) old.recycle()
        }
        bytes += bmp.allocationByteCount.toLong()
        trimToBudget()
    }

    @Synchronized
    fun removeDoc(docId: String) {
        val keys = map.keys.filter { it.docId == docId }
        keys.forEach { k ->
            val bmp = map.remove(k)
            if (bmp != null) {
                bytes -= bmp.allocationByteCount.toLong()
                if (!bmp.isRecycled) bmp.recycle()
            }
        }
    }

    @Synchronized
    private fun trimToBudget() {
        while (bytes > maxBytes && map.isNotEmpty()) {
            val eldest = map.entries.first()
            map.remove(eldest.key)
            bytes -= eldest.value.allocationByteCount.toLong()
            if (!eldest.value.isRecycled) eldest.value.recycle()
        }
    }
}
