package app.copycut.render

import android.content.res.AssetManager
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaExtractor
import android.media.MediaFormat
import android.opengl.EGL14
import android.opengl.EGLConfig
import android.opengl.EGLContext
import android.opengl.EGLDisplay
import android.opengl.EGLExt
import android.opengl.EGLSurface
import android.opengl.GLES11Ext
import android.opengl.GLES20
import android.opengl.GLES30
import android.opengl.GLUtils
import android.os.Handler
import android.os.HandlerThread
import android.view.Surface
import androidx.annotation.OptIn
import androidx.media3.common.util.MediaFormatUtil
import androidx.media3.common.util.UnstableApi
import androidx.media3.muxer.BufferInfo
import androidx.media3.muxer.Mp4Muxer
import java.io.File
import java.io.FileOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext

/** Encoder bitrate for a 1080x1920 delivery (high, as the web renderer's CRF 16). */
private const val VIDEO_BITRATE = 20_000_000

/**
 * Renders a project on the phone (ADR 0006), stage 1, frame by frame: for each Reel frame f,
 * every clip on screen shows exactly source frame `inFrame + (f - startFrame)` ([ClipDecoder]),
 * drawn in the web renderer's paint order on the background with its cover-fit crop, mask and
 * colour table in one shader; the encoder gets the frame at [frameUs] (f). The music's AAC
 * samples are copied, not re-encoded. Output: H.264 High (where offered), BT.709, moov first,
 * no metadata. [media] holds the files the assets' uris name. Stage 2: text layers ([TextPainter],
 * fonts from [assets]) are drawn in the same paint order.
 */
@OptIn(UnstableApi::class)
class FrameRenderer(private val assets: AssetManager) {
    /** A text layer's pixels as a texture; [look] is what they were drawn for. */
    private class DrawnText(val look: TextLook, val texture: Int, val place: android.graphics.Rect?)

    suspend fun render(plan: RenderPlan, media: File, out: File) = withContext(Dispatchers.Default) {
        // One blocking loop with no suspension: the GL context stays current on this thread.
        val callbacks = HandlerThread("copycut-frames").apply { start() }
        val gl = Gl(plan.width, plan.height, plan.fps)
        val muxer = Mp4Muxer.Builder(FileOutputStream(out)).setSampleCopyingEnabled(true).build()
        val decoders = HashMap<Clip, ClipDecoder>()
        val luts = HashMap<Clip, Int>()
        val texts = HashMap<TextItem, DrawnText>()
        var ok = false
        try {
            val music = plan.music?.let { it to MusicCopy(File(media, it.uri), muxer) }
            val compositor = Compositor()
            val writer = VideoWriter(gl.encoder, muxer)
            val painter = TextPainter(assets, plan.width, plan.height)
            for (f in 0 until plan.frames) {
                ensureActive()
                val onScreen = plan.tracks.mapNotNull { t -> t.firstOrNull { f >= it.startFrame && f < it.endFrame } }
                decoders.keys.filter { it !in onScreen }.forEach { decoders.remove(it)!!.close() }
                luts.keys.filter { it !in onScreen }.forEach { GLES20.glDeleteTextures(1, intArrayOf(luts.remove(it)!!), 0) }
                for (clip in onScreen) {
                    val d = decoders.getOrPut(clip) {
                        ClipDecoder(File(media, clip.assetUri), sourceUs(clip, f, plan.fps), plan.fps, Handler(callbacks.looper))
                    }
                    d.show(sourceUs(clip, f, plan.fps))
                }
                GLES20.glViewport(0, 0, plan.width, plan.height)
                val bg = plan.background
                GLES20.glClearColor((bg shr 16 and 0xFF) / 255f, (bg shr 8 and 0xFF) / 255f, (bg and 0xFF) / 255f, 1f)
                GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT)
                val titles = plan.texts.filter { f >= it.startFrame && f < it.endFrame }
                texts.keys.filter { it !in titles }.forEach { GLES20.glDeleteTextures(1, intArrayOf(texts.remove(it)!!.texture), 0) }
                val draws = ArrayList<Pair<Int, () -> Unit>>()
                for (clip in onScreen) {
                    draws += clip.paint to {
                        val lut = luts.getOrPut(clip) { Colour(clip.effects).takeIf { it.active }?.let(::lutTexture) ?: 0 }
                        val time = (f - clip.startFrame) * 1000.0 / plan.fps
                        val box = boxAt(clip.box, time)
                        val boxW = box.rect.w * plan.width
                        val boxH = box.rect.h * plan.height
                        val window = stabilizedWindow(coverWindow(boxW, boxH, clip.assetWidth, clip.assetHeight, clip.crop), clip.stabilization, time)
                        val look = blockLook(clip.blocks, time, boxW, boxH, plan.width, plan.height)
                        compositor.draw(decoders.getValue(clip), lut, box.rect, maskInBox(clip.mask, box.rect, time), window, look, (box.opacity * look.opacity).toFloat())
                    }
                }
                for (flash in plan.warmFlashes) {
                    if (f >= flash.startFrame && f < flash.endFrame) {
                        draws += flash.paint to { compositor.drawFlash(flash, flash.opacityAt(f, plan.fps), plan.width, plan.height) }
                    }
                }
                for (item in titles) {
                    draws += item.paint to {
                        val frame = f - item.startFrame
                        val look = textLook(item, frame, plan.fps, plan.height)
                        val opacity = look.opacity * opacityAt(item.opacity, frame * 1000.0 / plan.fps + FRAME_MS_SLACK)
                        compositor.drawText(textTexture(painter, texts, item, look.copy(opacity = 1.0)), opacity.toFloat(), plan.width, plan.height)
                    }
                }
                draws.sortedBy { it.first }.forEach { it.second() } // stable sort: bottom to top
                gl.present(frameUs(f, plan.fps))
                writer.drain(endOfStream = false)
            }
            gl.encoder.signalEndOfInputStream()
            writer.drain(endOfStream = true)
            music?.let { (m, copy) -> copy.copy(frameUs(msToFrame(m.offsetMs, plan.fps), plan.fps), frameUs(plan.frames, plan.fps)) }
            ok = true
        } finally {
            decoders.values.forEach { it.close() }
            luts.values.forEach { GLES20.glDeleteTextures(1, intArrayOf(it), 0) }
            texts.values.forEach { GLES20.glDeleteTextures(1, intArrayOf(it.texture), 0) }
            gl.close()
            callbacks.quitSafely()
            runCatching { muxer.close() }
            if (!ok) out.delete()
        }
    }

    /**
     * The text's texture for [shape] (its look at full opacity: a fade reuses the pixels),
     * painted again only when the letters, their spacing, scale or place change.
     */
    private fun textTexture(painter: TextPainter, texts: HashMap<TextItem, DrawnText>, item: TextItem, shape: TextLook): DrawnText {
        val last = texts[item]
        if (last?.look == shape) return last
        val painted = painter.draw(item, shape)
        val texture = last?.texture ?: IntArray(1).also { GLES20.glGenTextures(1, it, 0) }[0]
        if (painted != null) {
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texture)
            for (p in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_NEAREST)
            for (p in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_CLAMP_TO_EDGE)
            GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, painted.first, 0)
            painted.first.recycle()
        }
        return DrawnText(shape, texture, painted?.second).also { texts[item] = it }
    }

    /** EGL on the encoder's input surface (recordable, GLES 3 for the 3D colour table). */
    private class Gl(width: Int, height: Int, fps: Int) : AutoCloseable {
        val encoder: MediaCodec = videoEncoder(width, height, fps)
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
            encoder.start()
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

            fun videoEncoder(width: Int, height: Int, fps: Int): MediaCodec {
                val mime = MediaFormat.MIMETYPE_VIDEO_AVC
                val format = MediaFormat.createVideoFormat(mime, width, height).apply {
                    setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                    setInteger(MediaFormat.KEY_BIT_RATE, VIDEO_BITRATE)
                    setInteger(MediaFormat.KEY_FRAME_RATE, fps)
                    setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
                    setInteger(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.COLOR_STANDARD_BT709)
                    setInteger(MediaFormat.KEY_COLOR_TRANSFER, MediaFormat.COLOR_TRANSFER_SDR_VIDEO)
                    setInteger(MediaFormat.KEY_COLOR_RANGE, MediaFormat.COLOR_RANGE_LIMITED)
                }
                val codec = MediaCodec.createEncoderByType(mime)
                val high = codec.codecInfo.getCapabilitiesForType(mime).profileLevels
                    .filter { it.profile == MediaCodecInfo.CodecProfileLevel.AVCProfileHigh }.maxByOrNull { it.level }
                if (high != null) {
                    format.setInteger(MediaFormat.KEY_PROFILE, high.profile)
                    format.setInteger(MediaFormat.KEY_LEVEL, high.level)
                }
                return codec.apply { configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE) }
            }
        }
    }

    /** Moves encoded frames into the muxer; the video track is added once the encoder knows its format. */
    private class VideoWriter(private val encoder: MediaCodec, private val muxer: Mp4Muxer) {
        private val info = MediaCodec.BufferInfo()
        private var track = -1

        fun drain(endOfStream: Boolean) {
            while (true) {
                val index = encoder.dequeueOutputBuffer(info, if (endOfStream) 10_000 else 0)
                when {
                    index == MediaCodec.INFO_TRY_AGAIN_LATER -> if (!endOfStream) return
                    index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED ->
                        track = muxer.addTrack(MediaFormatUtil.createFormatFromMediaFormat(encoder.outputFormat))
                    index >= 0 -> {
                        val buffer = encoder.getOutputBuffer(index)!!
                        if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0 && info.size > 0) {
                            check(track >= 0) { "encoder output before its format" }
                            buffer.position(info.offset).limit(info.offset + info.size)
                            muxer.writeSampleData(track, buffer, BufferInfo(info.presentationTimeUs, info.size, info.flags))
                        }
                        encoder.releaseOutputBuffer(index, false)
                        if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) return
                    }
                }
            }
        }
    }

    /** The music's own encoded samples for the Reel's span, shifted to start at 0 (no re-encode). */
    private class MusicCopy(file: File, private val muxer: Mp4Muxer) {
        private val extractor = MediaExtractor().apply { setDataSource(file.absolutePath) }
        private val track: Int

        init {
            val index = (0 until extractor.trackCount).first {
                extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME)!!.startsWith("audio/")
            }
            extractor.selectTrack(index)
            track = muxer.addTrack(MediaFormatUtil.createFormatFromMediaFormat(extractor.getTrackFormat(index)))
        }

        fun copy(offsetUs: Long, durationUs: Long) {
            val buffer = ByteBuffer.allocateDirect(1 shl 20)
            extractor.seekTo(offsetUs, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)
            try {
                while (true) {
                    val size = extractor.readSampleData(buffer, 0)
                    val t = extractor.sampleTime
                    if (size < 0 || t - offsetUs >= durationUs) break
                    if (t >= offsetUs) {
                        buffer.position(0).limit(size)
                        muxer.writeSampleData(track, buffer, BufferInfo(t - offsetUs, size, MediaCodec.BUFFER_FLAG_KEY_FRAME))
                    }
                    extractor.advance()
                }
            } finally {
                extractor.release()
            }
        }
    }

    /**
     * Draws one clip's box: the source window ([Clip.window], cover-fit) stretched over the box,
     * pixels outside the mask discarded so lower tracks show, then the colour table.
     */
    private class Compositor {
        private val program = link(VERTEX, FRAGMENT)
        private val quad = ByteBuffer.allocateDirect(8 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer()
            .put(floatArrayOf(0f, 0f, 1f, 0f, 0f, 1f, 1f, 1f)).position(0)
        private val aPos = GLES20.glGetAttribLocation(program, "aPos")
        private fun u(name: String) = GLES20.glGetUniformLocation(program, name)
        private val uBox = u("uBox")
        private val uTex = u("uTex")
        private val uWindow = u("uWindow")
        private val uMask = u("uMask")
        private val uLutOn = u("uLutOn")
        private val uLutN = u("uLutN")
        private val uSrc = u("uSrc")
        private val uLut = u("uLut")
        private val uOpacity = u("uOpacity")
        private val uToSourceU = u("uToSourceU")
        private val uToSourceV = u("uToSourceV")
        private val uShown = u("uShown")
        private val uShownEdge = u("uShownEdge")
        private val uFilterN = u("uFilterN")
        private val uFilter = u("uFilter")
        private val flashProgram by lazy { link(VERTEX, FLASH_FRAGMENT) }
        private val textProgram by lazy { link(VERTEX, TEXT_FRAGMENT) }

        /** Premultiplied text pixels, one texel per output pixel at the text's place (frame px, y down). */
        fun drawText(text: DrawnText, opacity: Float, width: Int, height: Int) {
            val place = text.place ?: return
            if (opacity <= 0f) return
            val program = textProgram
            GLES20.glUseProgram(program)
            GLES20.glUniform4f(GLES20.glGetUniformLocation(program, "uBox"), 2f * place.left / width - 1, 1 - 2f * place.top / height,
                2f * place.right / width - 1, 1 - 2f * place.bottom / height)
            GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, text.texture)
            GLES20.glUniform1i(GLES20.glGetUniformLocation(program, "uText"), 0)
            GLES20.glUniform1f(GLES20.glGetUniformLocation(program, "uOpacity"), opacity)
            val position = GLES20.glGetAttribLocation(program, "aPos")
            GLES20.glEnableVertexAttribArray(position)
            GLES20.glVertexAttribPointer(position, 2, GLES20.GL_FLOAT, false, 0, quad)
            GLES20.glEnable(GLES20.GL_BLEND)
            GLES20.glBlendFunc(GLES20.GL_ONE, GLES20.GL_ONE_MINUS_SRC_ALPHA)
            GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
            GLES20.glDisable(GLES20.GL_BLEND)
            check(GLES20.glGetError() == GLES20.GL_NO_ERROR) { "GL text draw failed" }
        }

        fun drawFlash(flash: WarmFlash, opacity: Float, width: Int, height: Int) {
            if (opacity <= 0f) return
            val program = flashProgram
            fun location(name: String) = GLES20.glGetUniformLocation(program, name)
            GLES20.glUseProgram(program)
            GLES20.glUniform4f(location("uBox"), -1f, 1f, 1f, -1f)
            val radians = Math.toRadians(flash.angle)
            val dx = kotlin.math.sin(radians) * width
            val dy = -kotlin.math.cos(radians) * height
            val length = kotlin.math.abs(dx) + kotlin.math.abs(dy)
            GLES20.glUniform2f(location("uDirection"), (dx / length).toFloat(), (dy / length).toFloat())
            GLES20.glUniform1f(location("uOpacity"), opacity)
            for ((i, color) in flash.colors.withIndex()) {
                GLES20.glUniform3f(location("uColor$i"), (color shr 16 and 255) / 255f,
                    (color shr 8 and 255) / 255f, (color and 255) / 255f)
            }
            val position = GLES20.glGetAttribLocation(program, "aPos")
            GLES20.glEnableVertexAttribArray(position)
            GLES20.glVertexAttribPointer(position, 2, GLES20.GL_FLOAT, false, 0, quad)
            GLES20.glEnable(GLES20.GL_BLEND)
            GLES20.glBlendFunc(GLES20.GL_SRC_ALPHA, GLES20.GL_ONE_MINUS_SRC_ALPHA)
            GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
            GLES20.glDisable(GLES20.GL_BLEND)
            check(GLES20.glGetError() == GLES20.GL_NO_ERROR) { "GL flash draw failed" }
        }

        fun draw(source: ClipDecoder, lut: Int, b: Rect, mask: Rect, window: Rect, look: BlockLook, opacity: Float) {
            val shown = look.shown
            if (opacity <= 0f || shown == null) return
            GLES20.glUseProgram(program)
            val t = look.toSource
            GLES20.glUniform3f(uToSourceU, t.a.toFloat(), t.b.toFloat(), t.c.toFloat())
            GLES20.glUniform3f(uToSourceV, t.d.toFloat(), t.e.toFloat(), t.f.toFloat())
            GLES20.glUniform4f(uShown, shown.x0.toFloat(), shown.y0.toFloat(), shown.x1.toFloat(), shown.y1.toFloat())
            GLES20.glUniform3f(uShownEdge, shown.a.toFloat(), shown.b.toFloat(), shown.c.toFloat())
            val filters = FloatArray(4 * 3 * look.filters.size) { look.filters[it / 12][it % 12].toFloat() }
            GLES20.glUniform1i(uFilterN, look.filters.size)
            if (filters.isNotEmpty()) GLES20.glUniform4fv(uFilter, filters.size / 4, filters, 0)
            GLES20.glUniform4f(uBox, (2 * b.x - 1).toFloat(), (1 - 2 * b.y).toFloat(), (2 * (b.x + b.w) - 1).toFloat(), (1 - 2 * (b.y + b.h)).toFloat())
            GLES20.glUniformMatrix4fv(uTex, 1, false, source.matrix, 0)
            val w = window
            GLES20.glUniform4f(uWindow, w.x.toFloat(), w.y.toFloat(), w.w.toFloat(), w.h.toFloat())
            GLES20.glUniform4f(uMask, mask.x.toFloat(), mask.y.toFloat(), (mask.x + mask.w).toFloat(), (mask.y + mask.h).toFloat())
            GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
            GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, source.texture)
            GLES20.glUniform1i(uSrc, 0)
            GLES20.glActiveTexture(GLES20.GL_TEXTURE1)
            GLES20.glBindTexture(GLES30.GL_TEXTURE_3D, lut)
            GLES20.glUniform1i(uLut, 1)
            GLES20.glUniform1f(uLutOn, if (lut != 0) 1f else 0f)
            GLES20.glUniform1f(uLutN, LUT_POINTS.toFloat())
            GLES20.glUniform1f(uOpacity, opacity)
            GLES20.glEnableVertexAttribArray(aPos)
            GLES20.glVertexAttribPointer(aPos, 2, GLES20.GL_FLOAT, false, 0, quad)
            if (opacity < 1f) {
                GLES20.glEnable(GLES20.GL_BLEND)
                GLES20.glBlendFunc(GLES20.GL_SRC_ALPHA, GLES20.GL_ONE_MINUS_SRC_ALPHA)
            }
            GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
            if (opacity < 1f) GLES20.glDisable(GLES20.GL_BLEND)
            check(GLES20.glGetError() == GLES20.GL_NO_ERROR) { "GL draw failed" }
        }

        private companion object {
            const val VERTEX = """#version 300 es
                in vec2 aPos; // box units, y down
                uniform vec4 uBox; // NDC: left, top, right, bottom
                out vec2 vBox;
                void main() {
                  vBox = aPos;
                  gl_Position = vec4(mix(uBox.x, uBox.z, aPos.x), mix(uBox.y, uBox.w, aPos.y), 0.0, 1.0);
                }"""

            const val FLASH_FRAGMENT = """#version 300 es
                precision highp float;
                uniform vec2 uDirection;
                uniform float uOpacity;
                uniform vec3 uColor0;
                uniform vec3 uColor1;
                uniform vec3 uColor2;
                in vec2 vBox;
                out vec4 outColor;
                void main() {
                  float t = clamp(dot(vBox - vec2(0.5), uDirection) + 0.5, 0.0, 1.0);
                  vec3 c = t < 0.5 ? mix(uColor0, uColor1, 2.0 * t) :
                    mix(uColor1, uColor2, 2.0 * t - 1.0);
                  outColor = vec4(c, uOpacity);
                }"""

            const val TEXT_FRAGMENT = """#version 300 es
                precision highp float;
                uniform sampler2D uText;
                uniform float uOpacity;
                in vec2 vBox;
                out vec4 outColor;
                void main() { outColor = texture(uText, vBox) * uOpacity; }"""

            // The source window is source-relative with y down; SurfaceTexture coordinates have y up.
            const val FRAGMENT = """#version 300 es
                #extension GL_OES_EGL_image_external_essl3 : require
                precision highp float;
                uniform samplerExternalOES uSrc;
                uniform highp sampler3D uLut;
                uniform mat4 uTex;
                uniform vec4 uWindow; // x, y, w, h
                uniform vec4 uMask;   // x0, y0, x1, y1 in box units
                uniform float uLutOn;
                uniform float uLutN;
                uniform float uOpacity;
                uniform vec3 uToSourceU; // Blocks.kt Affine: box point -> the point before the transform
                uniform vec3 uToSourceV;
                uniform vec4 uShown;     // clip shape: x0, y0, x1, y1 in box units
                uniform vec3 uShownEdge; // and a*u + b*v <= c
                uniform int uFilterN;
                uniform vec4 uFilter[21]; // 7 CSS filter steps x 3 rows (r, g, b, offset)
                in vec2 vBox;
                out vec4 outColor;
                void main() {
                  if (vBox.x < uMask.x || vBox.x > uMask.z || vBox.y < uMask.y || vBox.y > uMask.w) discard;
                  vec2 p = vec2(dot(uToSourceU, vec3(vBox, 1.0)), dot(uToSourceV, vec3(vBox, 1.0)));
                  if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) discard;
                  if (p.x < uShown.x || p.x > uShown.z || p.y < uShown.y || p.y > uShown.w || dot(uShownEdge.xy, p) > uShownEdge.z) discard;
                  vec2 s = uWindow.xy + p * uWindow.zw;
                  vec3 c = texture(uSrc, (uTex * vec4(s.x, 1.0 - s.y, 0.0, 1.0)).xy).rgb;
                  if (uLutOn > 0.5) c = texture(uLut, c * ((uLutN - 1.0) / uLutN) + 0.5 / uLutN).rgb;
                  for (int i = 0; i < 7; i++) {
                    if (i >= uFilterN) break;
                    vec4 v = vec4(c, 1.0);
                    c = clamp(vec3(dot(uFilter[3 * i], v), dot(uFilter[3 * i + 1], v), dot(uFilter[3 * i + 2], v)), 0.0, 1.0);
                  }
                  outColor = vec4(c, uOpacity);
                }"""

            fun link(vertex: String, fragment: String): Int {
                fun shader(type: Int, src: String) = GLES20.glCreateShader(type).also {
                    GLES20.glShaderSource(it, src)
                    GLES20.glCompileShader(it)
                    val ok = IntArray(1)
                    GLES20.glGetShaderiv(it, GLES20.GL_COMPILE_STATUS, ok, 0)
                    check(ok[0] != 0) { "shader: " + GLES20.glGetShaderInfoLog(it) }
                }
                return GLES20.glCreateProgram().also {
                    GLES20.glAttachShader(it, shader(GLES20.GL_VERTEX_SHADER, vertex))
                    GLES20.glAttachShader(it, shader(GLES20.GL_FRAGMENT_SHADER, fragment))
                    GLES20.glLinkProgram(it)
                    val ok = IntArray(1)
                    GLES20.glGetProgramiv(it, GLES20.GL_LINK_STATUS, ok, 0)
                    check(ok[0] != 0) { "program: " + GLES20.glGetProgramInfoLog(it) }
                }
            }
        }
    }

    private companion object {
        const val LUT_POINTS = 65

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
