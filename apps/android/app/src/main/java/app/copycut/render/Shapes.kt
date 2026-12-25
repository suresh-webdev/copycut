package app.copycut.render

import android.graphics.Bitmap
import android.graphics.BlurMaskFilter
import android.graphics.Canvas
import android.graphics.ColorMatrixColorFilter
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.RectF
import android.graphics.Shader
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin
import org.json.JSONObject

/** A shape layer's `fill`, with `ShapeLayer.tsx`'s defaults. [width] is a share of the frame height. */
sealed interface ShapeFill {
    data class Solid(val color: Int) : ShapeFill
    data class Gradient(val colors: List<Int>, val angle: Double) : ShapeFill
    data class Grid(val color: Int, val cols: Int, val rows: Int, val width: Double) : ShapeFill
}

/** A shape layer the phone draws (`ShapeLayer.tsx`): its fill inside its box, with its blocks. */
data class DrawnShape(
    val startFrame: Long,
    val endFrame: Long,
    val fill: ShapeFill,
    val box: List<BoxKey>,
    val blocks: Blocks,
    val screen: Boolean,
    val paint: Int,
)

/**
 * One frame of a shape: the part of its [w] x [h] px box that is painted ([outline], box px: the
 * part its clip shows, or the box and what a blur spills past it) and where the box lands in the
 * frame ([toFrame]: x' = a x + b y + c, y' = d x + e y + f). [region] is the clip when it is not
 * one polygon (an ellipse, a round rectangle, tiles); [filter] one CSS colour step (12 numbers,
 * as `BlockLook.filters`); [blurPx] the CSS blur's sigma, applied before the clip ([clipped]).
 */
data class ShapeFrame(
    val outline: List<Pair<Double, Double>>, val toFrame: List<Double>, val w: Double, val h: Double, val opacity: Float,
    val region: Outline? = null, val filter: List<Double>? = null, val blurPx: Double = 0.0, val clipped: Boolean = false,
) {
    /** The shown part in frame px. */
    val points: List<Pair<Double, Double>>
        get() = outline.map { (x, y) ->
            (toFrame[0] * x + toFrame[1] * y + toFrame[2]) to (toFrame[3] * x + toFrame[4] * y + toFrame[5])
        }
}

internal val SHAPE_TRACKS = setOf("x", "y", "scale", "rotate", "anchorX", "anchorY", "opacity", "clipProgress")
private val FILL_TRACKS = SHAPE_TRACKS + setOf("brightness", "blur")
internal val DIAGONALS = setOf("topLeft", "topRight", "bottomLeft", "bottomRight")

/**
 * The shape as the phone draws it, or null when it uses something not drawn here (a colour
 * filter track other than brightness, a blur on anything but a solid, a blend other than screen,
 * a matte, slices, a diagonal `rect` or `path` clip, a clipped grid): the caller lists it as not
 * drawn.
 */
internal fun shapeOf(layer: JSONObject, paint: Int, fps: Int, argb: (String) -> Int, box: List<BoxKey>): DrawnShape? {
    val f = layer.optJSONObject("fill") ?: return null
    val blend = layer.optString("blend", "normal")
    if (layer.has("matte") || layer.has("slices") || blend !in setOf("normal", "screen")) return null
    if (layer.optJSONObject("tracks")?.keys()?.asSequence().orEmpty().any { it !in FILL_TRACKS }) return null
    val blocks = blocksOf(layer)
    val clip = blocks.clip
    val fill = when (f.optString("kind")) {
        "solid" -> ShapeFill.Solid(argb(f.optString("color", "#FFFFFF")))
        "gradient" -> ShapeFill.Gradient(
            f.optJSONArray("colors")?.let { c -> (0 until c.length()).map { argb(c.getString(it)) } }
                ?: listOf(argb("#000000"), argb("#FFFFFF")),
            f.optDouble("angle", 180.0),
        )
        "grid" -> ShapeFill.Grid(argb(f.optString("color", "#FFFFFF")), f.optInt("cols", 1), f.optInt("rows", 1), f.optDouble("width", 0.002))
        else -> return null
    }
    val clipDrawn = when {
        clip == null -> true
        fill is ShapeFill.Grid -> false
        clip.shape == "polygon" -> clip.points.size >= 3
        clip.shape == "rect" -> clip.dir !in DIAGONALS
        else -> clip.shape in DRAWN_CLIP_SHAPES
    }
    if (!clipDrawn || (fill is ShapeFill.Gradient && fill.colors.size < 2)) return null
    if (fill !is ShapeFill.Solid && "blur" in blocks.tracks) return null // a blurred picture, not a blurred edge
    return DrawnShape(msToFrame(layer.getLong("startMs"), fps), msToFrame(layer.getLong("endMs"), fps), fill, box, blocks, blend == "screen", paint)
}

/** The shape on [frame], with the same rounded transform as a video clip; null when nothing shows. */
fun shapeFrame(shape: DrawnShape, frame: Long, fps: Int, width: Int, height: Int): ShapeFrame? {
    if (frame !in shape.startFrame until shape.endFrame) return null
    return blocksFrame(shape.blocks, shape.box, (frame - shape.startFrame) * 1000.0 / fps, width, height)
}

/** What [blocks] show of the box of [keys] at layer time [time] (ms), and where it lands in the frame. */
fun blocksFrame(blocks: Blocks, keys: List<BoxKey>, time: Double, width: Int, height: Int): ShapeFrame? {
    val box = boxAt(keys, time)
    val w = box.rect.w * width
    val h = box.rect.h * height
    if (w <= 0 || h <= 0) return null
    val look = blockLook(blocks, time, w, h, width, height)
    val shown = look.shown ?: return null
    val opacity = (look.opacity * box.opacity).toFloat()
    if (opacity <= 0f) return null
    val region = shown.outline?.takeIf { it.polygons.size != 1 }
    val spill = if (look.unclipped) 3 * look.blurPx else 0.0 // a blur with no clip softens past the box
    val outline = shown.outline?.polygons?.singleOrNull() ?: (region?.let { bounds(it, w, h) } ?: shown).let {
        listOf(it.x0 * w - spill to it.y0 * h - spill, it.x1 * w + spill to it.y0 * h - spill, it.x1 * w + spill to it.y1 * h + spill, it.x0 * w - spill to it.y1 * h + spill)
    }
    // blockLook supplies output-to-input (for shaders); drawing needs input-to-output.
    val (a, b, c, d, e, f) = look.toSource
    val det = a * e - b * d
    if (!det.isFinite() || det == 0.0) return null
    val toFrame = listOf(
        e / det, -b * w / (h * det), box.rect.x * width + w * (b * f - e * c) / det,
        -d * h / (w * det), a / det, box.rect.y * height + h * (d * c - a * f) / det,
    )
    return ShapeFrame(outline, toFrame, w, h, opacity, region, look.filters.singleOrNull()?.toList(), look.blurPx, !look.unclipped)
}

/** The rectangle around [outline] (px of a [w] x [h] box), in box units. */
private fun bounds(outline: Outline, w: Double, h: Double): Shown {
    val xs = outline.polygons.flatten().map { it.first } + listOfNotNull(outline.circle?.let { it.first - it.third }, outline.circle?.let { it.first + it.third }) +
        listOfNotNull(outline.round?.let { it.first * w }, outline.round?.let { (1 - it.first) * w })
    val ys = outline.polygons.flatten().map { it.second } + listOfNotNull(outline.circle?.let { it.second - it.third }, outline.circle?.let { it.second + it.third }) +
        listOfNotNull(outline.round?.let { it.first * h }, outline.round?.let { (1 - it.first) * h })
    return Shown(xs.min() / w, ys.min() / h, xs.max() / w, ys.max() / h)
}

/** CSS `linear-gradient(angle, ...)` over a [w] x [h] box: the gradient line's start and end. */
fun gradientLine(angle: Double, w: Double, h: Double): DoubleArray {
    val radians = Math.toRadians(angle)
    val dx = sin(radians)
    val dy = -cos(radians)
    val half = (abs(w * dx) + abs(h * dy)) / 2
    return doubleArrayOf(w / 2 - dx * half, h / 2 - dy * half, w / 2 + dx * half, h / 2 + dy * half)
}

/**
 * [frame] painted with Android's anti-aliased Canvas into a (premultiplied) bitmap over the frame
 * px it touches, and where that bitmap goes; null when it is off the frame. The caller recycles
 * the bitmap.
 */
internal fun shapeBitmap(frame: ShapeFrame, fill: ShapeFill, outW: Int, outH: Int): Pair<Bitmap, android.graphics.Rect>? {
    val points = frame.points
    val left = floor(points.minOf { it.first }).toInt().coerceIn(0, outW)
    val right = ceil(points.maxOf { it.first }).toInt().coerceIn(0, outW)
    val top = floor(points.minOf { it.second }).toInt().coerceIn(0, outH)
    val bottom = ceil(points.maxOf { it.second }).toInt().coerceIn(0, outH)
    if (right <= left || bottom <= top) return null
    val bitmap = Bitmap.createBitmap(right - left, bottom - top, Bitmap.Config.ARGB_8888)
    val canvas = Canvas(bitmap)
    canvas.translate(-left.toFloat(), -top.toFloat())
    canvas.concat(frame.matrix())
    val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    frame.filter?.let { f ->
        // one CSS colour step (brightness): r, g, b rows of three factors and an offset, clamped
        paint.colorFilter = ColorMatrixColorFilter(FloatArray(20) { i ->
            val (row, col) = i / 5 to i % 5
            when {
                row == 3 -> if (col == 3) 1f else 0f
                col == 3 -> 0f
                col == 4 -> (f[row * 4 + 3] * 255).toFloat()
                else -> f[row * 4 + col].toFloat()
            }
        })
    }
    val path = frame.region?.path(frame.w, frame.h) ?: frame.path()
    // Skia's blur radius for a Gaussian of CSS sigma px; under half a pixel there is nothing to soften
    val radius = (frame.blurPx - 0.5) / 0.57735
    when (fill) {
        is ShapeFill.Solid -> if (radius <= 0) canvas.drawPath(path, paint.apply { color = fill.color }) else {
            // CSS order: the box is blurred first, then clipped
            canvas.saveLayer(null, null)
            canvas.drawRect(0f, 0f, frame.w.toFloat(), frame.h.toFloat(), paint.apply { color = fill.color; maskFilter = BlurMaskFilter(radius.toFloat(), BlurMaskFilter.Blur.NORMAL) })
            if (frame.clipped) {
                // erase what lies outside the clip (a draw only touches the pixels its own path covers)
                path.fillType = Path.FillType.INVERSE_WINDING
                canvas.drawPath(path, Paint(Paint.ANTI_ALIAS_FLAG).apply { xfermode = PorterDuffXfermode(PorterDuff.Mode.DST_OUT) })
            }
            canvas.restore()
        }
        is ShapeFill.Gradient -> {
            val (x0, y0, x1, y1) = gradientLine(fill.angle, frame.w, frame.h).map { it.toFloat() }
            paint.shader = LinearGradient(x0, y0, x1, y1, fill.colors.toIntArray(), null, Shader.TileMode.CLAMP)
            canvas.drawPath(path, paint)
        }
        is ShapeFill.Grid -> {
            // the web's SVG lines: between the cells, as thick as `width` of the frame height
            paint.color = fill.color
            paint.strokeWidth = (fill.width * outH).toFloat()
            val w = frame.w.toFloat()
            val h = frame.h.toFloat()
            for (i in 1 until fill.cols) canvas.drawLine(i * w / fill.cols, 0f, i * w / fill.cols, h, paint)
            for (j in 1 until fill.rows) canvas.drawLine(0f, j * h / fill.rows, w, j * h / fill.rows, paint)
        }
    }
    return bitmap to android.graphics.Rect(left, top, right, bottom)
}

internal fun ShapeFrame.matrix() = Matrix().apply {
    setValues(floatArrayOf(toFrame[0].toFloat(), toFrame[1].toFloat(), toFrame[2].toFloat(), toFrame[3].toFloat(), toFrame[4].toFloat(), toFrame[5].toFloat(), 0f, 0f, 1f))
}

internal fun ShapeFrame.path() = Path().apply {
    moveTo(outline[0].first.toFloat(), outline[0].second.toFloat())
    for ((x, y) in outline.drop(1)) lineTo(x.toFloat(), y.toFloat())
    close()
}

/** The outline (px of a [w] x [h] box) as a path, filled non-zero as CSS fills a `clip-path`. */
internal fun Outline.path(w: Double, h: Double) = Path().apply {
    fillType = Path.FillType.WINDING
    circle?.let { (x, y, r) -> addCircle(x.toFloat(), y.toFloat(), r.toFloat(), Path.Direction.CW) }
    round?.let { (cut, r) ->
        addRoundRect(RectF((cut * w).toFloat(), (cut * h).toFloat(), ((1 - cut) * w).toFloat(), ((1 - cut) * h).toFloat()), r.toFloat(), r.toFloat(), Path.Direction.CW)
    }
    for (polygon in polygons) {
        polygon.forEachIndexed { i, (x, y) -> if (i == 0) moveTo(x.toFloat(), y.toFloat()) else lineTo(x.toFloat(), y.toFloat()) }
        close()
    }
}
