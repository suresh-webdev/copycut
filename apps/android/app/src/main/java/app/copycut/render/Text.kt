package app.copycut.render

import org.json.JSONObject

/**
 * Text layers for the phone renderer (ADR 0006 stage 2), the same maths as the web renderer:
 * `layers/TextLayer.tsx` (layout), `lib/textAnim.ts` (in/out animation), `lib/scramble.ts` and
 * `lib/fonts.ts` (the bundled faces). Pure, so it is unit tested on the JVM; [TextPainter] draws.
 */
data class TextItem(
    val layerId: String,
    /** Paint order among all layers (zIndex, then position in `layers`). */
    val paint: Int,
    val startFrame: Long,
    val endFrame: Long,
    val text: String,
    /** Centre of the visible ink, output-relative. */
    val x: Double,
    val y: Double,
    val family: String,
    val weight: Int,
    val italic: Boolean,
    val sizeRel: Double,
    val color: Int, // ARGB
    val letterSpacing: Double, // em
    val align: String,
    val scaleY: Double,
    val animIn: String,
    val animOut: String,
    val animMs: Long,
    val opacity: List<OpacityKey>,
    /** Its transform tracks and `rect` clip, over the whole frame (`TextLayer.tsx`); null when it has none. */
    val blocks: Blocks? = null,
    /** A corner pin: the text is drawn in perspective, before [blocks] act on it. */
    val pin: Pin? = null,
    /** Only the letters' outline is drawn, this wide (a fraction of the output height); 0 = filled letters. */
    val outlineRel: Double = 0.0,
    /** `blend: "difference"` on white letters: they show the negative of the picture under them. */
    val difference: Boolean = false,
)

/** Schema `Pin`: the frame rectangle [rect] is drawn onto each key's four corners. */
data class Pin(val rect: Rect, val keys: List<PinKey>)

/** [corners]: x, y of the top-left, top-right, bottom-right and bottom-left corner, frame fractions. */
data class PinKey(val tMs: Long, val corners: List<Double>, val ease: String)

/** `blocks.ts pinCorners`: the pin's corners at [tMs] (layer time), read 1 ms late as tracks are. */
fun pinCorners(pin: Pin, tMs: Double): List<Double> {
    val at = tMs + FRAME_MS_SLACK
    var i = 0
    while (i < pin.keys.size - 1 && at >= pin.keys[i + 1].tMs) i++
    val a = pin.keys[i]
    val b = pin.keys.getOrNull(i + 1)
    if (b == null || at <= a.tMs) return a.corners
    val k = applyEase(a.ease, (at - a.tMs) / (b.tMs - a.tMs))
    return a.corners.zip(b.corners) { p, q -> p + (q - p) * k }
}

/**
 * `blocks.ts pinMap`: the projective map taking [rect] onto [corners] (both px), as a, b, c, d,
 * e, f, g, h with x' = (a x + b y + c) / (g x + h y + 1), y' = (d x + e y + f) / (g x + h y + 1).
 */
fun pinMap(rect: Rect, corners: List<Double>): DoubleArray {
    val (x0, y0, x1, y1, x2) = corners
    val (y2, x3, y3) = corners.drop(5)
    val dx1 = x1 - x2; val dx2 = x3 - x2; val sx = x0 - x1 + x2 - x3
    val dy1 = y1 - y2; val dy2 = y3 - y2; val sy = y0 - y1 + y2 - y3
    val den = dx1 * dy2 - dy1 * dx2
    val g = (sx * dy2 - sy * dx2) / den
    val h = (dx1 * sy - dy1 * sx) / den
    val a = (x1 - x0 + g * x1) / rect.w; val b = (x3 - x0 + h * x3) / rect.h
    val d = (y1 - y0 + g * y1) / rect.w; val e = (y3 - y0 + h * y3) / rect.h
    val gu = g / rect.w; val hv = h / rect.h
    val w0 = 1 - gu * rect.x - hv * rect.y
    return doubleArrayOf(a, b, x0 - a * rect.x - b * rect.y, d, e, y0 - d * rect.x - e * rect.y, gu, hv).also { m -> for (i in m.indices) m[i] /= w0 }
}

/** `textAnim.ts TextLook`. */
data class TextLook(val opacity: Double, val dy: Double, val scale: Double, val letterSpacing: Double, val text: String)

/** `blocks.ts`: tracks are read 1 ms late, so a hold ending on a frame's rounded ms ends before it. */
const val FRAME_MS_SLACK = 1.0

/** `textAnim.ts textLook`: the in/out animation at [frame] (layer frame) for a [height] px output. */
fun textLook(item: TextItem, frame: Long, fps: Int, height: Int): TextLook {
    val d = maxOf(1L, msToFrame(item.animMs, fps)).toDouble()
    val duration = item.endFrame - item.startFrame
    val pIn = (frame / d).coerceIn(0.0, 1.0)
    val pOut = ((frame - (duration - d)) / d).coerceIn(0.0, 1.0)
    var opacity = 1.0
    var dy = 0.0
    var scale = 1.0
    var spacing = item.letterSpacing
    var text = item.text
    when (item.animIn) {
        "fade" -> opacity *= pIn
        "fade_up" -> { opacity *= pIn; dy += (1 - pIn) * 0.02 * height }
        "fade_down" -> { opacity *= pIn; dy -= (1 - pIn) * 0.02 * height }
        "scale_in" -> { opacity *= pIn; scale *= 0.85 + 0.15 * pIn }
        "typewriter" -> text = text.take(Math.round(text.length * pIn).toInt())
        "scramble" -> text = scrambleText(text, frame * 1000.0 / fps, item.animMs)
        "letter_spread" -> { opacity *= pIn; spacing -= (1 - pIn) * 0.15 }
    }
    when (item.animOut) {
        "fade" -> opacity *= 1 - pOut
        "fade_up" -> { opacity *= 1 - pOut; dy -= pOut * 0.02 * height }
        "fade_down" -> { opacity *= 1 - pOut; dy += pOut * 0.02 * height }
        "scale_out" -> { opacity *= 1 - pOut; scale *= 1 + 0.1 * pOut }
    }
    return TextLook(opacity, dy, scale, spacing, text)
}

private const val GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
private const val STEP_MS = 83
private const val LOCK_FROM = 0.45

/** `scramble.ts hash`, as an unsigned 32-bit value. */
private fun hash(a: Int, b: Int): Long {
    var h = (a * 374761393L + b * 668265263L).toInt()
    h = (h xor (h ushr 13)) * 1274126177
    return (h xor (h ushr 16)).toLong() and 0xFFFFFFFFL
}

/** `scramble.ts scrambleText`: the text [tMs] into a scramble lasting [durationMs]. */
fun scrambleText(text: String, tMs: Double, durationMs: Long): String {
    if (durationMs <= 0 || tMs >= durationMs) return text
    val progress = maxOf(0.0, tMs) / durationMs
    val step = Math.floor(maxOf(0.0, tMs) / STEP_MS).toInt()
    val chars = text.codePoints().toArray()
    val n = chars.size
    val out = StringBuilder()
    for ((i, ch) in chars.withIndex()) {
        val order = hash(i, n) % n
        val locked = progress >= LOCK_FROM + (1 - LOCK_FROM) * (order.toDouble() / n)
        if (String(Character.toChars(ch)).isBlank() || locked) out.appendCodePoint(ch)
        else out.append(GLYPHS[(hash(i + 1, step + 1) % GLYPHS.length).toInt()])
    }
    return out.toString()
}

/**
 * One bundled face, MUST equal `engine/renderer/src/lib/fonts.ts BUNDLED_FONTS` (checked by
 * `TextTest` against that file). [file] is in the app's assets: Gradle takes the web renderer's
 * own `src/fonts` folder, licences included. [weights] is the CSS weight range the face serves,
 * [width] the `wdth` it is pinned to, [sizeAdjust] the CSS size-adjust (glyphs and metrics).
 */
data class FontFace(val family: String, val file: String, val weights: IntRange, val width: Double = 100.0, val sizeAdjust: Double = 1.0)

val BUNDLED_FONTS = listOf(
    FontFace("League Gothic", "LeagueGothic-wdth.ttf", 400..400),
    FontFace("League Gothic Semi Condensed", "LeagueGothic-wdth.ttf", 400..400, width = 87.5),
    FontFace("League Gothic Condensed", "LeagueGothic-wdth.ttf", 400..400, width = 75.0),
    FontFace("Noto Serif Display Condensed", "NotoSerifDisplay-CondensedSemiBold.ttf", 100..900),
    FontFace("Arial", "Arimo-wght.ttf", 400..700),
    FontFace("Georgia", "Gelasio-wght.ttf", 400..700),
    FontFace("Times New Roman", "Tinos-Regular.ttf", 400..400),
    FontFace("Times New Roman", "Tinos-Bold.ttf", 700..700),
    FontFace("Courier New", "Cousine-Regular.ttf", 400..400),
    FontFace("Impact", "Anton-Regular.ttf", 100..900, sizeAdjust = 0.943),
    FontFace("Arial Black", "ArchivoBlack-Regular.ttf", 100..900, sizeAdjust = 1.05),
    FontFace("Arial Narrow", "ArchivoNarrow-wght.ttf", 400..700, sizeAdjust = 1.035),
    FontFace("Snell Roundhand", "PinyonScript-Regular.ttf", 100..500, sizeAdjust = 0.919),
    FontFace("Snell Roundhand", "PinyonScript-Regular.ttf", 600..900, sizeAdjust = 0.935),
    FontFace("Chalkboard SE", "ComicNeue-Bold.ttf", 100..500, sizeAdjust = 1.066),
    FontFace("Chalkboard SE", "ComicNeue-Bold.ttf", 600..900, sizeAdjust = 1.139),
    FontFace("Gill Sans", "Cabin-wdth-wght.ttf", 400..700, sizeAdjust = 0.966),
    FontFace("Trebuchet MS", "PTSans-Regular.ttf", 400..400, sizeAdjust = 1.049),
    FontFace("Trebuchet MS", "PTSans-Bold.ttf", 700..700, sizeAdjust = 1.049),
    FontFace("Marker Felt", "Kalam-Bold.ttf", 100..900, sizeAdjust = 1.149),
    FontFace("Avenir Next", "Mulish-wght.ttf", 200..900, sizeAdjust = 1.034),
    FontFace("Orbitron", "Orbitron-wght.ttf", 400..900),
    FontFace("Oxanium", "Oxanium-wght.ttf", 200..800),
)

/** CSS font matching by weight among a family's faces; null when the family is not bundled. */
fun fontFace(family: String, weight: Int): FontFace? {
    val faces = BUNDLED_FONTS.filter { it.family == family }
    faces.firstOrNull { weight in it.weights }?.let { return it }
    val below = faces.filter { it.weights.last < weight }.maxByOrNull { it.weights.last }
    val above = faces.filter { it.weights.first > weight }.minByOrNull { it.weights.first }
    return when {
        weight < 400 -> below ?: above
        weight > 500 -> above ?: below
        else -> above?.takeIf { it.weights.first <= 500 } ?: below ?: above
    }
}

/** The weight the face is drawn at: the request, clamped to what the face serves. */
fun drawnWeight(face: FontFace, weight: Int): Int = weight.coerceIn(face.weights.first, face.weights.last)

/** The browser thickens a face lighter than 600 when 600 or more is asked for. */
fun fauxBold(face: FontFace, weight: Int): Boolean = weight >= 600 && face.weights.last < 600

/**
 * The sigma, in frame px, of a text's CSS blur of [blurPx] once its transform [toFrame] (a turn
 * and an even scale, as the block tracks give) has been applied: the web blurs, then transforms.
 */
fun textBlurSigma(blurPx: Double, toFrame: List<Double>): Double =
    blurPx * Math.sqrt(Math.abs(toFrame[0] * toFrame[4] - toFrame[1] * toFrame[3]))

/** A line's left edge and baseline inside the text's box, in px before the box is scaled. */
data class TextLine(val x: Double, val baseline: Double)

/** The CSS box of a text layer (its centre is the layer's `position`) and its lines. */
data class TextBox(val w: Double, val h: Double, val lines: List<TextLine>)

/**
 * `TextLayer.tsx` as the browser lays it out: `white-space: pre` lines of height [fontSize]
 * (`line-height: 1`), each [widths] wide INCLUDING the spacing after its last letter, the box
 * padded on the left by that spacing so its centre is the centre of the ink. The baseline sits
 * where Chrome puts it: ascent and descent (px, of the size-adjusted face) rounded to whole
 * pixels, the leading above them floored.
 */
fun textBox(fontSize: Double, spacingPx: Double, align: String, widths: List<Double>, ascent: Double, descent: Double): TextBox {
    val content = widths.maxOrNull() ?: 0.0
    val pad = maxOf(0.0, spacingPx)
    val a = Math.round(ascent)
    val top = Math.floor((fontSize - (a + Math.round(descent))) / 2) + a
    val lines = widths.mapIndexed { i, w ->
        val shift = when (align) { "left" -> 0.0; "right" -> content - w; else -> (content - w) / 2 }
        TextLine(pad + shift, i * fontSize + top)
    }
    return TextBox(pad + content, widths.size * fontSize, lines)
}

/**
 * The frame row a line's baseline is drawn on, [fromCentre] px below the text's centre
 * [centreY]. Chrome puts it on a whole pixel: the layer's `top` is rounded first, then the
 * baseline (measured on Remotion stills, scaled text too). Across the line nothing is rounded.
 */
fun baselineY(centreY: Double, fromCentre: Double): Double = Math.floor(Math.round(centreY) + fromCentre + 0.5)

private fun textColor(hex: String): Int {
    val v = hex.removePrefix("#").toLong(16)
    return if (hex.length == 9) ((v and 0xFF) shl 24 or (v shr 8)).toInt() else (0xFF000000 or v).toInt()
}

/**
 * Why the phone renderer cannot draw this text layer yet; null when it can. A text that is
 * another layer's matte is never drawn itself (as on the web); this says whether it can mask.
 */
fun textNotDrawn(layer: JSONObject, asMatte: Boolean = false): String? {
    val style = layer.getJSONObject("style")
    val tracks = layer.optJSONObject("tracks")
    return when {
        layer.has("matte") -> "text through a matte"
        layer.has("slices") -> "text with slices"
        asMatte && layer.has("pin") -> "text with a pin" // a matte is laid over the clip flat
        asMatte && (layer.has("clip") || tracks?.keys()?.asSequence()?.any { it != "opacity" } == true) -> "text with a clip or block tracks"
        layer.optJSONObject("clip")?.let { it.optString("shape") != "rect" || it.optString("dir", "center") in DIAGONALS } == true -> "text with a clip that is not a straight rect"
        // white in a difference blend is one GL blend function; any other blend needs the frame read back
        layer.optString("blend", "normal").let { it != "normal" && !(it == "difference" && whiteInk(style)) } -> "text with a blend"
        tracks?.keys()?.asSequence()?.any { it !in SHAPE_TRACKS && it != "blur" } == true -> "text with block tracks"
        tracks?.has("blur") == true && layer.has("clip") -> "text with a blur and a clip" // CSS blurs first, then clips
        fontFace(style.getString("fontFamily"), style.optInt("weight", 400)) == null -> "text in a font that is not bundled"
        else -> null
    }
}

fun textItem(layer: JSONObject, paint: Int, fps: Int): TextItem {
    val style = layer.getJSONObject("style")
    val position = layer.optJSONObject("position")
    val animation = layer.optJSONObject("animation")
    val start = msToFrame(layer.getLong("startMs"), fps)
    return TextItem(
        layerId = layer.getString("id"), paint = paint, startFrame = start,
        endFrame = start + maxOf(1, msToFrame(layer.getLong("endMs"), fps) - start),
        text = layer.getString("text"),
        x = position?.getDouble("x") ?: 0.5, y = position?.getDouble("y") ?: 0.5,
        family = style.getString("fontFamily"), weight = style.optInt("weight", 400),
        italic = style.optBoolean("italic", false), sizeRel = style.getDouble("sizeRel"),
        color = textColor(style.getString("color")), letterSpacing = style.optDouble("letterSpacing", 0.0),
        align = style.optString("align", "center"), scaleY = style.optDouble("scaleY", 1.0),
        animIn = animation?.optString("in", "none") ?: "none", animOut = animation?.optString("out", "none") ?: "none",
        animMs = animation?.optLong("durationMs", 400) ?: 400,
        opacity = opacityKeys(layer.optJSONObject("tracks")?.optJSONArray("opacity")),
        blocks = blocksOf(layer).takeIf { it.clip != null || it.tracks.keys.any { k -> k != "opacity" } },
        pin = layer.optJSONObject("pin")?.let { pin ->
            val r = pin.getJSONObject("rect")
            val keys = pin.getJSONArray("keyframes")
            Pin(
                Rect(r.getDouble("x"), r.getDouble("y"), r.getDouble("w"), r.getDouble("h")),
                (0 until keys.length()).map { i ->
                    val key = keys.getJSONObject(i)
                    val corners = key.getJSONArray("corners")
                    PinKey(key.getLong("tMs"), (0 until 4).flatMap { c -> listOf(corners.getJSONArray(c).getDouble(0), corners.getJSONArray(c).getDouble(1)) }, key.optString("ease", "linear"))
                },
            )
        },
        outlineRel = style.optDouble("outlineRel", 0.0),
        difference = layer.optString("blend", "normal") == "difference",
    )
}

private fun whiteInk(style: JSONObject): Boolean = style.getString("color").equals("#FFFFFF", ignoreCase = true)
