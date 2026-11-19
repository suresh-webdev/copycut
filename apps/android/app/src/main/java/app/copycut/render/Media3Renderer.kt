package app.copycut.render

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import androidx.annotation.OptIn
import androidx.media3.common.Effect
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.OverlaySettings
import androidx.media3.common.VideoCompositorSettings
import androidx.media3.common.util.Size
import androidx.media3.common.util.UnstableApi
import androidx.media3.effect.Crop
import androidx.media3.effect.StaticOverlaySettings
import androidx.media3.effect.Presentation
import androidx.media3.effect.SingleColorLut
import androidx.media3.transformer.Composition
import androidx.media3.transformer.DefaultEncoderFactory
import androidx.media3.transformer.EditedMediaItem
import androidx.media3.transformer.EditedMediaItemSequence
import androidx.media3.transformer.Effects
import androidx.media3.transformer.ExportException
import androidx.media3.transformer.ExportResult
import androidx.media3.transformer.Transformer
import androidx.media3.transformer.VideoEncoderSettings
import java.io.File
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

/** Encoder bitrate for a 1080x1920 delivery (high, as the web renderer's CRF 16). */
private const val VIDEO_BITRATE = 20_000_000

/**
 * Renders a project on the phone with Media3 (ADR 0006), stage 1: the background, every video
 * clip in its box with its cover-fit crop, mask and colour, composited track by track in the
 * web renderer's paint order, and the music. [media] holds the files the assets' uris name.
 */
@OptIn(UnstableApi::class)
class Media3Renderer(private val context: Context) {
    suspend fun render(plan: RenderPlan, media: File, out: File) {
        val composition = withContext(Dispatchers.Default) { composition(plan, media) } // colour tables are heavy
        val encoders = DefaultEncoderFactory.Builder(context)
            .setRequestedVideoEncoderSettings(VideoEncoderSettings.Builder().setBitrate(VIDEO_BITRATE).build())
            .build()
        withContext(Dispatchers.Main) { // Transformer runs on a Looper thread
            suspendCancellableCoroutine { cont ->
                val transformer = Transformer.Builder(context)
                    .setVideoMimeType(MimeTypes.VIDEO_H264)
                    .setEncoderFactory(encoders)
                    .addListener(object : Transformer.Listener {
                        override fun onCompleted(composition: Composition, result: ExportResult) = cont.resume(Unit)
                        override fun onError(composition: Composition, result: ExportResult, e: ExportException) =
                            cont.resumeWithException(e)
                    })
                    .build()
                cont.invokeOnCancellation { transformer.cancel() }
                transformer.start(composition, out.absolutePath)
            }
        }
    }

    /**
     * Media3's compositor draws input 0 ON TOP (it paints the inputs last to first), so the
     * sequences go top track first and the background last; [Placement] maps them back.
     */
    private fun composition(plan: RenderPlan, media: File): Composition {
        val background = solidImage(plan.width, plan.height, plan.background, File(context.cacheDir, "copycut-background.png"))
        val sequences = plan.tracks.reversed().map { trackSequence(plan, it, media) }.toMutableList()
        sequences += EditedMediaItemSequence.Builder(
            EditedMediaItem.Builder(
                MediaItem.Builder().setUri(background.toURI().toString()).setImageDurationMs(plan.durationMs).build(),
            ).setFrameRate(plan.fps).build(),
        ).build()
        plan.music?.let { m ->
            val clip = MediaItem.ClippingConfiguration.Builder()
                .setStartPositionMs(m.offsetMs).setEndPositionMs(m.offsetMs + plan.durationMs).build()
            val item = MediaItem.Builder().setUri(File(media, m.uri).toURI().toString()).setClippingConfiguration(clip).build()
            sequences += EditedMediaItemSequence.Builder(EditedMediaItem.Builder(item).setRemoveVideo(true).build()).build()
        }
        return Composition.Builder(sequences)
            .setVideoCompositorSettings(Placement(plan))
            .build()
    }

    /** One track: its clips in frame order, with gaps where nothing on it shows. */
    private fun trackSequence(plan: RenderPlan, clips: List<Clip>, media: File): EditedMediaItemSequence {
        val builder = EditedMediaItemSequence.Builder().experimentalSetForceVideoTrack(true) // may start with a gap
        var at = 0L
        for (clip in clips) {
            if (clip.startFrame > at) builder.addGap(frameUs(clip.startFrame, plan.fps) - frameUs(at, plan.fps))
            builder.addItem(clipItem(plan, clip, media))
            at = clip.endFrame
        }
        if (plan.frames > at) builder.addGap(frameUs(plan.frames, plan.fps) - frameUs(at, plan.fps))
        return builder.build()
    }

    private fun clipItem(plan: RenderPlan, clip: Clip, media: File): EditedMediaItem {
        val cut = MediaItem.ClippingConfiguration.Builder() // whole frames, as the web renderer's trim
            .setStartPositionUs(frameUs(clip.inFrame, plan.fps))
            .setEndPositionUs(frameUs(clip.inFrame + clip.endFrame - clip.startFrame, plan.fps))
            .build()
        val item = MediaItem.Builder().setUri(File(media, clip.assetUri).toURI().toString()).setClippingConfiguration(cut).build()
        val w = clip.window // source-relative, y down → Crop's NDC, y up
        val effects = mutableListOf<Effect>(
            Crop((2 * w.x - 1).toFloat(), (2 * (w.x + w.w) - 1).toFloat(), (1 - 2 * (w.y + w.h)).toFloat(), (1 - 2 * w.y).toFloat()),
            Presentation.createForWidthAndHeight(boxPx(clip.box.w, plan.width), boxPx(clip.box.h, plan.height), Presentation.LAYOUT_STRETCH_TO_FIT),
        )
        val colour = Colour(clip.effects)
        if (colour.active) effects += SingleColorLut.createFromCube(colour.cube())
        if (clip.mask.isNotEmpty()) effects += MaskEffect { timeUs -> windowInBox(clip, timeUs, plan.fps) }
        return EditedMediaItem.Builder(item).setRemoveAudio(true).setEffects(Effects(listOf(), effects)).build()
    }

    /** Places each track's current clip in its box; a track with nothing showing is hidden. */
    private class Placement(private val plan: RenderPlan) : VideoCompositorSettings {
        override fun getOutputSize(inputSizes: List<Size>): Size = Size(plan.width, plan.height)

        override fun getOverlaySettings(inputId: Int, presentationTimeUs: Long): OverlaySettings {
            val track = plan.tracks.size - 1 - inputId // inputs run top track first
            if (track < 0) return StaticOverlaySettings.Builder().build() // the background, last
            val frame = Math.round(presentationTimeUs * plan.fps / 1_000_000.0)
            val clip = plan.tracks[track].firstOrNull { frame >= it.startFrame && frame < it.endFrame }
                ?: return StaticOverlaySettings.Builder().setAlphaScale(0f).build()
            val cx = clip.box.x + clip.box.w / 2
            val cy = clip.box.y + clip.box.h / 2
            return StaticOverlaySettings.Builder()
                .setBackgroundFrameAnchor((2 * cx - 1).toFloat(), (1 - 2 * cy).toFloat())
                .build()
        }
    }

    private fun solidImage(width: Int, height: Int, argb: Int, file: File): File {
        val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        Canvas(bmp).drawColor(argb)
        file.outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
        bmp.recycle()
        return file
    }

    companion object {
        fun boxPx(rel: Double, size: Int): Int = maxOf(2, (Math.round(rel * size / 2.0) * 2).toInt())

        /** The clip's mask window at a composition time, in the clip box's own units. */
        fun windowInBox(clip: Clip, timeUs: Long, fps: Int): Rect {
            val m = maskAt(clip.mask, timeUs / 1000.0 - clip.startFrame * 1000.0 / fps) // layer time, as Sequence
            val b = clip.box
            return Rect((m.x - b.x) / b.w, (m.y - b.y) / b.h, m.w / b.w, m.h / b.h)
        }
    }
}
