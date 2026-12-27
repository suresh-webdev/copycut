package app.copycut.analysis

import java.nio.FloatBuffer
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

// The matcher's own settings (engine/footage match_config.toml [content]); LookFramesTest reads
// that file and fails on any difference. A profile made with other values cannot be compared
// with the templates' reference vectors.
const val LOOKS_PER_SECOND = 1.0
const val LOOKS_TILE_MAX_ASPECT = 1.6
const val LOOKS_MAX_TILES = 4

/** A rectangle of whole pixels: [x0], [y0] inside, [x1], [y1] outside. */
data class Tile(val x0: Int, val y0: Int, val x1: Int, val y1: Int)

/** `content.embed_size`: the frame the looks are read from, [LOOKS_SIDE] tall, even width (Python rounds halves to even). */
fun looksFrameSize(width: Int, height: Int): Pair<Int, Int> =
    max(2, Math.rint(width.toDouble() * LOOKS_SIDE / height / 2).toInt() * 2) to LOOKS_SIDE

/**
 * Sample [n] shows the LAST frame that starts before this time: ffmpeg's `fps` filter gives each
 * frame to the nearest sample and keeps the last one, so the picture stored at n seconds is the
 * one from just under n + 0.5 seconds (read off frame-numbered clips at 25, 29.97, 30, 60 fps).
 * The samples stop at the video's end rounded to a whole sample: sample n exists while the
 * video runs to this time.
 */
fun looksLimitUs(n: Int): Long = ceil((n + 0.5) * 1e6 / LOOKS_PER_SECOND).toLong()

/** `content.tiles`: a long frame as near-square tiles along its long side. */
fun looksTiles(width: Int, height: Int): List<Tile> {
    val long = max(width, height)
    val short = max(1, min(width, height))
    val k = min(LOOKS_MAX_TILES, max(1, ceil(long.toDouble() / short / LOOKS_TILE_MAX_ASPECT).toInt()))
    val side = long.toDouble() / k
    return (0 until k).map { i ->
        val a = Math.rint(i * side).toInt()
        val b = Math.rint((i + 1) * side).toInt()
        if (height >= width) Tile(0, a, width, b) else Tile(a, 0, b, height)
    }
}

/** One axis of the model's resize: for each output pixel, its first input pixel and their weights. */
internal class Taps(val first: IntArray, val weights: Array<DoubleArray>)

/** The triangle filter PIL uses for "bilinear" (the SigLIP processor's resize), widened when shrinking. */
internal fun taps(from: Int, to: Int): Taps {
    val scale = from.toDouble() / to
    val support = max(1.0, scale)
    val first = IntArray(to)
    val weights = Array(to) { i ->
        val centre = (i + 0.5) * scale
        val lo = max(0, (centre - support + 0.5).toInt())
        val hi = min(from, (centre + support + 0.5).toInt())
        first[i] = lo
        val w = DoubleArray(hi - lo) { j -> max(0.0, 1 - abs((lo + j + 0.5 - centre) / support)) }
        val sum = w.sum()
        DoubleArray(w.size) { w[it] / sum }
    }
    return Taps(first, weights)
}

/**
 * A tile of an RGB frame (3 bytes a pixel, [width] pixels a row, top row first) as the looks model takes it:
 * squeezed to [LOOKS_SIDE] x [LOOKS_SIDE] the way the desktop's processor does it (across, then
 * down, each pass rounded to whole levels), then (v / 255 - 0.5) / 0.5, channel by channel.
 */
fun looksInput(rgb: ByteArray, width: Int, tile: Tile, out: FloatBuffer) {
    val w = tile.x1 - tile.x0
    val h = tile.y1 - tile.y0
    val across = taps(w, LOOKS_SIDE)
    val down = taps(h, LOOKS_SIDE)
    val rows = IntArray(h * LOOKS_SIDE)
    out.clear()
    for (channel in 0 until 3) {
        for (y in 0 until h) {
            val row = ((tile.y0 + y) * width + tile.x0) * 3 + channel
            for (x in 0 until LOOKS_SIDE) {
                val weights = across.weights[x]
                var sum = 0.0
                for (k in weights.indices) sum += (rgb[row + (across.first[x] + k) * 3].toInt() and 0xFF) * weights[k]
                rows[y * LOOKS_SIDE + x] = floor(sum + 0.5).toInt().coerceIn(0, 255)
            }
        }
        for (y in 0 until LOOKS_SIDE) {
            val weights = down.weights[y]
            for (x in 0 until LOOKS_SIDE) {
                var sum = 0.0
                for (k in weights.indices) sum += rows[(down.first[y] + k) * LOOKS_SIDE + x] * weights[k]
                out.put((floor(sum + 0.5).coerceIn(0.0, 255.0) / 255.0 - 0.5).toFloat() / 0.5f)
            }
        }
    }
    out.flip()
}

/** `content.embed_frames`: a frame's look is the mean of its tiles' unit vectors, made unit length. */
fun looksMean(vectors: List<FloatArray>): FloatArray {
    val sum = DoubleArray(vectors[0].size)
    for (v in vectors) for (i in v.indices) sum[i] += v[i]
    val norm = max(1e-12, sqrt(sum.sumOf { (it / vectors.size) * (it / vectors.size) }))
    return FloatArray(sum.size) { (sum[it] / vectors.size / norm).toFloat() }
}

/**
 * One plane of a decoded frame ([sw] x [sh] bytes) shrunk to [dw] x [dh] by averaging the source
 * pixels under each output pixel, part pixels by their share: ffmpeg's `scale=flags=area`, which
 * the desktop analysis shrinks with. Values stay fractions (0-255).
 */
fun shrinkArea(src: ByteArray, sw: Int, sh: Int, dw: Int, dh: Int): FloatArray {
    val out = FloatArray(dw * dh)
    val row = FloatArray(dw)
    val xScale = sw.toDouble() / dw
    val yScale = sh.toDouble() / dh
    // each source column's output column(s) and share, worked out once
    val firstX = IntArray(dw) { floor(it * xScale).toInt() }
    val lastX = IntArray(dw) { min(sw - 1, ceil((it + 1) * xScale).toInt() - 1) }
    for (sy in 0 until sh) {
        val base = sy * sw
        for (x in 0 until dw) {
            val from = x * xScale
            val to = (x + 1) * xScale
            var sum = 0.0
            for (sx in firstX[x]..lastX[x]) sum += (src[base + sx].toInt() and 0xFF) * (min(to, sx + 1.0) - max(from, sx.toDouble()))
            row[x] = (sum / xScale).toFloat()
        }
        val firstY = min(dh - 1, floor(sy / yScale).toInt())
        val lastY = min(dh - 1, ceil((sy + 1) / yScale).toInt() - 1)
        for (y in firstY..lastY) {
            val share = ((min((y + 1) * yScale, sy + 1.0) - max(y * yScale, sy.toDouble())) / yScale).toFloat()
            if (share <= 0f) continue
            val at = y * dw
            for (x in 0 until dw) out[at + x] += row[x] * share
        }
    }
    return out
}

/** How a video's stored values become colour: BT.709 or BT.601, studio ("limited") or full range. */
data class YuvKind(val bt709: Boolean, val fullRange: Boolean)

/**
 * Stored video values ([y], [u], [v], one of each per pixel, 0-255) as RGB bytes, 3 a pixel:
 * the standard matrices, done here so every phone gives the desktop's colours (a phone's own
 * conversion on the way to the GPU differs between devices; the emulator's uses the wrong one).
 */
fun yuvToRgb(y: FloatArray, u: FloatArray, v: FloatArray, kind: YuvKind): ByteArray {
    val kr = if (kind.bt709) 0.2126 else 0.299
    val kb = if (kind.bt709) 0.0722 else 0.114
    val kg = 1 - kr - kb
    val yGain = if (kind.fullRange) 1.0 else 255.0 / 219
    val cGain = if (kind.fullRange) 1.0 else 255.0 / 224
    val yOff = if (kind.fullRange) 0.0 else 16.0
    val out = ByteArray(y.size * 3)
    for (i in y.indices) {
        val luma = (y[i] - yOff) * yGain
        val cb = (u[i] - 128) * cGain
        val cr = (v[i] - 128) * cGain
        val r = luma + 2 * (1 - kr) * cr
        val b = luma + 2 * (1 - kb) * cb
        val g = luma - (2 * kb * (1 - kb) * cb + 2 * kr * (1 - kr) * cr) / kg
        out[3 * i] = floor(r + 0.5).coerceIn(0.0, 255.0).toInt().toByte()
        out[3 * i + 1] = floor(g + 0.5).coerceIn(0.0, 255.0).toInt().toByte()
        out[3 * i + 2] = floor(b + 0.5).coerceIn(0.0, 255.0).toInt().toByte()
    }
    return out
}

/**
 * An RGB frame of [w] x [h] turned clockwise by [degrees] (a video's rotation flag: 0, 90, 180
 * or 270), so it stands upright; a quarter turn swaps width and height.
 */
fun turnRgb(rgb: ByteArray, w: Int, h: Int, degrees: Int): ByteArray {
    if (degrees == 0) return rgb
    val out = ByteArray(rgb.size)
    val quarter = degrees == 90 || degrees == 270
    val ow = if (quarter) h else w
    val oh = if (quarter) w else h
    for (oy in 0 until oh) for (ox in 0 until ow) {
        val (sx, sy) = when (degrees) {
            90 -> oy to h - 1 - ox
            180 -> w - 1 - ox to h - 1 - oy
            else -> w - 1 - oy to ox
        }
        val from = (sy * w + sx) * 3
        val to = (oy * ow + ox) * 3
        out[to] = rgb[from]
        out[to + 1] = rgb[from + 1]
        out[to + 2] = rgb[from + 2]
    }
    return out
}
