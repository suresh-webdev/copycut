package app.copycut.media

import android.content.Context
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.net.Uri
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
)

/**
 * The match bundle: `manifest.json` (the clips' facts) + one `<key>/` profile folder per clip.
 * This is all that leaves the phone to match a template; the videos stay here.
 */
fun buildBundle(clips: List<ClipFacts>, profiles: File, out: File) {
    val manifest = JSONObject().put(
        "clips",
        JSONArray(clips.map {
            JSONObject().put("key", it.key).put("durationMs", it.durationMs).put("width", it.width)
                .put("height", it.height).put("fps", it.fps).put("hdr", it.hdr)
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
        return if (rot % 180 != 0) ClipFacts(key, dur, h, w, fps, hdr) else ClipFacts(key, dur, w, h, fps, hdr)
    } finally {
        r.release()
    }
}
