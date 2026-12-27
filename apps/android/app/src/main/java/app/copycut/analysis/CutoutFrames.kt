package app.copycut.analysis

import app.copycut.render.Rect
import app.copycut.render.coverWindow
import java.nio.FloatBuffer
import kotlin.math.exp
import kotlin.math.floor
import kotlin.math.roundToInt

// the cut-out model's processor (`preprocessor_config.json`): the colour means and spreads it was trained with
private val MEAN = floatArrayOf(0.485f, 0.456f, 0.406f)
private val STD = floatArrayOf(0.229f, 0.224f, 0.225f)

/** A matte's subject fills at least this share of the frame, and no more than [MATTE_MOST]: else there is no subject to cut out. */
const val MATTE_LEAST = 0.004
const val MATTE_MOST = 0.9

/** Frames for the model are first shrunk so their long side is at most this (never enlarged). */
fun cutoutFrameSize(width: Int, height: Int): Pair<Int, Int> {
    val scale = minOf(1.0, CUTOUT_SIDE.toDouble() / maxOf(width, height))
    fun even(v: Int) = maxOf(2, (v * scale / 2).roundToInt() * 2)
    return even(width) to even(height)
}

/**
 * An RGB frame (3 bytes a pixel, top row first) as the cut-out model takes it: squeezed to
 * [CUTOUT_SIDE] x [CUTOUT_SIDE] whatever its shape (the processor's "bilinear": a triangle
 * filter, widened when shrinking), then (v / 255 - mean) / spread, channel by channel.
 */
fun cutoutInput(rgb: ByteArray, width: Int, height: Int, out: FloatBuffer) {
    val across = taps(width, CUTOUT_SIDE)
    val down = taps(height, CUTOUT_SIDE)
    val rows = FloatArray(height * CUTOUT_SIDE)
    out.clear()
    for (channel in 0 until 3) {
        for (y in 0 until height) {
            val row = y * width * 3 + channel
            for (x in 0 until CUTOUT_SIDE) {
                val weights = across.weights[x]
                var sum = 0.0
                for (k in weights.indices) sum += (rgb[row + (across.first[x] + k) * 3].toInt() and 0xFF) * weights[k]
                rows[y * CUTOUT_SIDE + x] = sum.toFloat()
            }
        }
        for (y in 0 until CUTOUT_SIDE) {
            val weights = down.weights[y]
            for (x in 0 until CUTOUT_SIDE) {
                var sum = 0.0
                for (k in weights.indices) sum += rows[(down.first[y] + k) * CUTOUT_SIDE + x] * weights[k]
                out.put(((sum / 255.0).toFloat() - MEAN[channel]) / STD[channel])
            }
        }
    }
    out.flip()
}

/**
 * Where a subject that the template shows in [onScreen] (shares of the output frame) lies in the
 * user's video: back through the shot's box and its cover fit ([crop] in shares of the video).
 * Returned as x1, y1, x2, y2 in the model's [CUTOUT_SIDE] square, kept inside it; null when
 * nothing of the box is inside the video's picture.
 */
fun subjectBoxInSource(onScreen: Rect, box: Rect, crop: Rect, outW: Int, outH: Int, srcW: Int, srcH: Int): FloatArray? {
    val window = coverWindow(box.w * outW, box.h * outH, srcW, srcH, crop)
    fun x(sx: Double) = (window.x + (sx - box.x) / box.w * window.w).coerceIn(0.0, 1.0)
    fun y(sy: Double) = (window.y + (sy - box.y) / box.h * window.h).coerceIn(0.0, 1.0)
    val (x1, x2) = x(onScreen.x) to x(onScreen.x + onScreen.w)
    val (y1, y2) = y(onScreen.y) to y(onScreen.y + onScreen.h)
    if (x2 - x1 < 0.02 || y2 - y1 < 0.02) return null
    return floatArrayOf(x1.toFloat(), y1.toFloat(), x2.toFloat(), y2.toFloat()).also { for (i in it.indices) it[i] *= CUTOUT_SIDE }
}

/** The share of a mask ([CUTOUT_MASK_SIDE] squared logits) that is subject. */
fun maskShare(mask: FloatArray): Double = mask.count { it > 0 }.toDouble() / mask.size

/**
 * A subject the model is sure of: at least this share of its pixels are clearly subject (logit
 * over [SURE_LOGIT]). With no clear subject inside the box the model answers with a faint blob
 * (seen on the emulator: 0.06 and 0.49), which must not be drawn as a cut-out.
 */
const val MATTE_SURE = 0.7
private const val SURE_LOGIT = 2f

/** Of a mask's subject pixels, the share the model is sure of. 0 for an empty mask. */
fun maskSure(mask: FloatArray): Double {
    val subject = mask.count { it > 0 }
    return if (subject == 0) 0.0 else mask.count { it > SURE_LOGIT }.toDouble() / subject
}

/**
 * A mask as one matte frame, [width] x [height] grey values (255 = subject), row by row: the
 * logits enlarged smoothly, then each turned into coverage, so the edge is soft over about a
 * pixel of the mask and not a staircase.
 */
fun matteOf(mask: FloatArray, width: Int, height: Int): ByteArray {
    val side = CUTOUT_MASK_SIDE
    val out = ByteArray(width * height)
    for (y in 0 until height) {
        val fy = ((y + 0.5) * side / height - 0.5).coerceIn(0.0, side - 1.0)
        val y0 = floor(fy).toInt().coerceAtMost(side - 2)
        val ty = fy - y0
        for (x in 0 until width) {
            val fx = ((x + 0.5) * side / width - 0.5).coerceIn(0.0, side - 1.0)
            val x0 = floor(fx).toInt().coerceAtMost(side - 2)
            val tx = fx - x0
            val i = y0 * side + x0
            val top = mask[i] + (mask[i + 1] - mask[i]) * tx
            val bottom = mask[i + side] + (mask[i + side + 1] - mask[i + side]) * tx
            val logit = top + (bottom - top) * ty
            out[y * width + x] = (255.0 / (1.0 + exp(-logit))).roundToInt().toByte()
        }
    }
    return out
}
