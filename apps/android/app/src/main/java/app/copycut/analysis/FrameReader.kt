package app.copycut.analysis

import android.content.Context
import android.graphics.ImageFormat
import android.media.Image
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.MediaExtractorCompat
import android.net.Uri
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.TimeUnit

/**
 * Reads a video's frames for analysis on the phone (ADR 0006): one forward decode, the frames
 * taken as stored values (Y, U, V), shrunk and turned into colour by [LookFrames.kt]'s own
 * maths, the desktop's. Decoding to the GPU instead (as the renderer does) leaves the colour
 * conversion to the device: on the emulator the looks then scored 0.968 against the desktop's.
 * Samples are read with Media3's extractor, as [app.copycut.render.ClipDecoder] reads them.
 */
@OptIn(UnstableApi::class)
internal class FrameReader(context: Context, source: Uri, fromUs: Long = 0) : AutoCloseable {
    private class Decoded(val index: Int, val ptsUs: Long)

    private val extractor = MediaExtractorCompat(context)

    // a file of ours or one of the user's videos (a content uri), read through its open descriptor
    private val opened = checkNotNull(context.contentResolver.openFileDescriptor(source, "r")) { "cannot open the video" }
    private val codec: MediaCodec
    private val info = MediaCodec.BufferInfo()
    private val turn: Int // the rotation flag: degrees clockwise to stand upright
    private var held: Decoded? = null // the last frame before the limit asked for
    private var ahead: Decoded? = null // decoded, at or after it
    private var inputDone = false
    private var outputDone = false
    private var lastPtsUs = 0L
    private var lastGapUs = 0L // between the last two decoded frames
    private var decoded = 0

    /** The video as shown upright. */
    val width: Int
    val height: Int

    init {
        extractor.setDataSource(opened.fileDescriptor)
        val track = (0 until extractor.trackCount).first {
            extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME)!!.startsWith("video/")
        }
        extractor.selectTrack(track)
        // only frames from [fromUs] on are wanted: start at the last frame before it that stands alone
        if (fromUs > 0) extractor.seekTo(fromUs, MediaExtractorCompat.SEEK_TO_PREVIOUS_SYNC)
        val format = extractor.getTrackFormat(track)
        turn = if (format.containsKey(MediaFormat.KEY_ROTATION)) format.getInteger(MediaFormat.KEY_ROTATION) else 0
        val quarter = turn % 180 != 0
        width = format.getInteger(if (quarter) MediaFormat.KEY_HEIGHT else MediaFormat.KEY_WIDTH)
        height = format.getInteger(if (quarter) MediaFormat.KEY_WIDTH else MediaFormat.KEY_HEIGHT)
        format.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible)
        format.setInteger(MediaFormat.KEY_ROTATION, 0) // frames come as stored; [turnRgb] stands them up
        codec = MediaCodec.createDecoderByType(format.getString(MediaFormat.KEY_MIME)!!)
        codec.configure(format, null, null, 0)
        codec.start()
    }

    /**
     * The last frame that starts before [limitUs], shrunk to [w] x [h] upright: RGB, 3 bytes a
     * pixel, top row first. Null when the video ends before [limitUs] (its last frame's start
     * plus one frame gap: a file need not state its length). Ask in rising order.
     */
    fun before(limitUs: Long, w: Int, h: Int): ByteArray? {
        while (true) {
            val frame = ahead ?: next() ?: break
            ahead = frame
            if (frame.ptsUs >= limitUs && held != null) break
            held?.let { codec.releaseOutputBuffer(it.index, false) }
            held = frame // before the limit, or the first frame when none is
            ahead = null
        }
        val frame = held ?: return null
        if (ahead == null && lastPtsUs + lastGapUs < limitUs) return null
        val image = checkNotNull(codec.getOutputImage(frame.index)) { "the decoder gave no picture" }
        check(image.format == ImageFormat.YUV_420_888) { "this video's colour format (${image.format}) is not read yet" }
        val quarter = turn % 180 != 0
        val (sw, sh) = if (quarter) h to w else w to h // the size before standing it up
        val crop = image.cropRect
        val planes = (0 until 3).map { i ->
            val sub = if (i == 0) 1 else 2
            val pw = crop.width() / sub
            val ph = crop.height() / sub
            shrinkArea(plane(image.planes[i], crop.left / sub, crop.top / sub, pw, ph), pw, ph, sw, sh)
        }
        val out = codec.outputFormat
        fun colour(key: String) = if (out.containsKey(key)) out.getInteger(key) else 0
        // no tag: BT.601, studio range, as ffmpeg reads an untagged video
        val kind = YuvKind(
            bt709 = colour(MediaFormat.KEY_COLOR_STANDARD) == MediaFormat.COLOR_STANDARD_BT709,
            fullRange = colour(MediaFormat.KEY_COLOR_RANGE) == MediaFormat.COLOR_RANGE_FULL,
        )
        return turnRgb(yuvToRgb(planes[0], planes[1], planes[2], kind), sw, sh, turn)
    }

    /** One plane's [w] x [h] bytes from ([left], [top]), rows and pixels packed. */
    private fun plane(plane: Image.Plane, left: Int, top: Int, w: Int, h: Int): ByteArray {
        val buffer = plane.buffer
        val out = ByteArray(w * h)
        if (plane.pixelStride == 1) {
            for (y in 0 until h) {
                buffer.position((top + y) * plane.rowStride + left)
                buffer.get(out, y * w, w)
            }
            return out
        }
        val row = ByteArray((w - 1) * plane.pixelStride + 1)
        for (y in 0 until h) {
            buffer.position((top + y) * plane.rowStride + left * plane.pixelStride)
            buffer.get(row, 0, row.size)
            for (x in 0 until w) out[y * w + x] = row[x * plane.pixelStride]
        }
        return out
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
            if (decoded++ > 0) lastGapUs = info.presentationTimeUs - lastPtsUs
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
    }

    private companion object {
        const val WAIT_US = 2_000L
        const val FRAME_TIMEOUT_S = 5L
    }
}

/**
 * A clip's looks as its profile stores them: one unit vector for every second (sample n at
 * n x 1000 ms), each the mean over the frame's tiles. Sample n exists while the video runs to
 * [looksLimitUs] (n): ffmpeg's `fps` filter stops at the video's end rounded to a whole sample.
 * [onFrame], if given, also gets every shrunk frame (RGB at [looksFrameSize]) for the debug
 * comparison with the desktop.
 */
internal fun clipLooks(
    context: Context, source: Uri, looks: Looks, onFrame: ((ByteArray, Int, Int) -> Unit)? = null,
): List<FloatArray> = FrameReader(context, source).use { reader ->
    val (w, h) = looksFrameSize(reader.width, reader.height)
    val tiles = looksTiles(w, h)
    val input = ByteBuffer.allocateDirect(4 * 3 * LOOKS_SIDE * LOOKS_SIDE).order(ByteOrder.nativeOrder()).asFloatBuffer()
    generateSequence(0) { it + 1 }.map { n -> reader.before(looksLimitUs(n), w, h) }.takeWhile { it != null }.map { frame ->
        onFrame?.invoke(frame!!, w, h)
        looksMean(tiles.map { tile ->
            looksInput(frame!!, w, tile, input)
            looks.vector(input)
        })
    }.toList()
}
