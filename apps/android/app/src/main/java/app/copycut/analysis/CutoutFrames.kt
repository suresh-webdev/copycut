package app.copycut.analysis

import app.copycut.render.Rect
import app.copycut.render.coverWindow
import java.nio.FloatBuffer
import kotlin.math.floor
import kotlin.math.sqrt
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

/** A region smaller than this share of the largest is a stray speck, a hole smaller than [HOLE] x the subject a gap in the model's answer. */
private const val STRAY = 0.1
private const val HOLE = 0.02

/** What a pixel whose side [cleanMask] changes is set to, at least: clearly in, or clearly out. */
private const val DECIDED = 1.5f

/**
 * The mask tidied, as a new array: of its subject regions (logit over 0, joined by their
 * sides) the largest and any at least [STRAY] of it are kept, the rest turned off; small
 * holes wholly inside the subject are filled. Values keep their size, only their sign changes.
 */
fun cleanMask(mask: FloatArray, side: Int = CUTOUT_MASK_SIDE): FloatArray {
    val out = mask.copyOf()
    val label = IntArray(mask.size)
    val sizes = ArrayList<Int>().apply { add(0) }
    val edge = ArrayList<Boolean>().apply { add(false) }
    val stack = IntArray(mask.size)
    for (start in mask.indices) {
        if (label[start] != 0) continue
        val subject = mask[start] > 0
        val id = sizes.size
        var top = 0
        var size = 0
        var touches = false
        stack[top++] = start
        label[start] = id
        while (top > 0) {
            val i = stack[--top]
            size++
            val x = i % side
            val y = i / side
            if (x == 0 || y == 0 || x == side - 1 || y == side - 1) touches = true
            for (n in intArrayOf(if (x > 0) i - 1 else -1, if (x < side - 1) i + 1 else -1, if (y > 0) i - side else -1, if (y < side - 1) i + side else -1)) {
                if (n >= 0 && label[n] == 0 && (mask[n] > 0) == subject) {
                    label[n] = id
                    stack[top++] = n
                }
            }
        }
        sizes += size
        edge += touches
    }
    val largest = mask.indices.filter { mask[it] > 0 }.maxOfOrNull { sizes[label[it]] } ?: return out
    val kept = mask.indices.count { mask[it] > 0 && sizes[label[it]] >= STRAY * largest }
    for (i in mask.indices) {
        val size = sizes[label[i]]
        if (mask[i] > 0) {
            if (size < STRAY * largest) out[i] = -maxOf(mask[i], DECIDED)
        } else if (!edge[label[i]] && size < HOLE * kept) {
            out[i] = maxOf(-mask[i], DECIDED)
        }
    }
    return out
}

/**
 * A mask as one matte frame, [width] x [height] grey values (255 = subject), row by row: the
 * logits enlarged smoothly and decided at 0, with a ramp one matte pixel wide across the edge
 * (the logit divided by how fast it changes there), so the inside is wholly there, the outside
 * wholly gone, and the edge runs smoothly between mask pixels: no staircase, no jagged pixels. (The model's own probability drawn as coverage left a grainy, see-through
 * subject.)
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
            // how much the logit changes over one matte pixel here, across and down
            val gx = ((mask[i + 1] - mask[i]) * (1 - ty) + (mask[i + side + 1] - mask[i + side]) * ty) * side / width
            val gy = (bottom - top) * side / height
            val slope = maxOf(sqrt(gx * gx + gy * gy), 1e-3)
            out[y * width + x] = (255.0 * (0.5 + logit / slope).coerceIn(0.0, 1.0)).roundToInt().toByte()
        }
    }
    return out
}
