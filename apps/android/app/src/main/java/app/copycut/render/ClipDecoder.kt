package app.copycut.render

import android.content.Context
import android.graphics.SurfaceTexture
import android.media.MediaCodec
import android.media.MediaFormat
import android.opengl.GLES11Ext
import android.opengl.GLES20
import android.os.Handler
import android.view.Surface
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.MediaExtractorCompat
import android.net.Uri
import java.io.FileInputStream
import java.util.concurrent.Semaphore
import java.util.concurrent.TimeUnit

/**
 * Decodes one clip's source into a GL texture, exactly the frame each Reel frame needs
 * (ADR 0006): decoding runs forward from the sync frame before [startUs], and [show] keeps the
 * last decoded frame that [isDue] at the target time. Media3's timeline was a frame or two off
 * at clip changes; this is what replaced it. Create, use and close it on the GL thread.
 * [callbacks] runs the SurfaceTexture's frame-available signal (not the GL thread, which waits).
 * Samples are read with Media3's extractor: the platform's stopped at the first fragment of a
 * fragmented MP4 that also has a data track, and the shot froze on that fragment's last frame.
 */
@OptIn(UnstableApi::class)
internal class ClipDecoder(context: Context, source: Uri, startUs: Long, callbacks: Handler) : FrameSource {
    private val extractor = MediaExtractorCompat(context)

    // a file of ours or one of the user's videos (a content uri), read through its open descriptor
    private val opened = checkNotNull(context.contentResolver.openFileDescriptor(source, "r")) { "cannot open the clip" }
    private val codec: MediaCodec
    private val surfaceTexture: SurfaceTexture
    private val surface: Surface
    private val frameReady = Semaphore(0)
    private val info = MediaCodec.BufferInfo()
    private var pending: Decoded? = null // decoded, not yet shown or dropped
    private var shown = false
    private var inputDone = false
    private var outputDone = false
    private var lastPtsUs = 0L
    private val timescale: Long? = runCatching {
        context.contentResolver.openFileDescriptor(source, "r")!!.use { fd -> FileInputStream(fd.fileDescriptor).channel.use(::moovOf) }?.let(::videoTimescale)
    }.getOrNull()

    /** The `samplerExternalOES` texture holding the frame [show] chose, and its transform. */
    override val texture: Int
    override val matrix = FloatArray(16)

    private class Decoded(val index: Int, val ptsUs: Long)

    init {
        extractor.setDataSource(opened.fileDescriptor)
        val track = (0 until extractor.trackCount).first {
            extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME)!!.startsWith("video/")
        }
        extractor.selectTrack(track)
        val format = extractor.getTrackFormat(track)
        extractor.seekTo(startUs, MediaExtractorCompat.SEEK_TO_PREVIOUS_SYNC)

        val tex = IntArray(1)
        GLES20.glGenTextures(1, tex, 0)
        texture = tex[0]
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, texture)
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR)
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR)
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE)
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE)
        surfaceTexture = SurfaceTexture(texture)
        surfaceTexture.setOnFrameAvailableListener({ frameReady.release() }, callbacks)
        surface = Surface(surfaceTexture)

        codec = MediaCodec.createDecoderByType(format.getString(MediaFormat.KEY_MIME)!!)
        try {
            codec.configure(format, surface, null, 0)
            codec.start()
        } catch (e: Exception) {
            close()
            throw e
        }
    }

    /**
     * Makes [texture] hold the frame for source time [targetUs]: the last frame that [isDue],
     * or the first frame when the source starts later. Past the end it holds the last frame.
     */
    override fun show(targetUs: Long) {
        val askedUs = askedUs(targetUs, timescale)
        while (true) {
            val p = pending ?: next()
            pending = null
            if (p == null) {
                check(shown) { "the source has no frames" }
                check(!endedEarly(lastPtsUs, targetUs)) { "the clip's frames end before the shot does" }
                return
            }
            if (!isDue(p.ptsUs, askedUs)) {
                if (shown) {
                    pending = p
                    return
                }
                render(p) // nothing earlier
                return
            }
            val after = next()
            if (after != null && isDue(after.ptsUs, askedUs)) {
                codec.releaseOutputBuffer(p.index, false) // a later frame is still due: drop this one
                pending = after
                continue
            }
            render(p)
            pending = after
            return
        }
    }

    private fun render(p: Decoded) {
        codec.releaseOutputBuffer(p.index, true)
        check(frameReady.tryAcquire(FRAME_TIMEOUT_S, TimeUnit.SECONDS)) { "decoded frame never arrived" }
        surfaceTexture.updateTexImage()
        surfaceTexture.getTransformMatrix(matrix)
        shown = true
    }

    /** The next decoded frame in presentation order, or null at the end of the stream. */
    private fun next(): Decoded? {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(FRAME_TIMEOUT_S)
        while (!outputDone) {
            check(System.nanoTime() < deadline) { "decoder stalled" }
            if (!inputDone) feed()
            val index = codec.dequeueOutputBuffer(info, WAIT_US)
            if (index < 0) continue // try again, or a format / buffers change
            if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) outputDone = true
            if (info.size == 0) {
                codec.releaseOutputBuffer(index, false)
                continue
            }
            lastPtsUs = info.presentationTimeUs
            return Decoded(index, info.presentationTimeUs)
        }
        return null
    }

    private fun feed() {
        val index = codec.dequeueInputBuffer(WAIT_US)
        if (index < 0) return
        val size = extractor.readSampleData(codec.getInputBuffer(index)!!, 0)
        if (size < 0) {
            codec.queueInputBuffer(index, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
            inputDone = true
        } else {
            codec.queueInputBuffer(index, 0, size, extractor.sampleTime, 0)
            extractor.advance()
        }
    }

    override fun close() {
        runCatching { codec.stop() }
        codec.release()
        extractor.release()
        opened.close()
        surface.release()
        surfaceTexture.release()
        GLES20.glDeleteTextures(1, intArrayOf(texture), 0)
    }

    private companion object {
        const val WAIT_US = 2_000L
        const val FRAME_TIMEOUT_S = 5L
    }
}
