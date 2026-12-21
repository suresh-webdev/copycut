package app.copycut.media

import android.content.Context
import android.media.MediaMetadataRetriever
import android.net.Uri
import androidx.annotation.OptIn
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.Metadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.effect.Presentation
import androidx.media3.muxer.BufferInfo
import androidx.media3.muxer.Muxer
import androidx.media3.transformer.Composition
import androidx.media3.transformer.DefaultMuxer
import androidx.media3.transformer.EditedMediaItem
import androidx.media3.transformer.Effects
import androidx.media3.transformer.ExportException
import androidx.media3.transformer.ExportResult
import androidx.media3.transformer.Transformer
import com.google.common.collect.ImmutableList
import java.io.File
import java.nio.ByteBuffer
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

/** Short side of the analysis proxy (px): enough for the server's models (ADR 0004/0005). */
const val PROXY_SHORT_SIDE = 540

/** Even (w, h) with the short side [short] (never upscaled), aspect kept. */
fun proxySize(width: Int, height: Int, short: Int = PROXY_SHORT_SIDE): Pair<Int, Int> {
    val s = minOf(1.0, short.toDouble() / minOf(width, height))
    fun even(v: Double) = maxOf(2, (Math.round(v / 2) * 2).toInt())
    return even(width * s) to even(height * s)
}

/**
 * Muxer that writes NO metadata: location (GPS), capture time, device tags are all dropped.
 * Media3 copies the source's location into its output otherwise (FrameworkMuxer.setLocation).
 */
@OptIn(UnstableApi::class)
private class NoMetadataMuxerFactory : Muxer.Factory {
    private val inner = DefaultMuxer.Factory()

    override fun create(path: String): Muxer {
        val muxer = inner.create(path)
        return object : Muxer {
            override fun addTrack(format: Format): Int = muxer.addTrack(format)
            override fun writeSampleData(t: Int, data: ByteBuffer, info: BufferInfo) =
                muxer.writeSampleData(t, data, info)
            override fun addMetadataEntry(entry: Metadata.Entry) = Unit // privacy: nothing leaves
            override fun close() = muxer.close()
        }
    }

    override fun getSupportedSampleMimeTypes(trackType: Int): ImmutableList<String> =
        inner.getSupportedSampleMimeTypes(trackType)
}

/**
 * A small H.264 copy of a picked video for server analysis (ADR 0005): short side 540 px, same
 * frame rate (cuts need every frame), no audio, no metadata. The original never leaves the phone.
 */
@OptIn(UnstableApi::class)
suspend fun makeProxy(context: Context, source: Uri, out: File) =
    writeSmallVideo(context, MediaItem.fromUri(source), source, out)

/** Preview only: resize this continuous interval, not the complete gallery video or export. */
@OptIn(UnstableApi::class)
suspend fun cutPreviewPiece(context: Context, source: Uri, startMs: Long, endMs: Long, out: File) {
    val item = MediaItem.Builder().setUri(source)
        .setClippingConfiguration(previewClipping(startMs, endMs)).build()
    writeSmallVideo(context, item, source, out)
}

internal fun previewClipping(startMs: Long, endMs: Long): MediaItem.ClippingConfiguration {
    require(startMs >= 0 && endMs > startMs) { "invalid preview interval" }
    return MediaItem.ClippingConfiguration.Builder()
        .setStartPositionMs(startMs).setEndPositionMs(endMs).build()
}

@OptIn(UnstableApi::class)
private suspend fun writeSmallVideo(context: Context, media: MediaItem, source: Uri, out: File) {
    val (w, h) = withContext(Dispatchers.IO) { uprightSize(context, source) }
    val (pw, ph) = proxySize(w, h)
    val item = EditedMediaItem.Builder(media)
        .setRemoveAudio(true)
        .setEffects(Effects(listOf(), listOf(Presentation.createForWidthAndHeight(pw, ph, Presentation.LAYOUT_SCALE_TO_FIT))))
        .build()
    withContext(Dispatchers.Main) { // Transformer runs on a Looper thread
        suspendCancellableCoroutine { cont ->
            val transformer = Transformer.Builder(context)
                .setVideoMimeType(MimeTypes.VIDEO_H264)
                .setMuxerFactory(NoMetadataMuxerFactory())
                .addListener(object : Transformer.Listener {
                    override fun onCompleted(composition: Composition, result: ExportResult) = cont.resume(Unit)
                    override fun onError(composition: Composition, result: ExportResult, e: ExportException) =
                        cont.resumeWithException(e)
                })
                .build()
            cont.invokeOnCancellation { transformer.cancel() }
            transformer.start(item, out.absolutePath)
        }
    }
}

/** Width and height as shown (rotation applied). */
private fun uprightSize(context: Context, source: Uri): Pair<Int, Int> {
    val r = MediaMetadataRetriever()
    try {
        r.setDataSource(context, source)
        val w = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)?.toIntOrNull() ?: 0
        val h = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)?.toIntOrNull() ?: 0
        val rot = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION)?.toIntOrNull() ?: 0
        require(w > 0 && h > 0) { "not a readable video" }
        return if (rot % 180 != 0) h to w else w to h
    } finally {
        r.release()
    }
}

/**
 * One render piece (ADR 0005): the original from [startMs] to [endMs], original quality — trim
 * optimisation re-encodes only up to the first key frame and copies the rest — with audio kept
 * and NO metadata (same muxer as the proxy: no GPS, no device tags). HDR stays HDR; the server
 * tone-maps it once in the final render.
 */
@OptIn(UnstableApi::class)
suspend fun cutPiece(context: Context, source: Uri, startMs: Long, endMs: Long, out: File) {
    val clip = MediaItem.ClippingConfiguration.Builder().setStartPositionMs(startMs).setEndPositionMs(endMs).build()
    val item = MediaItem.Builder().setUri(source).setClippingConfiguration(clip).build()
    withContext(Dispatchers.Main) {
        suspendCancellableCoroutine { cont ->
            val transformer = Transformer.Builder(context)
                .experimentalSetTrimOptimizationEnabled(true)
                .setMuxerFactory(NoMetadataMuxerFactory())
                .addListener(object : Transformer.Listener {
                    override fun onCompleted(composition: Composition, result: ExportResult) = cont.resume(Unit)
                    override fun onError(composition: Composition, result: ExportResult, e: ExportException) =
                        cont.resumeWithException(e)
                })
                .build()
            cont.invokeOnCancellation { transformer.cancel() }
            transformer.start(item, out.absolutePath)
        }
    }
}
