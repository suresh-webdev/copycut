package app.copycut.render

// Which source frame a clip shows at a source time, and reading the time unit that decides it.

/**
 * The frame on screen at [targetUs], as the web renderer shows it. Measured on frame-numbered
 * clips (24, 25, 29.97, 30, 50, 60 fps; time units from 1/24 s to 1/90000 s; starts delayed by
 * 0.2 to 20 ms): Remotion rounds the asked time to the clip's own time unit ([askedUs]) and shows
 * the LAST frame that has started by then, never a frame early. So a finely stamped 29.97 fps
 * clip shows frame 6 at 0.2333 s, not the nearer frame 7, while a clip stamped in whole 1/25 s
 * shows its nearest frame. [DUE_SLACK_US] only absorbs whole-microsecond rounding.
 */
const val DUE_SLACK_US = 2L

fun isDue(ptsUs: Long, askedUs: Long): Boolean = ptsUs - askedUs <= DUE_SLACK_US

/** [targetUs] rounded (half up) to a whole unit of a clip that counts [timescale] units a second; as is without one. */
fun askedUs(targetUs: Long, timescale: Long?): Long {
    if (timescale == null || timescale <= 0) return targetUs
    val units = (2 * targetUs * timescale + 1_000_000) / 2_000_000
    return (2 * units * 1_000_000 + timescale) / (2 * timescale)
}

/**
 * Units a second of an MP4/MOV file's video track (`mdhd` of the first `vide` track), which
 * neither Android's nor Media3's extractor reports; null when [bytes] is not such a `moov` box's
 * content. [moovOf] finds that content in a file.
 */
fun videoTimescale(moov: ByteArray): Long? {
    fun boxes(from: Int, to: Int): Sequence<Triple<String, Int, Int>> = sequence {
        var at = from
        while (at + 8 <= to) {
            val size = u32(moov, at)
            val end = if (size == 1L) at + u64(moov, at + 8).toInt() else if (size == 0L) to else at + size.toInt()
            val body = at + if (size == 1L) 16 else 8
            if (end <= at || end > to) return@sequence
            yield(Triple(String(moov, at + 4, 4, Charsets.ISO_8859_1), body, end))
            at = end
        }
    }
    for ((trak, a, b) in boxes(0, moov.size)) {
        if (trak != "trak") continue
        val (_, ma, mb) = boxes(a, b).firstOrNull { it.first == "mdia" } ?: continue
        val inside = boxes(ma, mb).toList()
        val hdlr = inside.firstOrNull { it.first == "hdlr" } ?: continue
        if (hdlr.second + 12 > hdlr.third || String(moov, hdlr.second + 8, 4, Charsets.ISO_8859_1) != "vide") continue
        val mdhd = inside.firstOrNull { it.first == "mdhd" } ?: continue
        val at = mdhd.second + if (moov[mdhd.second].toInt() == 1) 20 else 12
        return if (at + 4 <= mdhd.third) u32(moov, at) else null
    }
    return null
}

private fun u32(b: ByteArray, at: Int): Long = ((b[at].toLong() and 0xFF) shl 24) or ((b[at + 1].toLong() and 0xFF) shl 16) or ((b[at + 2].toLong() and 0xFF) shl 8) or (b[at + 3].toLong() and 0xFF)

private fun u64(b: ByteArray, at: Int): Long = (u32(b, at) shl 32) or u32(b, at + 4)

/** The content of [file]'s top-level `moov` box (it may sit after the media data), or null. */
fun moovOf(file: java.io.File): ByteArray? = java.io.FileInputStream(file).channel.use(::moovOf)

/** The same from an open file, which is how one of the user's own videos (a content uri) is reached. */
fun moovOf(f: java.nio.channels.FileChannel): ByteArray? {
    fun fill(into: ByteArray, from: Int, count: Int) {
        val buffer = java.nio.ByteBuffer.wrap(into, from, count)
        while (buffer.hasRemaining()) if (f.read(buffer) < 0) throw java.io.EOFException()
    }
    var at = 0L
    val head = ByteArray(16)
    while (at + 8 <= f.size()) {
        f.position(at)
        fill(head, 0, 8)
        var size = u32(head, 0)
        var body = 8
        if (size == 1L) {
            fill(head, 8, 8)
            size = u64(head, 8)
            body = 16
        } else if (size == 0L) size = f.size() - at
        if (size < body) return null
        if (String(head, 4, 4, Charsets.ISO_8859_1) == "moov") {
            if (size - body > MAX_MOOV_BYTES) return null
            return ByteArray((size - body).toInt()).also { fill(it, 0, it.size) }
        }
        at += size
    }
    return null
}

/** A `moov` box is an index, a few MB at most for hours of video; anything larger is not read. */
const val MAX_MOOV_BYTES = 64L * 1024 * 1024

/**
 * A source whose frames stop long before the time a shot asks for was not read to its end (a
 * reader that gives up part-way). Holding its last frame would show a still for the rest of the
 * shot without a word, so the render fails. A frame or two short is ordinary rounding and holds.
 */
const val HOLD_PAST_END_US = 500_000L

fun endedEarly(lastPtsUs: Long, targetUs: Long): Boolean = targetUs - lastPtsUs > HOLD_PAST_END_US
