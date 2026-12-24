package com.inkpdf.android.session

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.time.Instant

/**
 * Sidecar files, the pristine base cache and crash recovery — same layout and
 * JSON schema as the desktop `session/store.py`:
 *  - base copy kept under `<cache>/inkpdf/<sha256>/base.pdf`
 *  - operations sidecar `<name>.inkpdf.json` (version 1)
 *  - recovery `<cache>/inkpdf/<sha256>/recovery.json`, autosaved every 30 s
 *
 * Android has no stable filesystem path for a SAF-picked file, so the primary
 * sidecar lives in app storage next to the base cache; on Save we also try to
 * write the same sidecar beside the picked document (best effort, ignored if
 * the provider is read-only) so the file stays interchangeable with the PC app.
 */
data class SessionData(
    val ops: List<Operation> = emptyList(),
    val bookmarks: List<JSONObject> = emptyList(),
    val marks: JSONObject = JSONObject(),
    val sourceSha256: String = "",
    val savedAt: Double = 0.0,
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("version", 1)
        put("source_sha256", sourceSha256)
        put("saved_at", Instant.now().epochSecond.toDouble())
        put("ops", JSONArray().apply { ops.forEach { put(it.toJson()) } })
        put("bookmarks", JSONArray(bookmarks))
        put("marks", marks)
    }

    companion object {
        fun fromJson(raw: JSONObject): SessionData? = try {
            val opsArr = raw.optJSONArray("ops") ?: JSONArray()
            val ops = (0 until opsArr.length()).mapNotNull { i ->
                opsArr.optJSONObject(i)?.let { Operation.fromJson(it) }
            }
            val bmArr = raw.optJSONArray("bookmarks") ?: JSONArray()
            val bookmarks = (0 until bmArr.length()).mapNotNull { bmArr.optJSONObject(it) }
            SessionData(
                ops = ops,
                bookmarks = bookmarks,
                marks = raw.optJSONObject("marks") ?: JSONObject(),
                sourceSha256 = raw.optString("source_sha256", ""),
                savedAt = raw.optDouble("saved_at", 0.0),
            )
        } catch (_: Exception) {
            null
        }
    }
}

object Store {
    const val SIDECAR_SUFFIX = ".inkpdf.json"

    fun cacheRoot(context: Context): File = File(context.cacheDir, "inkpdf").apply { mkdirs() }
    fun filesRoot(context: Context): File = File(context.filesDir, "inkpdf").apply { mkdirs() }

    fun sha256Bytes(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it) }

    fun sha256File(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(1024 * 1024)
            while (true) {
                val n = input.read(buf); if (n <= 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    fun docsDir(context: Context, sha: String): File =
        File(filesRoot(context), sha).apply { mkdirs() }

    fun baseCachePath(context: Context, sha: String): File =
        File(docsDir(context, sha), "base.pdf")

    fun sidecarPath(context: Context, sha: String): File =
        File(docsDir(context, sha), "session.inkpdf.json")

    fun recoveryPath(context: Context, sha: String): File =
        File(docsDir(context, sha), "recovery.json")

    /** Keep an untouched copy of the opened PDF in the cache directory. */
    fun ensureBaseCopy(context: Context, source: File, sha: String): File {
        val target = baseCachePath(context, sha)
        if (!target.exists() || target.length() == 0L) {
            val tmp = File(target.parentFile, "base.tmp")
            source.inputStream().use { input -> tmp.outputStream().use { input.copyTo(it) } }
            if (!tmp.renameTo(target)) {
                source.inputStream().use { input -> target.outputStream().use { input.copyTo(it) } }
                tmp.delete()
            }
        }
        return target
    }

    fun copyUriToFile(context: Context, uri: Uri, dest: File): File {
        dest.parentFile?.mkdirs()
        val tmp = File(dest.parentFile, dest.name + ".tmp")
        context.contentResolver.openInputStream(uri)?.use { input ->
            tmp.outputStream().use { input.copyTo(it) }
        } ?: throw IllegalStateException("Cannot read $uri")
        if (!tmp.renameTo(dest)) {
            tmp.inputStream().use { input -> dest.outputStream().use { input.copyTo(it) } }
            tmp.delete()
        }
        return dest
    }

    fun loadSidecar(context: Context, sha: String): SessionData? {
        val path = sidecarPath(context, sha)
        if (!path.exists()) return null
        return try {
            SessionData.fromJson(JSONObject(path.readText()))
        } catch (_: Exception) { null }
    }

    fun saveSidecar(context: Context, sha: String, session: SessionData): File {
        val path = sidecarPath(context, sha)
        val tmp = File(path.parentFile, path.name + ".tmp")
        tmp.writeText(session.toJson().toString(1))
        if (!tmp.renameTo(path)) {
            path.writeText(tmp.readText()); tmp.delete()
        }
        return path
    }

    /** Best-effort: also write `<name>.inkpdf.json` beside a SAF document. */
    fun saveSidecarBeside(context: Context, docUri: Uri?, docName: String, session: SessionData) {
        if (docUri == null) return
        try {
            val dir = androidx.documentfile.provider.DocumentFile.fromSingleUri(context, docUri)?.parentFile
                ?: return
            val target = dir.findFile(docName + SIDECAR_SUFFIX)
                ?: dir.createFile("application/json", docName + SIDECAR_SUFFIX)
                ?: return
            context.contentResolver.openOutputStream(target.uri, "wt")?.use { out ->
                out.write(session.toJson().toString(1).toByteArray(Charsets.UTF_8))
            }
        } catch (_: Exception) {
            // Read-only providers simply skip the beside-file copy.
        }
    }

    /** Read a PC-written sidecar sitting beside the document, if one exists. */
    fun loadSidecarBeside(context: Context, docUri: Uri?, docName: String): SessionData? {
        if (docUri == null) return null
        return try {
            val dir = androidx.documentfile.provider.DocumentFile.fromSingleUri(context, docUri)?.parentFile
                ?: return null
            val f = dir.findFile(docName + SIDECAR_SUFFIX) ?: return null
            context.contentResolver.openInputStream(f.uri)?.use { input ->
                SessionData.fromJson(JSONObject(String(input.readBytes(), Charsets.UTF_8)))
            }
        } catch (_: Exception) { null }
    }

    fun saveRecovery(context: Context, sha: String, session: SessionData) {
        try {
            val path = recoveryPath(context, sha)
            path.writeText(session.toJson().toString(1))
        } catch (_: Exception) { }
    }

    fun loadRecovery(context: Context, sha: String): SessionData? {
        val path = recoveryPath(context, sha)
        if (!path.exists() || path.length() < 2) return null
        return try {
            SessionData.fromJson(JSONObject(path.readText()))
        } catch (_: Exception) { null }
    }

    fun clearRecovery(context: Context, sha: String) {
        recoveryPath(context, sha).delete()
    }
}
