package app.copycut.templates

import android.content.Context
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import java.nio.ByteOrder
import kotlin.math.abs

/** Rising energy in 20 ms windows. Use real accents, without imposing a fixed BPM. */
internal fun accents(levels: List<Double>): List<Long> {
    val out = mutableListOf<Long>()
    val floor = (levels.maxOrNull() ?: 0.0) * 0.18
    for (i in 5 until levels.lastIndex) {
        val avg = levels.subList(i - 5, i).average()
        if (levels[i] > maxOf(floor, avg * 1.15) && levels[i] >= levels[i + 1] &&
            i * 20L - (out.lastOrNull() ?: -500L) >= 240) out += i * 20L
    }
    return out
}

internal fun musicAccents(context: Context, uri: Uri): List<Long> {
    val extractor = MediaExtractor()
    try {
        extractor.setDataSource(context, uri, null)
        val track = (0 until extractor.trackCount).first {
            extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME) == MediaFormat.MIMETYPE_AUDIO_AAC
        }
        extractor.selectTrack(track)
        val codec = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_AUDIO_AAC)
        try {
            val format = extractor.getTrackFormat(track)
            codec.configure(format, null, null, 0)
            codec.start()
            var window = format.getInteger(MediaFormat.KEY_SAMPLE_RATE) * format.getInteger(MediaFormat.KEY_CHANNEL_COUNT) / 50
            val levels = mutableListOf<Double>()
            val info = MediaCodec.BufferInfo()
            var eos = false
            var sum = 0.0
            var count = 0
            var idle = 0
            while (levels.size < 1500 && idle++ < 100) {
                val input = if (eos) -1 else codec.dequeueInputBuffer(5000)
                if (input >= 0) {
                    val size = extractor.readSampleData(codec.getInputBuffer(input)!!, 0)
                    eos = size < 0
                    codec.queueInputBuffer(input, 0, size.coerceAtLeast(0), extractor.sampleTime.coerceAtLeast(0),
                        if (eos) MediaCodec.BUFFER_FLAG_END_OF_STREAM else 0)
                    if (!eos) extractor.advance()
                }
                val index = codec.dequeueOutputBuffer(info, 5000)
                if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    val pcm = codec.outputFormat
                    window = pcm.getInteger(MediaFormat.KEY_SAMPLE_RATE) * pcm.getInteger(MediaFormat.KEY_CHANNEL_COUNT) / 50
                }
                if (index < 0) continue
                idle = 0
                val data = codec.getOutputBuffer(index)!!.order(ByteOrder.nativeOrder())
                while (data.remaining() >= 2) {
                    sum += abs(data.short.toInt())
                    if (++count == window) {
                        levels += sum / count
                        sum = 0.0
                        count = 0
                    }
                }
                codec.releaseOutputBuffer(index, false)
                if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) break
            }
            return accents(levels)
        } finally {
            codec.release()
        }
    } finally {
        extractor.release()
    }
}

internal fun hasAac(context: Context, uri: Uri): Boolean = runCatching {
    val extractor = MediaExtractor()
    try {
        extractor.setDataSource(context, uri, null)
        (0 until extractor.trackCount).any { extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME) == MediaFormat.MIMETYPE_AUDIO_AAC }
    } finally {
        extractor.release()
    }
}.getOrDefault(false)
