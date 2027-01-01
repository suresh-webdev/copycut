package app.copycut.render

import android.net.Uri
import app.copycut.templates.ExportSize
import app.copycut.media.isPhoto
import android.content.Context
import android.util.Log
import android.content.res.AssetManager
import android.graphics.BitmapFactory
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.opengl.EGL14
import android.opengl.EGLConfig
import android.opengl.EGLContext
import android.opengl.EGLDisplay
import android.opengl.EGLExt
import android.opengl.EGLSurface
import android.opengl.GLES20
import android.opengl.GLES30
import android.opengl.GLUtils
import android.os.Handler
import android.os.HandlerThread
import android.view.Surface
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.muxer.Mp4Muxer
import java.io.File
import java.io.FileOutputStream
import java.nio.ByteBuffer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext

/**
 * Coarsest quantiser the encoder may use on a frame (asked for; an encoder may ignore it). Android's
 * software encoder opened a detailed, moving shot at a third of the bitrate and left it soft for a
 * second; at 24 that shot gets about what the web renderer's CRF 16 spends on it.
 */
private const val MAX_QP = 24

private val WHOLE_FRAME = listOf(BoxKey(0, Rect(0.0, 0.0, 1.0, 1.0), "linear"))

/** Points per axis of a clip's colour table ([Colour.cube]). */
internal const val LUT_POINTS = 65

/**
 * Renders a project on the phone (ADR 0006), stage 1, frame by frame: for each Reel frame f,
 * every clip on screen shows exactly source frame `inFrame + (f - startFrame)` ([ClipDecoder]),
 * drawn in the web renderer's paint order on the background with its cover-fit crop, mask,
 * colour table and blocks by [Compositor]; the encoder gets the frame at [frameUs] (f). The music's AAC
 * samples are copied, not re-encoded. Output: H.264 High (where offered), BT.709, moov first,
 * no metadata. [media] holds the files the assets' uris name (`open` says otherwise for clips). Stage 2: text layers ([TextPainter],
 * fonts from [assets]) are drawn in the same paint order.
 */
@OptIn(UnstableApi::class)
class FrameRenderer(
    private val context: Context,
    private val compatible: Boolean = false,
    private val onFrame: (Long, Long) -> Unit = { _, _ -> },
) {
    private val assets: AssetManager = context.assets

    suspend fun render(plan: RenderPlan, media: File, out: File, open: (String) -> Uri = { Uri.fromFile(File(media, it)) }) = withContext(Dispatchers.Default) {
        // One blocking loop with no suspension: the GL context stays current on this thread.
        val gl = Gl(plan.width, plan.height, plan.fps, compatible)
        val callbacks = HandlerThread("copycut-frames").apply { start() }
        val muxer = Mp4Muxer.Builder(FileOutputStream(out)).setSampleCopyingEnabled(true).build()
        val decoders = HashMap<Clip, FrameSource>()
        val luts = HashMap<Clip, Int>()
        val texts = HashMap<TextItem, DrawnText>()
        val cuts = HashMap<Clip, Pair<Int, Int>>() // a cut-out's matte: the frame loaded, its texture
        var ok = false
        try {
            val music = plan.music?.let { it to MusicCopy(context, open(it.uri), muxer) }
            val compositor = Compositor(plan.width, plan.height, compatible)
            val stillCompositor by lazy { Compositor(plan.width, plan.height, true) }
            val writer = VideoWriter(gl.encoder, muxer)
            val painter = TextPainter(assets, plan.width, plan.height)
            for (f in 0 until plan.frames) {
                if (f % 25 == 0L) Log.i("CopyCutRender", "frame $f of ${plan.frames}")
                ensureActive()
                val onScreen = plan.tracks.mapNotNull { t -> t.firstOrNull { f >= it.startFrame && f < it.endFrame } }
                decoders.keys.filter { it !in onScreen }.forEach { decoders.remove(it)!!.close() }
                luts.keys.filter { it !in onScreen }.forEach { GLES20.glDeleteTextures(1, intArrayOf(luts.remove(it)!!), 0) }
                cuts.keys.filter { it !in onScreen }.forEach { GLES20.glDeleteTextures(1, intArrayOf(cuts.remove(it)!!.second), 0) }
                for (clip in onScreen) {
                    val d = decoders.getOrPut(clip) {
                        val uri = open(clip.assetUri)
                        val photo = context.isPhoto(uri)
                        if (compatible || photo) BitmapDecoder(context, uri, maxOf(plan.width, plan.height), photo)
                        else ClipDecoder(context, uri, sourceUs(clip, f, plan.fps), Handler(callbacks.looper))
                    }
                    d.show(sourceUs(clip, f, plan.fps))
                }
                GLES20.glViewport(0, 0, plan.width, plan.height)
                val bg = plan.background
                GLES20.glClearColor((bg shr 16 and 0xFF) / 255f, (bg shr 8 and 0xFF) / 255f, (bg and 0xFF) / 255f, 1f)
                GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT)
                val titles = plan.texts.filter { f >= it.startFrame && f < it.endFrame }
                // titles and the texts clips show through (mattes) keep their textures while on screen
                val inUse = titles.toSet() + onScreen.mapNotNull { it.matte }
                texts.keys.filter { it !in inUse }.forEach { GLES20.glDeleteTextures(1, intArrayOf(texts.remove(it)!!.texture), 0) }
                val draws = ArrayList<Pair<Int, () -> Unit>>()
                for (clip in onScreen) {
                    draws += clip.paint to {
                        val lut = luts.getOrPut(clip) { Colour(clip.effects).takeIf { it.active }?.let(::lutTexture) ?: 0 }
                        val time = (f - clip.startFrame) * 1000.0 / plan.fps
                        val box = boxAt(clip.box, time)
                        val boxW = box.rect.w * plan.width
                        val boxH = box.rect.h * plan.height
                        // a quarter turn fits the media to the box's sides swapped, as the web renderer does
                        val (mediaW, mediaH) = if (clip.turn == 90 || clip.turn == -90) boxH to boxW else boxW to boxH
                        // stabilization follows the source time the clip shows (a time map moves it)
                        val window = stabilizedWindow(coverWindow(mediaW, mediaH, clip.assetWidth, clip.assetHeight, clip.crop), clip.stabilization, sourceOffset(clip, f, plan.fps) * 1000.0 / plan.fps)
                        val look = blockLook(clip.blocks, time, boxW, boxH, plan.width, plan.height, (f - clip.startFrame).toInt(), clip.layerId)
                        val matte = clip.matte?.let { item ->
                            // the matte text at its own time, as the web draws its mask: its animation and opacity
                            val frame = f - item.startFrame
                            val text = textLook(item, frame, plan.fps, plan.height)
                            val alpha = text.opacity * opacityAt(item.opacity, frame * 1000.0 / plan.fps + FRAME_MS_SLACK)
                            Matte(textTexture(painter, texts, item, text.copy(opacity = 1.0)), alpha.toFloat(), clip.matteInverse)
                                .takeIf { f >= item.startFrame && f < item.endFrame } ?: Matte(DrawnText(text, 0, null), 0f, clip.matteInverse)
                        }
                        val cut = clip.matteFrames?.let { cutTexture(cuts, clip, File(media, it.dir), matteFrameAt(clip, f, plan.fps)) } ?: 0
                        val source = decoders.getValue(clip)
                        val painterForClip = if (!compatible && source is BitmapDecoder) stillCompositor else compositor
                        painterForClip.draw(source, lut, box.rect, maskInBox(clip.mask, box.rect, time), window, turnToMedia(clip.turn), look, (box.opacity * look.opacity).toFloat(), matte, cut)
                    }
                }
                for (flash in plan.warmFlashes) {
                    if (f >= flash.startFrame && f < flash.endFrame) {
                        draws += flash.paint to { compositor.drawFlash(flash, flash.opacityAt(f, plan.fps)) }
                    }
                }
                for (shape in plan.shapes) {
                    val shown = shapeFrame(shape, f, plan.fps, plan.width, plan.height) ?: continue
                    draws += shape.paint to {
                        shapeBitmap(shown, shape.fill, plan.width, plan.height)?.let { (bitmap, place) ->
                            compositor.drawBitmap(bitmap, place, shown.opacity, shape.screen)
                            bitmap.recycle()
                        }
                    }
                }
                for (item in titles) {
                    draws += item.paint to {
                        val frame = f - item.startFrame
                        val look = textLook(item, frame, plan.fps, plan.height)
                        val blocks = item.blocks?.let { blocksFrame(it, WHOLE_FRAME, frame * 1000.0 / plan.fps, plan.width, plan.height) }
                        if (item.blocks == null || blocks != null) {
                            val opacity = look.opacity * (blocks?.opacity ?: opacityAt(item.opacity, frame * 1000.0 / plan.fps + FRAME_MS_SLACK))
                            val pin = item.pin?.let { pinCorners(it, frame * 1000.0 / plan.fps) }
                            compositor.drawText(textTexture(painter, texts, item, look.copy(opacity = 1.0), blocks?.copy(opacity = 1f), pin), opacity.toFloat(), item.difference)
                        }
                    }
                }
                draws.sortedBy { it.first }.forEach { it.second() } // stable sort: bottom to top
                gl.present(frameUs(f, plan.fps))
                writer.drain(endOfStream = false)
                onFrame(f + 1, plan.frames)
            }
            gl.encoder.signalEndOfInputStream()
            writer.drain(endOfStream = true, frames = plan.frames)
            music?.let { (m, copy) -> copy.copy(frameUs(msToFrame(m.offsetMs, plan.fps), plan.fps), frameUs(plan.frames, plan.fps)) }
            ok = true
        } finally {
            decoders.values.forEach { it.close() }
            luts.values.forEach { GLES20.glDeleteTextures(1, intArrayOf(it), 0) }
            texts.values.forEach { GLES20.glDeleteTextures(1, intArrayOf(it.texture), 0) }
            cuts.values.forEach { GLES20.glDeleteTextures(1, intArrayOf(it.second), 0) }
            gl.close()
            callbacks.quitSafely()
            if (ok) muxer.close() else runCatching { muxer.close() }
            if (!ok) out.delete()
        }
    }

    /**
     * The text's texture for [shape] (its look at full opacity: a fade reuses the pixels),
     * painted again only when the letters, their spacing, scale or place change.
     */
    private fun textTexture(painter: TextPainter, texts: HashMap<TextItem, DrawnText>, item: TextItem, shape: TextLook, blocks: ShapeFrame? = null, pin: List<Double>? = null): DrawnText {
        val last = texts[item]
        if (last?.look == shape && last.blocks == blocks && last.pin == pin) return last
        val painted = painter.draw(item, shape, blocks, pin)
        val texture = last?.texture ?: IntArray(1).also { GLES20.glGenTextures(1, it, 0) }[0]
        if (painted != null) {
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texture)
            for (p in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_NEAREST)
            for (p in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_CLAMP_TO_EDGE)
            GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, painted.first, 0)
            painted.first.recycle()
        }
        return DrawnText(shape, texture, painted?.second, blocks, pin).also { texts[item] = it }
    }

    /**
     * The texture holding matte frame [index] of a cut-out (ADR 0009): a grey PNG, its red channel
     * the coverage, row 0 the top of the source picture. Read again only when the frame changes.
     */
    private fun cutTexture(cuts: HashMap<Clip, Pair<Int, Int>>, clip: Clip, dir: File, index: Int): Int {
        val last = cuts[clip]
        if (last?.first == index) return last.second
        val bitmap = checkNotNull(BitmapFactory.decodeFile(File(dir, matteFrameName(index)).path)) { "matte frame $index of ${clip.layerId} is missing" }
        val texture = last?.second ?: IntArray(1).also { GLES20.glGenTextures(1, it, 0) }[0]
        GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texture)
        for (p in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_LINEAR)
        for (p in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_CLAMP_TO_EDGE)
        GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, bitmap, 0)
        bitmap.recycle()
        cuts[clip] = index to texture
        return texture
    }

    /** EGL on the encoder's input surface (recordable, GLES 3 for the 3D colour table). */
    private class Gl(width: Int, height: Int, fps: Int, compatible: Boolean) : AutoCloseable {
        val encoder: MediaCodec = videoEncoder(width, height, fps, compatible)
        private val input: Surface = encoder.createInputSurface()
        private val display: EGLDisplay = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY)
        private val context: EGLContext
        private val surface: EGLSurface

        init {
            val version = IntArray(2)
            check(EGL14.eglInitialize(display, version, 0, version, 1)) { "no EGL" }
            val attribs = intArrayOf(
                EGL14.EGL_RED_SIZE, 8, EGL14.EGL_GREEN_SIZE, 8, EGL14.EGL_BLUE_SIZE, 8, EGL14.EGL_ALPHA_SIZE, 8,
                EGL14.EGL_RENDERABLE_TYPE, EGLExt.EGL_OPENGL_ES3_BIT_KHR, EGL_RECORDABLE_ANDROID, 1, EGL14.EGL_NONE,
            )
            val configs = arrayOfNulls<EGLConfig>(1)
            val count = IntArray(1)
            check(EGL14.eglChooseConfig(display, attribs, 0, configs, 0, 1, count, 0) && count[0] > 0) { "no EGL config" }
            context = EGL14.eglCreateContext(display, configs[0], EGL14.EGL_NO_CONTEXT, intArrayOf(EGL14.EGL_CONTEXT_CLIENT_VERSION, 3, EGL14.EGL_NONE), 0)
            surface = EGL14.eglCreateWindowSurface(display, configs[0], input, intArrayOf(EGL14.EGL_NONE), 0)
            check(EGL14.eglMakeCurrent(display, surface, surface, context)) { "EGL makeCurrent failed" }
            try {
                encoder.start()
            } catch (e: Exception) {
                close()
                throw e
            }
        }

        fun present(timeUs: Long) {
            EGLExt.eglPresentationTimeANDROID(display, surface, timeUs * 1000)
            check(EGL14.eglSwapBuffers(display, surface)) { "EGL swap failed" }
        }

        override fun close() {
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT)
            EGL14.eglDestroySurface(display, surface)
            EGL14.eglDestroyContext(display, context)
            EGL14.eglTerminate(display)
            input.release()
            runCatching { encoder.stop() }
            encoder.release()
        }

        private companion object {
            const val EGL_RECORDABLE_ANDROID = 0x3142

            fun videoEncoder(width: Int, height: Int, fps: Int, compatible: Boolean): MediaCodec {
                val mime = MediaFormat.MIMETYPE_VIDEO_AVC
                val format = MediaFormat.createVideoFormat(mime, width, height).apply {
                    setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                    setInteger(MediaFormat.KEY_BIT_RATE, ExportSize(width, height).bitrate)
                    setInteger(MediaFormat.KEY_FRAME_RATE, fps)
                    setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
                    setInteger(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.COLOR_STANDARD_BT709)
                    setInteger(MediaFormat.KEY_COLOR_TRANSFER, MediaFormat.COLOR_TRANSFER_SDR_VIDEO)
                    setInteger(MediaFormat.KEY_COLOR_RANGE, MediaFormat.COLOR_RANGE_LIMITED)
                    if (!compatible) setInteger(MediaFormat.KEY_VIDEO_QP_MAX, MAX_QP)
                }
                val codec = MediaCodec.createEncoderByType(mime)
                val high = codec.codecInfo.getCapabilitiesForType(mime).profileLevels
                    .filter { it.profile == MediaCodecInfo.CodecProfileLevel.AVCProfileHigh }.maxByOrNull { it.level }
                if (!compatible && high != null) {
                    format.setInteger(MediaFormat.KEY_PROFILE, high.profile)
                    format.setInteger(MediaFormat.KEY_LEVEL, high.level)
                }
                try {
                    codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                    return codec
                } catch (e: Exception) {
                    codec.release()
                    throw e
                }
            }
        }
    }

    private companion object {
        /** [Colour.cube] as a 3D texture, R along x (trilinear, as Media3's `SingleColorLut`). */
        fun lutTexture(colour: Colour): Int {
            val n = LUT_POINTS
            val cube = colour.cube(n)
            val data = ByteBuffer.allocateDirect(n * n * n * 3)
            for (b in 0 until n) for (g in 0 until n) for (r in 0 until n) {
                val v = cube[r][g][b]
                data.put((v shr 16).toByte()).put((v shr 8).toByte()).put(v.toByte())
            }
            data.position(0)
            val tex = IntArray(1)
            GLES20.glGenTextures(1, tex, 0)
            GLES20.glBindTexture(GLES30.GL_TEXTURE_3D, tex[0])
            GLES20.glPixelStorei(GLES20.GL_UNPACK_ALIGNMENT, 1)
            GLES30.glTexImage3D(GLES30.GL_TEXTURE_3D, 0, GLES30.GL_RGB8, n, n, n, 0, GLES20.GL_RGB, GLES20.GL_UNSIGNED_BYTE, data)
            for (p in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES30.GL_TEXTURE_3D, p, GLES20.GL_LINEAR)
            for (p in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T, GLES30.GL_TEXTURE_WRAP_R)) GLES20.glTexParameteri(GLES30.GL_TEXTURE_3D, p, GLES20.GL_CLAMP_TO_EDGE)
            return tex[0]
        }
    }
}
