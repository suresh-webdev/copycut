package app.copycut.render

import android.content.Context
import android.net.Uri
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import androidx.annotation.OptIn
import androidx.media3.common.util.MediaFormatUtil
import androidx.media3.common.util.UnstableApi
import androidx.media3.muxer.BufferInfo
import androidx.media3.muxer.Mp4Muxer
import java.io.File
import java.nio.ByteBuffer

// What FrameRenderer writes into the MP4: its encoded frames and the music's own samples.

/** Moves encoded frames into the muxer; the video track is added once the encoder knows its format. */
@OptIn(UnstableApi::class)
internal class VideoWriter(private val encoder: MediaCodec, private val muxer: Mp4Muxer) {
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
@OptIn(UnstableApi::class)
internal class MusicCopy(context: Context, source: Uri, private val muxer: Mp4Muxer) {
    private val extractor = MediaExtractor().apply { setDataSource(context, source, null) }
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
