package app.copycut.render

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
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
 * One frame of a shape: the part of its [w] x [h] px box that shows ([outline], box px) and where
 * the box lands in the frame ([toFrame]: x' = a x + b y + c, y' = d x + e y + f).
 */
data class ShapeFrame(val outline: List<Pair<Double, Double>>, val toFrame: List<Double>, val w: Double, val h: Double, val opacity: Float) {
    /** The shown part in frame px. */
    val points: List<Pair<Double, Double>>
        get() = outline.map { (x, y) ->
            (toFrame[0] * x + toFrame[1] * y + toFrame[2]) to (toFrame[3] * x + toFrame[4] * y + toFrame[5])
        }
}

internal val SHAPE_TRACKS = setOf("x", "y", "scale", "rotate", "anchorX", "anchorY", "opacity", "clipProgress")
internal val DIAGONALS = setOf("topLeft", "topRight", "bottomLeft", "bottomRight")

/**
 * The shape as the phone draws it, or null when it uses something not drawn here (a blur or
 * colour filter track, a blend other than screen, a matte, slices, a clip that is not a polygon
 * or a straight `rect`, a clipped grid): the caller lists it as not drawn.
 */
internal fun shapeOf(layer: JSONObject, paint: Int, fps: Int, argb: (String) -> Int, box: List<BoxKey>): DrawnShape? {
    val f = layer.optJSONObject("fill") ?: return null
    val blend = layer.optString("blend", "normal")
    if (layer.has("matte") || layer.has("slices") || blend !in setOf("normal", "screen")) return null
    if (layer.optJSONObject("tracks")?.keys()?.asSequence().orEmpty().any { it !in SHAPE_TRACKS }) return null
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
        else -> clip.shape == "rect" && clip.dir !in DIAGONALS
    }
    if (!clipDrawn || (fill is ShapeFill.Gradient && fill.colors.size < 2)) return null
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
    val outline = shown.outline?.polygons?.singleOrNull()
        ?: listOf(shown.x0 * w to shown.y0 * h, shown.x1 * w to shown.y0 * h, shown.x1 * w to shown.y1 * h, shown.x0 * w to shown.y1 * h)
    // blockLook supplies output-to-input (for shaders); drawing needs input-to-output.
    val (a, b, c, d, e, f) = look.toSource
    val det = a * e - b * d
    if (!det.isFinite() || det == 0.0) return null
    val toFrame = listOf(
        e / det, -b * w / (h * det), box.rect.x * width + w * (b * f - e * c) / det,
        -d * h / (w * det), a / det, box.rect.y * height + h * (d * c - a * f) / det,
    )
    return ShapeFrame(outline, toFrame, w, h, opacity)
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
    val path = frame.path()
    when (fill) {
        is ShapeFill.Solid -> canvas.drawPath(path, paint.apply { color = fill.color })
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
