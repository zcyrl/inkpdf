package com.inkpdf.android

import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import org.json.JSONObject

/**
 * Android gives out links to documents, the engine works with files. Every
 * opened PDF gets a private working copy, written back after each save.
 *
 * All functions here read or write files: call them off the main thread.
 */
class Files(private val context: Context) {
    private val resolver: ContentResolver = context.contentResolver
    private val docs = File(context.filesDir.canonicalFile, "docs")
    private val out = File(context.cacheDir.canonicalFile, "out")
    private val targets = HashMap<String, Uri>()

    /** Remembers where a working copy came from, in ``origin.json`` next to it. */
    private class Origin(private val file: File) {
        private val data = try {
            JSONObject(file.readText())
        } catch (_: Exception) {
            JSONObject()
        }
        val uri: Uri? get() = data.text("uri")?.let(Uri::parse)
        /** Hash of the outside file when both copies were last the same. */
        val synced: String? get() = data.text("synced")
        /** Saved here, but not yet written to the outside file. */
        val pending: Boolean get() = data.optBoolean("pending")

        fun write(uri: Uri, synced: String?, pending: Boolean) {
            data.put("uri", uri.toString()).put("synced", synced ?: JSONObject.NULL).put("pending", pending)
            file.writeText(data.toString())
        }
    }

    private fun origin(copy: File) = Origin(File(copy.parentFile, "origin.json"))

    fun displayName(uri: Uri): String {
        val name = try {
            resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
                if (it.moveToFirst()) it.getString(0) else null
            }
        } catch (_: Exception) {
            null
        } ?: uri.lastPathSegment ?: "document.pdf"
        val safe = name.substringAfterLast('/').replace(Regex("[\\\\/:*?\"<>|\\u0000-\\u001f]"), "_").take(120)
        return if (safe.endsWith(".pdf", ignoreCase = true)) safe else "$safe.pdf"
    }

    /** The up-to-date working copy of a document; ``open`` ones are left alone. */
    fun import(uri: Uri, open: Set<String>): File {
        keepAccess(uri)
        val folder = File(docs, hash(uri.toString().toByteArray()).take(16)).apply { mkdirs() }
        val known = folder.listFiles { f -> f.extension.equals("pdf", true) }?.firstOrNull()
        val copy = known ?: File(folder, displayName(uri))
        if (copy.path in open) return copy
        val origin = origin(copy)
        val fresh = File(folder, "incoming.tmp")
        val digest = MessageDigest.getInstance("SHA-256")
        try {
            val input = resolver.openInputStream(uri) ?: throw IOException("The file cannot be read")
            input.use { source ->
                fresh.outputStream().use { target ->
                    val buffer = ByteArray(1 shl 16)
                    while (true) {
                        val count = source.read(buffer)
                        if (count < 0) break
                        digest.update(buffer, 0, count)
                        target.write(buffer, 0, count)
                    }
                }
            }
        } catch (error: Exception) {
            fresh.delete()
            if (copy.exists()) return copy      // moved or offline: the copy still opens
            throw error
        }
        val now = hex(digest.digest())
        if (copy.exists() && (origin.pending || now == origin.synced)) {
            fresh.delete()
            return copy
        }
        // First time, or changed by another app: the answers here belong to the old
        // file. They are put aside, not thrown away.
        File(folder, copy.name + ".inkpdf.json").renameTo(File(folder, "previous-answers.json"))
        if (!fresh.renameTo(copy)) throw IOException("The file cannot be stored")
        origin.write(uri, now, false)
        return copy
    }

    /** A recent file: refreshed from where it came from, if that still works. */
    fun reopen(path: String, open: Set<String>): File {
        val copy = File(path)
        val uri = origin(copy).uri ?: return copy
        return import(uri, open)
    }

    /** Copies a saved document over the original. Throws if Android refuses. */
    fun writeBack(path: String) {
        val copy = File(path)
        val origin = origin(copy)
        val uri = origin.uri ?: return
        origin.write(uri, origin.synced, true)
        copyTo(copy, uri)
        origin.write(uri, hash(copy), false)
    }

    // -- exports ----------------------------------------------------------
    /** A private path for the engine to write to; ``deliver`` moves it to ``uri``. */
    @Synchronized
    fun reserve(uri: Uri, folder: Boolean): String {
        val place = File(out, UUID.randomUUID().toString())
        val target = if (folder) place else File(place, displayName(uri))
        (if (folder) target else place).mkdirs()
        targets[target.path] = uri
        return target.path
    }

    @Synchronized
    private fun target(path: String) = targets.remove(path)

    /** Returns false if this path was not reserved. */
    fun deliver(path: String): Boolean {
        val file = File(path)
        val uri = target(path) ?: return false
        if (file.isDirectory) {
            val parent = DocumentsContract.buildDocumentUriUsingTree(
                uri, DocumentsContract.getTreeDocumentId(uri))
            for (item in file.listFiles().orEmpty().sortedBy { it.name }) {
                val made = DocumentsContract.createDocument(resolver, parent, "image/png", item.name)
                    ?: throw IOException("Could not create ${item.name}")
                copyTo(item, made)
            }
            file.deleteRecursively()
        } else {
            copyTo(file, uri)
            file.parentFile?.deleteRecursively()
        }
        return true
    }

    private fun copyTo(file: File, uri: Uri) {
        // "wt" also cuts the old file off when the new one is shorter.
        val stream = resolver.openOutputStream(uri, "wt") ?: throw IOException("The file cannot be written")
        stream.use { target -> file.inputStream().use { it.copyTo(target) } }
    }

    private fun keepAccess(uri: Uri) {
        if (uri.scheme != "content") return
        val read = Intent.FLAG_GRANT_READ_URI_PERMISSION
        for (flags in listOf(read or Intent.FLAG_GRANT_WRITE_URI_PERMISSION, read)) {
            try {
                resolver.takePersistableUriPermission(uri, flags)
                return
            } catch (_: SecurityException) {
                // Only files from Android's picker can be kept for later.
            }
        }
    }

    private fun hash(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(1 shl 16)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return hex(digest.digest())
    }

    private fun hash(bytes: ByteArray) = hex(MessageDigest.getInstance("SHA-256").digest(bytes))

    private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }
}
