package app.copycut.media

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import java.io.File
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/**
 * Export a project made from the user's own videos (ADR 0005): cut one piece per used clip on
 * the phone, upload them, wait for the render, save the MP4 to Movies/CopyCut, then delete the
 * server's job (pieces, project snapshot, MP4) and the local pieces — whatever happens.
 * [resolve] maps a clip's content key to its video on the phone (the library).
 */
suspend fun exportWithPieces(
    context: Context, api: ApiClient, projectId: String, project: JSONObject, resolve: (String) -> Uri?,
): Uri {
    checkPieceRenderSupported(project)
    val pieces = piecesFor(project)
    val work = File(context.cacheDir, "pieces").apply { deleteRecursively(); mkdirs() }
    var jobId: String? = null
    try {
        val files = pieces.mapIndexed { i, p ->
            val uri = resolve(p.key) ?: throw ApiException("A video used in this Reel is no longer in My videos.")
            val f = File(work, "clip_%02d.mp4".format(i + 1))
            cutPiece(context, uri, p.startMs, p.endMs, f)
            p to f
        }
        val bundle = File(work, "pieces.zip")
        withContext(Dispatchers.IO) { zipPieces(files, bundle) }
        files.forEach { it.second.delete() }
        val job = api.createRender(projectId)
        val id = job.getString("jobId")
        jobId = id
        api.upload(job.getJSONObject("upload").getString("url"), bundle, "application/zip")
        bundle.delete()
        while (true) {
            when (api.renderState(id).optString("status")) {
                "ready" -> break
                "failed" -> throw ApiException("The Reel could not be rendered. Try again.")
            }
            delay(2_000)
        }
        val local = File(work, "reel.mp4")
        api.downloadRender(id, local)
        return withContext(Dispatchers.IO) { saveToMovies(context, local, "copycut-$projectId.mp4") }
    } finally {
        work.deleteRecursively()
        jobId?.let { runCatching { api.deleteRender(it) } } // else the server's 1-hour cap
    }
}

/** Stored, not deflated: the pieces are already compressed video. */
internal fun zipPieces(files: List<Pair<Piece, File>>, out: File) {
    val manifest = JSONObject().put("pieces", JSONArray(files.map { (p, f) ->
        JSONObject().put("assetId", p.assetId).put("startMs", p.startMs).put("file", f.name)
    }))
    ZipOutputStream(out.outputStream()).use { z ->
        z.putNextEntry(ZipEntry("manifest.json"))
        z.write(manifest.toString().toByteArray())
        z.closeEntry()
        files.forEach { (_, f) ->
            val crc = CRC32().apply { f.inputStream().use { s -> val b = ByteArray(1 shl 16); while (true) { val n = s.read(b); if (n < 0) break; update(b, 0, n) } } }
            val e = ZipEntry(f.name).apply { method = ZipEntry.STORED; size = f.length(); compressedSize = f.length(); this.crc = crc.value }
            z.putNextEntry(e)
            f.inputStream().use { it.copyTo(z) }
            z.closeEntry()
        }
    }
}

/** Movies/CopyCut via MediaStore (no storage permission on Android 10+). */
internal fun saveToMovies(context: Context, file: File, name: String): Uri {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
        val dir = File(context.getExternalFilesDir(Environment.DIRECTORY_MOVIES), "CopyCut").apply { mkdirs() }
        val dest = File(dir, name)
        file.copyTo(dest, overwrite = true)
        return Uri.fromFile(dest)
    }
    val values = ContentValues().apply {
        put(MediaStore.Video.Media.DISPLAY_NAME, name)
        put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
        put(MediaStore.Video.Media.RELATIVE_PATH, "${Environment.DIRECTORY_MOVIES}/CopyCut")
        put(MediaStore.Video.Media.IS_PENDING, 1)
    }
    val resolver = context.contentResolver
    val uri = checkNotNull(resolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values)) { "cannot save" }
    try {
        checkNotNull(resolver.openOutputStream(uri)).use { out -> file.inputStream().use { it.copyTo(out) } }
        check(resolver.update(uri, ContentValues().apply { put(MediaStore.Video.Media.IS_PENDING, 0) }, null, null) == 1)
        return uri
    } catch (e: Exception) {
        runCatching { resolver.delete(uri, null, null) }
        throw e
    }
}
