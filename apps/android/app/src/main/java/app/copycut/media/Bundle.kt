package app.copycut.media

import android.content.Context
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.provider.MediaStore
import android.provider.OpenableColumns
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.json.JSONArray
import org.json.JSONObject

/** What the server needs to know about one clip to match it (ADR 0005): no pixels, no names. */
data class ClipFacts(
    val key: String,
    val durationMs: Long,
    val width: Int, // as shown (rotation applied)
    val height: Int,
    val fps: Double,
    val hdr: String, // "none" | "hlg" | "pq"
    val takenAt: Long? = null, // only a relative rank leaves the phone
    val goProOrder: Int? = null,
)

/**
 * The match bundle: `manifest.json` (the clips' facts) + one `<key>/` profile folder per clip.
 * This is all that leaves the phone to match a template; the videos stay here.
 */
fun buildBundle(clips: List<ClipFacts>, profiles: File, out: File) {
    val indices = clips.indices.sortedWith(compareBy(
        { clips[it].takenAt == null }, { clips[it].takenAt }, { clips[it].goProOrder == null },
        { clips[it].goProOrder }, { it },
    )).withIndex().associate { (rank, index) -> index to rank }
    val manifest = JSONObject().put(
        "clips",
        JSONArray(clips.mapIndexed { i, it ->
            JSONObject().put("key", it.key).put("durationMs", it.durationMs).put("width", it.width)
                .put("height", it.height).put("fps", it.fps).put("hdr", it.hdr)
                .put("captureOrder", indices.getValue(i))
        }),
    )
    ZipOutputStream(out.outputStream()).use { z ->
        z.putNextEntry(ZipEntry("manifest.json"))
        z.write(manifest.toString().toByteArray())
        z.closeEntry()
        clips.forEach { clip ->
            File(profiles, clip.key).listFiles()?.sortedBy { it.name }?.forEach { f ->
                z.putNextEntry(ZipEntry("${clip.key}/${f.name}"))
                f.inputStream().use { it.copyTo(z) }
                z.closeEntry()
            }
        }
    }
}

/** The facts of a video in the user's storage (read on the phone; nothing is uploaded here). */
fun clipFacts(context: Context, uri: Uri, key: String): ClipFacts {
    val r = MediaMetadataRetriever()
    try {
        r.setDataSource(context, uri)
        fun meta(k: Int) = r.extractMetadata(k)
        val w = meta(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)?.toIntOrNull() ?: 0
        val h = meta(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)?.toIntOrNull() ?: 0
        val rot = meta(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION)?.toIntOrNull() ?: 0
        val dur = meta(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 0
        val frames = meta(MediaMetadataRetriever.METADATA_KEY_VIDEO_FRAME_COUNT)?.toLongOrNull()
        val fps = if (frames != null && dur > 0) frames * 1000.0 / dur else 30.0
        val transfer = if (android.os.Build.VERSION.SDK_INT >= 30) {
            meta(MediaMetadataRetriever.METADATA_KEY_COLOR_TRANSFER)?.toIntOrNull()
        } else null
        val hdr = when (transfer) {
            MediaFormat.COLOR_TRANSFER_ST2084 -> "pq"
            MediaFormat.COLOR_TRANSFER_HLG -> "hlg"
            else -> "none"
        }
        require(w > 0 && h > 0 && dur > 0) { "not a readable video" }
        val resolver = context.contentResolver
        fun field(name: String): String? = runCatching {
            resolver.query(uri, arrayOf(name), null, null, null)?.use {
                if (it.moveToFirst() && it.columnCount > 0) it.getString(0) else null
            }
        }.getOrNull()
        val date = field(MediaStore.Video.VideoColumns.DATE_TAKEN)?.toLongOrNull()?.takeIf { it > 0 }
        val gopro = field(OpenableColumns.DISPLAY_NAME)?.let {
            val parts = Regex("(?i)G[HXPL](\\d{2})(\\d{4})\\.").find(it)?.groupValues
            parts?.let { m -> m[2].toInt() * 100 + m[1].toInt() }
        }
        val (width, height) = if (rot % 180 != 0) h to w else w to h
        return ClipFacts(key, dur, width, height, fps, hdr, date, gopro)
    } finally {
        r.release()
    }
}

data class GalleryVideo(val uri: Uri, val revision: String)

// Automatic suggestions ignore recognizable rendered files. Manual picking is unrestricted.
internal fun editorExport(path: String, name: String): Boolean {
    val value = "$path/$name".lowercase()
    return listOf("copycut", "davinci", "da vinci resolve", "capcut", "kinemaster", "inshot", "powerdirector",
        "adobe premiere", "premiere pro", "filmora", "vn editor", "/exports/").any { it in value }
}

internal fun greetingFile(name: String): Boolean {
    val compact = name.lowercase().filter(Char::isLetterOrDigit)
    return listOf("happybirthday", "happynewyear", "goodmorning", "birthdaywishes",
        "newyearwishes", "greetingcard", "festivalwishes").any { it in compact }
}

fun galleryVideos(context: Context, photos: Boolean = false): List<GalleryVideo> {
    val out = ArrayList<GalleryVideo>()
    val change = if (android.os.Build.VERSION.SDK_INT >= 30) MediaStore.Video.Media.GENERATION_MODIFIED
        else MediaStore.Video.Media.DATE_MODIFIED
    val path = if (android.os.Build.VERSION.SDK_INT >= 29) MediaStore.MediaColumns.RELATIVE_PATH else MediaStore.MediaColumns.DATA
    val columns = arrayOf(MediaStore.Video.Media._ID, change, MediaStore.Video.Media.SIZE, path, MediaStore.MediaColumns.DISPLAY_NAME)
    fun collect(collection: Uri, selection: String?) {
        try {
            context.contentResolver.query(collection, columns, selection, null, "${MediaStore.Video.Media.DATE_ADDED} DESC")?.use { rows ->
                while (rows.moveToNext()) {
                    if (greetingFile(rows.getString(4).orEmpty())) continue
                    if (editorExport(rows.getString(3).orEmpty(), rows.getString(4).orEmpty())) continue
                    val uri = android.content.ContentUris.withAppendedId(collection, rows.getLong(0))
                    out += GalleryVideo(uri, "$uri/${rows.getLong(1)}/${rows.getLong(2)}")
                }
            }
        } catch (_: SecurityException) {
            // Android may allow just photos or just videos.
        }
    }
    collect(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, "${MediaStore.Video.Media.DURATION} >= 1000")
    if (photos) collect(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, null)
    return out
}
