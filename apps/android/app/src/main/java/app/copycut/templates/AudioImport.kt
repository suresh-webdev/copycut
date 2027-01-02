package app.copycut.templates

import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import androidx.annotation.OptIn
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.transformer.*
import java.io.File
import java.util.UUID
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.*

/** Media3 extracts audio from a container, passing AAC through when possible.
 * Other decodable audio is converted to AAC for the MP4 muxer. */
@OptIn(UnstableApi::class)
private suspend fun extractAudio(context: Context, uri: Uri, startMs: Long, endMs: Long, out: File) {
    val source = MediaItem.Builder().setUri(uri)
        .setClippingConfiguration(MediaItem.ClippingConfiguration.Builder().setStartPositionMs(startMs).setEndPositionMs(endMs).build())
        .build()
    val item = EditedMediaItem.Builder(source).setRemoveVideo(true).build()
    withContext(Dispatchers.Main) {
        suspendCancellableCoroutine<Unit> { continuation ->
            val encoder = DefaultEncoderFactory.Builder(context)
                .setRequestedAudioEncoderSettings(AudioEncoderSettings.Builder().setBitrate(256_000).build()).build()
            val transformer = Transformer.Builder(context)
                .setAudioMimeType(MimeTypes.AUDIO_AAC)
                .setEncoderFactory(encoder)
                .addListener(object : Transformer.Listener {
                    override fun onCompleted(composition: Composition, result: ExportResult) {
                        if (continuation.isActive) continuation.resume(Unit)
                    }
                    override fun onError(composition: Composition, result: ExportResult, e: ExportException) {
                        if (continuation.isActive) continuation.resumeWithException(e)
                    }
                }).build()
            continuation.invokeOnCancellation { Handler(Looper.getMainLooper()).post { transformer.cancel() } }
            transformer.start(item, out.absolutePath)
        }
    }
}

internal suspend fun <T> withAudio(context: Context, uri: Uri, endMs: Long, use: suspend (Uri) -> T): T {
    val file = File(context.cacheDir, "sound-${UUID.randomUUID()}.m4a")
    try {
        try {
            val part = excerpt(uri.toString())
            val start = part?.start ?: 0L
            extractAudio(context, part?.let { Uri.parse(it.source) } ?: uri, start,
                start + minOf(endMs, part?.length ?: endMs), file)
            check(hasAac(context, Uri.fromFile(file)))
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw IllegalArgumentException("No playable audio. Choose an unprotected audio file or a video with sound.", e)
        }
        return use(Uri.fromFile(file))
    } finally {
        file.delete()
    }
}
