package app.copycut.render

import org.json.JSONObject
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.floor
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * ADR 0003 blocks on a video clip, the same maths as the web renderer's `lib/blocks.ts`
 * (`trackValue`, `blockLook`, `clipAt`) and the CSS it writes: transform about an anchor, the
 * colour filter functions in the web renderer's order, clip shapes, and the kernels of
 * its radial smear, motion smear and blur. Presets are expanded into tracks in Python before the
 * JSON gets here, as for the web renderer. Pure, unit tested.
 */
data class TrackKey(val tMs: Long, val v: Double, val ease: String)

/** `clip`: the shape `clipProgress` opens (every schema shape except `path`). */
data class ClipShape(
    val shape: String, val dir: String = "center", val cx: Double = 0.5, val cy: Double = 0.5,
    val radius: Double = 0.1, val points: List<Pair<Double, Double>> = emptyList(),
    val cols: Int = 1, val rows: Int = 1, val order: List<Int> = emptyList(),
)

/** Clip shapes drawn here; `path` is refused by the web renderer too until it is drawn. */
val DRAWN_CLIP_SHAPES = setOf("rect", "roundRect", "ellipse", "star", "polygon", "tiles")

/** `slices`: [count] horizontal bands of the box, shifted sideways by `sliceAmount` (seeded). */
data class Slices(val count: Int, val seed: Int)

data class Blocks(val tracks: Map<String, List<TrackKey>> = emptyMap(), val clip: ClipShape? = null, val slices: Slices? = null)

/** `blocks.ts NEUTRAL` (MUST match `presets.py`), for the properties drawn here. */
internal val NEUTRAL = mapOf(
    "x" to 0.0, "y" to 0.0, "scale" to 1.0, "rotate" to 0.0, "anchorX" to 0.5, "anchorY" to 0.5,
    "opacity" to 1.0, "brightness" to 1.0, "contrast" to 1.0, "saturate" to 1.0, "hue" to 0.0,
    "invert" to 0.0, "sepia" to 0.0, "grayscale" to 0.0, "clipProgress" to 1.0,
    "blur" to 0.0, "motionSmear" to 0.0, "smearAngle" to 0.0, "radialSmear" to 0.0, "sliceAmount" to 0.0,
)

/** Track properties a video clip draws; any other one is listed in [RenderPlan.notDrawn]. */
val DRAWN_TRACKS: Set<String> = NEUTRAL.keys

/** `blocks.ts trackValue`: the value at [tMs] (layer time), held before the first and after the last key. */
fun trackValue(keys: List<TrackKey>?, tMs: Double, neutral: Double): Double {
    if (keys.isNullOrEmpty()) return neutral
    if (tMs <= keys.first().tMs) return keys.first().v
    for (i in 0 until keys.size - 1) {
        val a = keys[i]
        val b = keys[i + 1]
        if (tMs < b.tMs) return a.v + (b.v - a.v) * applyEase(a.ease, (tMs - a.tMs) / (b.tMs - a.tMs))
    }
    return keys.last().v
}

/**
 * A point of the clip's box (box units, y down) → the same point before the transform:
 * u' = a·u + b·v + c, v' = d·u + e·v + f. The shader draws the box and asks where each pixel
 * came from; outside 0-1 nothing of the clip is there.
 */
data class Affine(val a: Double, val b: Double, val c: Double, val d: Double, val e: Double, val f: Double) {
    fun at(u: Double, v: Double): Pair<Double, Double> = Pair(a * u + b * v + c, d * u + e * v + f)
}

/**
 * `geometry.sourceTurn` (the media turned clockwise by -90, 90 or 180 degrees inside its box, as
 * `VideoRegion.tsx` rotates it about the box's centre): a box point → the media's own point.
 */
fun turnToMedia(turn: Int): Affine = when (turn) {
    90 -> Affine(0.0, 1.0, 0.0, -1.0, 0.0, 1.0) // the media's top left sits at the box's top right
    -90 -> Affine(0.0, -1.0, 1.0, 1.0, 0.0, 0.0)
    180 -> Affine(-1.0, 0.0, 1.0, 0.0, -1.0, 1.0)
    else -> Affine(1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
}

/**
 * The part of the box a clip shape shows (box units): inside the rectangle and a·u + b·v ≤ c,
 * and inside [outline] when there is one (the shapes a rectangle and a half-plane cannot hold).
 */
data class Shown(val x0: Double, val y0: Double, val x1: Double, val y1: Double, val a: Double = 0.0, val b: Double = 0.0, val c: Double = 1.0, val outline: Outline? = null)

/**
 * A CSS `clip-path` the web renderer writes, in px of the box (y down), filled non-zero as CSS
 * does: [polygons] (`polygon()`, and the rectangles of a tile `path()`), or a [circle] (centre
 * x, y and radius), or a [round] inset (`inset(h% h% round r)`: the share h cut from each side
 * and the corner radius in px).
 */
data class Outline(
    val polygons: List<List<Pair<Double, Double>>> = emptyList(),
    val circle: Triple<Double, Double, Double>? = null,
    val round: Pair<Double, Double>? = null,
)

private val ALL = Shown(0.0, 0.0, 1.0, 1.0)

/**
 * `blocks.ts blockLook` for one frame. [filters]: colour steps in order, each 12 numbers (three
 * rows of r, g, b factors and an offset), the result clamped to 0-1 after every step as CSS does.
 * [shown] is null when the clip shape hides everything.
 */
class BlockLook(
    val opacity: Double, val toSource: Affine, val filters: List<DoubleArray>, val shown: Shown?,
    val radial: Radial? = null,
    /** Motion smear: its length along x and y in output px. */
    val smear: Pair<Double, Double>? = null,
    /** CSS `blur()`: the Gaussian's standard deviation in output px, 0 for none. */
    val blurPx: Double = 0.0,
    /** Slices: each band's sideways shift in px of the box, top band first; null for none. */
    val slices: DoubleArray? = null,
) {
    /** No clip shape: what a smear or blur spills past the box edge shows too. */
    val unclipped: Boolean get() = shown == ALL
}

/** `radialSmear`: the amount and the origin (the anchor) in box units. */
data class Radial(val amount: Double, val originX: Double, val originY: Double)

/** One sample of a kernel pass: where to read, in pixels from the pixel drawn, and its weight. */
data class Tap(val dx: Double, val dy: Double, val weight: Double)

const val RADIAL_TAPS = 8
private const val SMEAR_TAPS = 13

/**
 * `VideoRegion.tsx`'s radial smear: the picture and 7 copies of it scaled up about the origin,
 * copy i laid over at opacity 1/(i+2), which is the plain average of the 8 (each covers the box).
 */
fun radialScales(amount: Double): DoubleArray = DoubleArray(RADIAL_TAPS) { 1 + 0.32 * amount * it / 7 }

/**
 * `MotionSmear.tsx`: the plain average of 13 copies moved along ([dx], [dy]) by -0.5 to 0.5 of
 * it. Chrome moves each copy (`feOffset`) by whole pixels, rounded half up (measured on stills
 * at scale 1: 29.5 moved 30, -29.5 moved -29), so a tap reads that far back.
 */
fun smearTaps(dx: Double, dy: Double): List<Tap> = (0 until SMEAR_TAPS).map { i ->
    val position = i.toDouble() / (SMEAR_TAPS - 1) - 0.5
    Tap(-floor(dx * position + 0.5), -floor(dy * position + 0.5), 1.0 / SMEAR_TAPS)
}

/** The most taps one kernel pass reads, and the widest Gaussian that fits in them. */
const val MAX_TAPS = 151
private const val MAX_PASS_SIGMA = 50.0

/**
 * One axis of a Gaussian blur of standard deviation [sigma] px, out to 3 sigma: offsets along
 * the axis and weights. Two neighbouring pixels are read as one tap between them (the texture's
 * linear filter weighs them), which halves the reads and changes nothing else.
 */
fun blurTaps(sigma: Double): List<Pair<Double, Double>> {
    val radius = ceil(3 * sigma).toInt()
    val w = DoubleArray(radius + 2) { if (it <= radius) exp(-it * it / (2 * sigma * sigma)) else 0.0 }
    val sum = w[0] + 2 * w.drop(1).sum()
    val taps = arrayListOf(0.0 to w[0] / sum)
    for (k in 1..radius step 2) {
        val pair = w[k] + w[k + 1]
        val offset = (k * w[k] + (k + 1) * w[k + 1]) / pair
        taps += offset to pair / sum
        taps += -offset to pair / sum
    }
    return taps
}

/** A blur wider than one pass draws is several narrower ones in a row (their variances add). */
fun blurPasses(sigma: Double): List<Double> {
    val n = ceil((sigma / MAX_PASS_SIGMA) * (sigma / MAX_PASS_SIGMA)).toInt().coerceAtLeast(1)
    return List(n) { sigma / sqrt(n.toDouble()) }
}

private fun fixed(v: Double, digits: Int): Double {
    val scale = Math.pow(10.0, digits.toDouble())
    return Math.round(v * scale) / scale
}

/**
 * `blocks.ts clipAt` for a `rect`: the web renderer's CSS insets (and the diagonal's polygon) as
 * a region. Progress 0 hides the clip, 1 shows all of it.
 */
fun clipShown(clip: ClipShape, p: Double): Shown? {
    if (p >= 1) return ALL
    if (p <= 0) return null
    val gone = fixed((1 - p) * 100, 3) / 100
    val half = fixed((1 - p) * 50, 3) / 100
    val reach = 2 * p // the moving diagonal u + v = reach, mirrored for the starting corner
    return when (clip.dir) {
        "left" -> Shown(0.0, 0.0, 1 - gone, 1.0) // opens from the left edge
        "right" -> Shown(gone, 0.0, 1.0, 1.0)
        "up" -> Shown(0.0, gone, 1.0, 1.0) // opens upward from the bottom
        "down" -> Shown(0.0, 0.0, 1.0, 1 - gone)
        "topLeft" -> ALL.copy(a = 1.0, b = 1.0, c = reach)
        "topRight" -> ALL.copy(a = -1.0, b = 1.0, c = reach - 1)
        "bottomLeft" -> ALL.copy(a = 1.0, b = -1.0, c = reach - 1)
        "bottomRight" -> ALL.copy(a = -1.0, b = -1.0, c = reach - 2)
        else -> Shown(half, half, 1 - half, 1 - half)
    }
}

/**
 * `blocks.ts clipAt` (with `shapes.ts shapeClip` / `tilesClip`) for every shape over a [w] x [h]
 * px box at progress [p]: `rect` as [clipShown], the others as an [Outline], with the numbers
 * rounded as the web renderer writes them. Null hides the clip.
 */
fun clipRegion(clip: ClipShape, p: Double, w: Double, h: Double): Shown? {
    if (p >= 1) return ALL
    if (clip.shape == "tiles") {
        // the first tile shows on the reveal's first frame, every tile at 1
        val shown = minOf(clip.order.size, floor(maxOf(0.0, p) * clip.order.size).toInt() + 1)
        val tw = w / clip.cols
        val th = h / clip.rows
        val rects = clip.order.take(shown).map { k ->
            val x0 = fixed(k % clip.cols * tw, 3)
            val y0 = fixed(k / clip.cols * th, 3)
            val x1 = fixed((k % clip.cols + 1) * tw, 3)
            val y1 = fixed((k / clip.cols + 1) * th, 3)
            listOf(x0 to y0, x1 to y0, x1 to y1, x0 to y1)
        }
        return ALL.copy(outline = Outline(polygons = rects))
    }
    if (p <= 0) return null
    val cx = clip.cx * w
    val cy = clip.cy * h
    return when (clip.shape) {
        "rect" -> clipShown(clip, p)
        "roundRect" -> ALL.copy(outline = Outline(round = fixed((1 - p) * 50, 3) / 100 to fixed(clip.radius * minOf(w, h), 1)))
        "ellipse" -> ALL.copy(outline = Outline(circle = Triple(cx, cy, fixed(p * Math.hypot(w, h) / 2, 1))))
        "star" -> {
            val outer = p * Math.hypot(w, h)
            ALL.copy(outline = Outline(polygons = listOf((0 until 10).map { i ->
                val r = if (i % 2 == 0) outer else outer * 0.45 // the star's inner points
                val a = -Math.PI / 2 + i * Math.PI / 5
                fixed(cx + r * cos(a), 1) to fixed(cy + r * sin(a), 1)
            })))
        }
        "polygon" -> ALL.copy(outline = Outline(polygons = listOf(clip.points.map { (x, y) ->
            fixed(cx + (x * w - cx) * p, 1) to fixed(cy + (y * h - cy) * p, 1)
        })))
        else -> ALL // `path`: listed as not drawn
    }
}

/**
 * CSS `translate(x·outW, y·outH) rotate(r) scale(s)` about the anchor, inverted. The numbers are
 * rounded as the web renderer writes them into CSS.
 */
fun inverseTransform(x: Double, y: Double, scale: Double, rotate: Double, anchorX: Double, anchorY: Double, boxW: Double, boxH: Double, outW: Int, outH: Int): Affine {
    if (x == 0.0 && y == 0.0 && scale == 1.0 && rotate == 0.0) return Affine(1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    val s = fixed(scale, 5)
    val r = Math.toRadians(fixed(rotate, 3))
    val ox = fixed(anchorX * 100, 3) / 100 * boxW
    val oy = fixed(anchorY * 100, 3) / 100 * boxH
    val tx = ox + fixed(x * outW, 2)
    val ty = oy + fixed(y * outH, 2)
    val c = cos(r) / s
    val n = sin(r) / s
    // source = anchor + R(-r)·(pixel − anchor − translate) / s, in box pixels, then box units
    return Affine(
        c, n * boxH / boxW, (ox - c * tx - n * ty) / boxW,
        -n * boxW / boxH, c, (oy + n * tx - c * ty) / boxH,
    )
}

private fun matrix(vararg rows: Double): DoubleArray {
    require(rows.size == 9)
    return DoubleArray(12) { i -> if (i % 4 == 3) 0.0 else rows[i / 4 * 3 + i % 4] }
}

private fun slope(k: Double, offset: Double) = doubleArrayOf(k, 0.0, 0.0, offset, 0.0, k, 0.0, offset, 0.0, 0.0, k, offset)

/**
 * The CSS filter functions (Filter Effects 1, on sRGB values) in the order `blockLook` writes
 * them: brightness, contrast, saturate, hue-rotate, invert, sepia, grayscale. A neutral one is
 * left out, as there.
 */
fun colourFilters(value: (String) -> Double): List<DoubleArray> {
    val steps = ArrayList<DoubleArray>()
    val brightness = value("brightness")
    if (brightness != 1.0) steps += slope(fixed(brightness, 4), 0.0)
    val contrast = value("contrast")
    if (contrast != 1.0) fixed(contrast, 4).let { steps += slope(it, 0.5 - 0.5 * it) }
    val saturate = value("saturate")
    if (saturate != 1.0) fixed(saturate, 4).let { s ->
        steps += matrix(
            0.213 + 0.787 * s, 0.715 - 0.715 * s, 0.072 - 0.072 * s,
            0.213 - 0.213 * s, 0.715 + 0.285 * s, 0.072 - 0.072 * s,
            0.213 - 0.213 * s, 0.715 - 0.715 * s, 0.072 + 0.928 * s,
        )
    }
    val hue = value("hue")
    if (hue != 0.0) {
        val c = cos(Math.toRadians(fixed(hue, 2)))
        val s = sin(Math.toRadians(fixed(hue, 2)))
        steps += matrix(
            0.213 + c * 0.787 - s * 0.213, 0.715 - c * 0.715 - s * 0.715, 0.072 - c * 0.072 + s * 0.928,
            0.213 - c * 0.213 + s * 0.143, 0.715 + c * 0.285 + s * 0.140, 0.072 - c * 0.072 - s * 0.283,
            0.213 - c * 0.213 - s * 0.787, 0.715 - c * 0.715 + s * 0.715, 0.072 + c * 0.928 + s * 0.072,
        )
    }
    val invert = value("invert")
    if (invert != 0.0) fixed(invert, 4).coerceAtMost(1.0).let { steps += slope(1 - 2 * it, it) }
    val sepia = value("sepia")
    if (sepia != 0.0) (1 - fixed(sepia, 4).coerceAtMost(1.0)).let { t ->
        steps += matrix(
            0.393 + 0.607 * t, 0.769 - 0.769 * t, 0.189 - 0.189 * t,
            0.349 - 0.349 * t, 0.686 + 0.314 * t, 0.168 - 0.168 * t,
            0.272 - 0.272 * t, 0.534 - 0.534 * t, 0.131 + 0.869 * t,
        )
    }
    val grayscale = value("grayscale")
    if (grayscale != 0.0) (1 - fixed(grayscale, 4).coerceAtMost(1.0)).let { t ->
        steps += matrix(
            0.2126 + 0.7874 * t, 0.7152 - 0.7152 * t, 0.0722 - 0.0722 * t,
            0.2126 - 0.2126 * t, 0.7152 + 0.2848 * t, 0.0722 - 0.0722 * t,
            0.2126 - 0.2126 * t, 0.7152 - 0.7152 * t, 0.0722 + 0.9278 * t,
        )
    }
    return steps
}

/** One sRGB pixel (0-1) through [filters], as the shader applies them. */
fun filtered(filters: List<DoubleArray>, rgb: DoubleArray): DoubleArray =
    filters.fold(rgb) { c, m -> DoubleArray(3) { i -> (m[4 * i] * c[0] + m[4 * i + 1] * c[1] + m[4 * i + 2] * c[2] + m[4 * i + 3]).coerceIn(0.0, 1.0) } }

/** `shapes.ts hash01`: a deterministic 0-1 from integers, in the same 32-bit arithmetic. */
fun hash01(vararg n: Int): Double {
    var x = 2166136261L.toInt()
    for (v in n) x = (x xor v) * 16777619 // Math.imul: Int multiplication wraps the same way
    return (x.toLong() and 0xffffffffL) % 10007 / 10007.0
}

/** `blocks.ts seedOf`: the layer id's string hash, wrapped to 32 bits. */
fun seedOf(id: String): Int = id.fold(0) { s, c -> s * 31 + c.code }

/**
 * `blocks.ts` slices at layer [frame]: band i of [slices] moves (hash01(seed, frame, i) - 0.5) x
 * 0.16 x [boxW] x [amount] px, written into CSS to one decimal.
 */
fun sliceShifts(slices: Slices, layerId: String, amount: Double, frame: Int, boxW: Double): DoubleArray {
    val seed = slices.seed xor seedOf(layerId)
    return DoubleArray(slices.count) { i -> fixed((hash01(seed, frame, i) - 0.5) * 0.16 * boxW * amount, 1) }
}

/**
 * Everything [blocks] do at [tMs] (layer time, layer [frame]) over a [boxW] x [boxH] px box in an
 * [outW] x [outH] output. Tracks are read 1 ms late ([FRAME_MS_SLACK]), as `blockLook` does.
 */
fun blockLook(blocks: Blocks, tMs: Double, boxW: Double, boxH: Double, outW: Int, outH: Int, frame: Int = 0, layerId: String = ""): BlockLook {
    val value = { k: String -> trackValue(blocks.tracks[k], tMs + FRAME_MS_SLACK, NEUTRAL.getValue(k)) }
    val length = value("motionSmear") * outH / 1080
    val angle = value("smearAngle") * Math.PI / 180
    val radial = value("radialSmear")
    val blur = value("blur")
    return BlockLook(
        radial = if (radial > 0) Radial(radial, value("anchorX"), value("anchorY")) else null,
        smear = if (length > 0) Pair(length * cos(angle), length * sin(angle)) else null,
        blurPx = if (blur > 0) fixed(blur * outH / 1080, 2) else 0.0,
        opacity = value("opacity"),
        toSource = inverseTransform(value("x"), value("y"), value("scale"), value("rotate"), value("anchorX"), value("anchorY"), boxW, boxH, outW, outH),
        filters = colourFilters(value),
        shown = if (blocks.clip == null) ALL else clipRegion(blocks.clip, value("clipProgress"), boxW, boxH),
        slices = blocks.slices?.takeIf { value("sliceAmount") > 0 }?.let { sliceShifts(it, layerId, value("sliceAmount"), frame, boxW) },
    )
}

/** A keyframe track as the schema stores it. */
internal fun trackKeys(keys: org.json.JSONArray): List<TrackKey> = (0 until keys.length()).map { i ->
    val key = keys.getJSONObject(i)
    TrackKey(key.getLong("tMs"), key.getDouble("v"), key.optString("ease", "linear"))
}

internal fun blocksOf(layer: JSONObject): Blocks {
    val tracks = layer.optJSONObject("tracks")
    val read = tracks?.keys()?.asSequence()?.filter { it in DRAWN_TRACKS }?.associateWith { k -> trackKeys(tracks.getJSONArray(k)) } ?: emptyMap()
    val clip = layer.optJSONObject("clip")?.takeIf { it.optString("shape") in DRAWN_CLIP_SHAPES }?.let { c ->
        val points = c.optJSONArray("points")
        val order = c.optJSONArray("order")
        ClipShape(
            c.getString("shape"), c.optString("dir", "center"), c.optDouble("cx", 0.5), c.optDouble("cy", 0.5),
            c.optDouble("radius", 0.1),
            (0 until (points?.length() ?: 0)).map { i -> points!!.getJSONArray(i).let { it.getDouble(0) to it.getDouble(1) } },
            c.optInt("cols", 1), c.optInt("rows", 1),
            (0 until (order?.length() ?: 0)).map { order!!.getInt(it) },
        )
    }
    val slices = layer.optJSONObject("slices")?.let { Slices(it.getInt("count"), it.getInt("seed")) }
    return Blocks(read, clip, slices)
}
