package app.copycut.render

import org.json.JSONArray
import org.json.JSONObject

/**
 * The project JSON turned into what a Media3 composition needs (ADR 0006: the phone renderer).
 * Pure, so it is unit tested on the JVM. The same maths as `engine/renderer` (the reference):
 * keyframes and easing (`geometry.ts boxAt / applyEase`), cover-fit of the source crop
 * (`placeCropped`), masks as a window in output units (`clipInset`).
 *
 * Stage 1 draws video clips (box, crop, mask, colour) on the background with the music.
 * Generated warm flashes and supported solid polygons draw in paint order. Stage 2 adds text layers
 * (`Text.kt`), animated boxes and a clip's blocks (`Blocks.kt`: opacity, transform, colour
 * filters, `rect` clip shapes, smears and blur). Cut-outs whose matte is a folder of frames
 * ([MatteFrames], ADR 0009) are drawn; cut-outs from an alpha video, other shape layers, the other block
 * tracks and clip shapes, and text with blocks beyond an opacity track are listed in [RenderPlan.notDrawn].
 */

/** A rectangle in output-relative units (0-1, y down). */
data class Rect(val x: Double, val y: Double, val w: Double, val h: Double)

/** One geometry or mask keyframe: the box at [tMs] (layer time), easing toward the next. */
data class BoxKey(val tMs: Long, val rect: Rect, val ease: String, val opacity: Double = 1.0)

/** `geometry.ts Box`. */
data class Box(val rect: Rect, val opacity: Double)

/**
 * ADR 0009: a cut-out's alpha as grey PNG frames in the folder [dir] (white = subject); frame i
 * is the matte for time i / [fps] of its asset, which the clip enters at frame [inFrame] (Reel
 * frames). The colour is the clip the asset derives from: the [Clip]'s own source.
 */
data class MatteFrames(val dir: String, val count: Int, val fps: Double, val inFrame: Long)

/** `matteFrames.ts matteFrameName`, the footage writer's `frame_name`. */
fun matteFrameName(index: Int): String = "%06d.png".format(index)

/** `matteFrames.ts matteFrameAt`: the matte frame a cut-out shows on Reel [frame], held at both ends. */
fun matteFrameAt(clip: Clip, frame: Long, fps: Int): Int {
    val m = clip.matteFrames!!
    return Math.round((m.inFrame + sourceOffset(clip, frame, fps)) * m.fps / fps).toInt().coerceIn(0, m.count - 1)
}

data class StabilizeKey(val tMs: Long, val dx: Double, val dy: Double)
data class Stabilization(val zoom: Double, val keys: List<StabilizeKey>)

/**
 * One clip on a track, in whole frames as the web renderer cuts (`msToFrame`): it shows on Reel
 * frames [startFrame, endFrame) and plays its asset straight on from frame [inFrame].
 */
data class Clip(
    val layerId: String,
    val assetUri: String,
    val assetWidth: Int,
    val assetHeight: Int,
    val inFrame: Long,
    val startFrame: Long,
    val endFrame: Long,
    val box: List<BoxKey>,
    /** The source crop that is cover-fit into the box ([coverWindow]), source-relative. */
    val crop: Rect,
    val mask: List<BoxKey>,
    val effects: JSONArray,
    val stabilization: Stabilization? = null,
    val blocks: Blocks = Blocks(),
    /** `geometry.sourceTurn`: the media turned clockwise inside its box (-90, 0, 90 or 180). */
    val turn: Int = 0,
    /** Paint order among all layers (zIndex, then position in `layers`). */
    val paint: Int = 0,
    /** `timeMap`: layer time → share of the source interval, frozen on whole frames; null plays straight on. */
    val timeMap: List<TrackKey>? = null,
    /** The interval's last source frame, counted from [inFrame] (`VideoRegion.tsx lastSourceFrame`). */
    val lastSourceFrame: Long = 0,
    /** ADR 0003 matte: the text the clip shows through (or, [matteInverse], everywhere but). */
    val matte: TextItem? = null,
    val matteInverse: Boolean = false,
    /** ADR 0009 cut-out: only the subject of the source shows, through these frames. */
    val matteFrames: MatteFrames? = null,
)

data class Music(val uri: String, val offsetMs: Long)

data class OpacityKey(val ms: Long, val value: Float, val ease: String)

internal fun opacityKeys(array: JSONArray?): List<OpacityKey> =
    if (array == null) emptyList() else (0 until array.length()).map { i ->
        val key = array.getJSONObject(i)
        OpacityKey(key.getLong("tMs"), key.getDouble("v").toFloat(), key.optString("ease", "linear"))
    }

fun opacityAt(keys: List<OpacityKey>, time: Double): Float {
    if (keys.isEmpty()) return 1f
    if (time <= keys.first().ms) return keys.first().value
    val left = keys.last { it.ms <= time }
    val right = keys.firstOrNull { it.ms > time } ?: return left.value
    val progress = applyEase(left.ease, (time - left.ms) / (right.ms - left.ms))
    return (left.value + progress * (right.value - left.value)).toFloat()
}

data class WarmFlash(
    val startFrame: Long,
    val endFrame: Long,
    val colors: List<Int>,
    val angle: Double,
    val keys: List<OpacityKey>,
    val paint: Int = 0,
) {
    fun opacityAt(frame: Long, fps: Int): Float = opacityAt(keys, (frame - startFrame) * 1000.0 / fps)
}

data class SolidPolygon(
    val startFrame: Long,
    val endFrame: Long,
    val color: Int,
    val box: List<BoxKey>,
    val blocks: Blocks,
    val screen: Boolean,
    val paint: Int,
)

data class PolygonFrame(val points: List<Pair<Double, Double>>, val opacity: Float)

/** Move the clipped polygon forward in output pixels, using the same rounded transform as video. */
fun polygonFrame(shape: SolidPolygon, frame: Long, fps: Int, width: Int, height: Int): PolygonFrame? {
    if (frame !in shape.startFrame until shape.endFrame) return null
    val time = (frame - shape.startFrame) * 1000.0 / fps
    val box = boxAt(shape.box, time)
    val w = box.rect.w * width
    val h = box.rect.h * height
    if (w <= 0 || h <= 0) return null
    val look = blockLook(shape.blocks, time, w, h, width, height)
    val shown = look.shown ?: return null
    val opacity = (look.opacity * box.opacity).toFloat()
    if (opacity <= 0f) return null
    val vertices = shown.outline?.polygons?.singleOrNull() ?: listOf(0.0 to 0.0, w to 0.0, w to h, 0.0 to h)
    // blockLook supplies output-to-input (for shaders); the path needs input-to-output.
    val (a, b, c, d, e, f) = look.toSource
    val det = a * e - b * d
    if (!det.isFinite() || det == 0.0) return null
    return PolygonFrame(vertices.map { (x, y) ->
        val u = x / w - c
        val v = y / h - f
        (box.rect.x * width + w * (e * u - b * v) / det) to
            (box.rect.y * height + h * (a * v - d * u) / det)
    }, opacity)
}

data class RenderPlan(
    val width: Int,
    val height: Int,
    val fps: Int,
    val durationMs: Long,
    val frames: Long,
    val background: Int, // ARGB
    /** Paint order bottom to top; clips on one track never overlap in time. */
    val tracks: List<List<Clip>>,
    val music: Music?,
    val notDrawn: List<String>,
    val warmFlashes: List<WarmFlash> = emptyList(),
    val texts: List<TextItem> = emptyList(),
    val polygons: List<SolidPolygon> = emptyList(),
)

/**
 * `lib/time.ts msToFrame` (round half up, the exporter's rule too), so both renderers cut on the
 * same frames. Millisecond times are not whole frames (4 frames = 133.33 ms): rounded per item,
 * Media3 drifted 2 frames over a montage of 133 ms cuts.
 */
fun msToFrame(ms: Long, fps: Int): Long {
    require(ms >= 0) { "ms must be >= 0" }
    return (2 * ms * fps + 1000) / 2000
}

/** Start of [frame] in µs. */
fun frameUs(frame: Long, fps: Int): Long = Math.round(frame * 1_000_000.0 / fps)

/**
 * The source frame (from [Clip.inFrame]) a clip shows on Reel [frame]: straight on, or where its
 * time map points (`VideoRegion.tsx`: round(map x last source frame), held as a still).
 */
fun sourceOffset(clip: Clip, frame: Long, fps: Int): Long {
    val map = clip.timeMap ?: return frame - clip.startFrame
    return Math.round(trackValue(map, (frame - clip.startFrame) * 1000.0 / fps, 0.0) * clip.lastSourceFrame)
}

/** The source time a clip shows on Reel [frame]. */
fun sourceUs(clip: Clip, frame: Long, fps: Int): Long = frameUs(clip.inFrame + sourceOffset(clip, frame, fps), fps)

/** The phone decodes forwards only: a time map is drawn when it never goes back in the source. */
fun playsForward(map: List<TrackKey>): Boolean = map.zipWithNext().all { (a, b) -> b.v >= a.v }

/**
 * Nearest-frame rule: a decoded frame starting at [ptsUs] may stand for [targetUs] when it starts
 * less than half a source frame after it (an exact tie goes to the earlier frame). The decoder
 * shows the LAST such frame.
 */
fun isDue(ptsUs: Long, targetUs: Long, sourceFrameUs: Long): Boolean = 2 * (ptsUs - targetUs) < sourceFrameUs

/**
 * A source whose frames stop long before the time a shot asks for was not read to its end (a
 * reader that gives up part-way). Holding its last frame would show a still for the rest of the
 * shot without a word, so the render fails. A frame or two short is ordinary rounding and holds.
 */
const val HOLD_PAST_END_US = 500_000L

fun endedEarly(lastPtsUs: Long, targetUs: Long): Boolean = targetUs - lastPtsUs > HOLD_PAST_END_US

/** [mask] at [tMs] (layer time) in the units of the clip's [box] then (0-1, y down); the whole box without one. */
fun maskInBox(mask: List<BoxKey>, box: Rect, tMs: Double): Rect {
    if (mask.isEmpty()) return Rect(0.0, 0.0, 1.0, 1.0)
    val m = boxAt(mask, tMs).rect
    return Rect((m.x - box.x) / box.w, (m.y - box.y) / box.h, m.w / box.w, m.h / box.h)
}

/** `geometry.ts applyEase`: the ease on keyframe k governs the segment k → k+1. */
fun applyEase(ease: String, t: Double): Double = when (ease) {
    "easeIn" -> t * t * t
    "easeOut" -> 1 - Math.pow(1 - t, 3.0)
    "easeInOut" -> if (t < 0.5) 4 * t * t * t else 1 - Math.pow(-2 * t + 2, 3.0) / 2
    "hold" -> 0.0
    else -> t
}

/**
 * `geometry.ts boxAt`: the box at [tMs] (layer time), clamped at both ends. A `hold` ends 1 ms
 * before the next key ([FRAME_MS_SLACK]), so it never covers the frame that key starts on.
 */
fun boxAt(keys: List<BoxKey>, tMs: Double): Box {
    val first = keys.first()
    if (tMs <= first.tMs) return Box(first.rect, first.opacity)
    for (i in 0 until keys.size - 1) {
        val a = keys[i]
        val b = keys[i + 1]
        if (tMs < (if (a.ease == "hold") b.tMs - FRAME_MS_SLACK else b.tMs.toDouble())) {
            val p = applyEase(a.ease, maxOf(0.0, (tMs - a.tMs) / (b.tMs - a.tMs)))
            fun lerp(u: Double, v: Double) = u + (v - u) * p
            return Box(
                Rect(lerp(a.rect.x, b.rect.x), lerp(a.rect.y, b.rect.y), lerp(a.rect.w, b.rect.w), lerp(a.rect.h, b.rect.h)),
                lerp(a.opacity, b.opacity),
            )
        }
    }
    return Box(keys.last().rect, keys.last().opacity)
}

/**
 * `geometry.ts placeCropped` (cover) as the source window shown in the box: the box's pixel
 * size divided by the cover scale, centred on the crop's centre (source-relative units).
 */
fun coverWindow(boxW: Double, boxH: Double, srcW: Int, srcH: Int, crop: Rect): Rect {
    val s = maxOf(boxW / (crop.w * srcW), boxH / (crop.h * srcH))
    val ww = boxW / s / srcW
    val wh = boxH / s / srcH
    return Rect(crop.x + crop.w / 2 - ww / 2, crop.y + crop.h / 2 - wh / 2, ww, wh)
}

fun stabilizedWindow(window: Rect, track: Stabilization?, tMs: Double): Rect {
    if (track == null || track.keys.isEmpty()) return window
    val after = track.keys.indexOfFirst { it.tMs > tMs }
    val a = if (after < 0) track.keys.last() else track.keys[maxOf(0, after - 1)]
    val b = if (after > 0) track.keys[after] else a
    val u = if (b.tMs == a.tMs) 0.0 else (tMs - a.tMs) / (b.tMs - a.tMs)
    val w = (window.w / track.zoom).coerceAtMost(1.0)
    val h = (window.h / track.zoom).coerceAtMost(1.0)
    val x = window.x + (window.w - w) / 2 + a.dx + (b.dx - a.dx) * u
    val y = window.y + (window.h - h) / 2 + a.dy + (b.dy - a.dy) * u
    return Rect(x.coerceIn(0.0, 1.0 - w), y.coerceIn(0.0, 1.0 - h), w, h)
}

private fun rectOf(o: JSONObject) = Rect(o.getDouble("x"), o.getDouble("y"), o.getDouble("w"), o.getDouble("h"))

private fun boxKeys(keys: JSONArray): List<BoxKey> = (0 until keys.length()).map { i ->
    val k = keys.getJSONObject(i)
    BoxKey(k.getLong("tMs"), rectOf(k), k.optString("ease", "linear"), k.optDouble("opacity", 1.0))
}

/** What a video layer asks for that the phone does not draw yet (it is drawn without them). */
private fun clipNotDrawn(layer: JSONObject, matteSource: Boolean, drawnMatte: Boolean = false): List<String> {
    val geometry = layer.getJSONObject("geometry")
    val tracks = layer.optJSONObject("tracks")?.keys()?.asSequence()?.filter { it !in DRAWN_TRACKS }?.sorted()?.toList().orEmpty()
    val shape = layer.optJSONObject("clip")?.optString("shape")
    return listOfNotNull(
        "block tracks ${tracks.joinToString(", ")}".takeIf { tracks.isNotEmpty() },
        "$shape clip shape".takeIf { shape != null && shape !in DRAWN_CLIP_SHAPES },
        "contain fit".takeIf { geometry.optString("fit", "cover") != "cover" },
        "time map going back".takeIf { layer.optJSONArray("timeMap")?.let { !playsForward(trackKeys(it)) } == true },
        "matte".takeIf { (layer.has("matte") && !drawnMatte) || matteSource },
        "blend".takeIf { layer.optString("blend", "normal") != "normal" },
    )
}

private fun argb(hex: String): Int {
    val v = hex.removePrefix("#").toLong(16)
    return (0xFF000000 or v).toInt()
}

/**
 * Tracks so that clips that overlap in time keep the web renderer's paint order (zIndex, then
 * position in `layers`): each clip goes on the lowest track that is free for its time AND above
 * every earlier-painted clip it overlaps.
 */
fun assignTracks(clips: List<Pair<Clip, Int>>): List<List<Clip>> {
    val tracks = mutableListOf<MutableList<Clip>>()
    val placed = mutableListOf<Pair<Clip, Int>>() // clip and its track
    for ((clip, _) in clips) {
        val below = placed.filter { (c, _) -> c.startFrame < clip.endFrame && clip.startFrame < c.endFrame }
            .maxOfOrNull { it.second } ?: -1
        var t = below + 1
        while (t < tracks.size && tracks[t].any { it.startFrame < clip.endFrame && clip.startFrame < it.endFrame }) t++
        if (t == tracks.size) tracks.add(mutableListOf())
        tracks[t].add(clip)
        placed.add(clip to t)
    }
    return tracks.map { track -> track.sortedBy { it.startFrame } }
}

fun planFor(project: JSONObject): RenderPlan {
    val meta = project.getJSONObject("meta")
    val width = meta.getInt("width")
    val height = meta.getInt("height")
    val fps = meta.getInt("fps")
    val assets = project.getJSONArray("assets").let { a -> (0 until a.length()).map { a.getJSONObject(it) } }
        .associateBy { it.getString("id") }
    val layers = project.getJSONArray("layers").let { l -> (0 until l.length()).map { l.getJSONObject(it) } }
    val notDrawn = mutableListOf<String>()
    val clips = mutableListOf<Pair<Clip, Int>>()
    val warmFlashes = mutableListOf<WarmFlash>()
    val texts = mutableListOf<TextItem>()
    val polygons = mutableListOf<SolidPolygon>()
    val matteSources = layers.mapNotNull { it.optJSONObject("matte")?.optString("layerId") }.toSet()
    val order = layers.withIndex().sortedWith(compareBy({ it.value.optInt("zIndex", 0) }, { it.index }))
    for ((paint, entry) in order.withIndex()) {
        val (index, layer) = entry
        val id = layer.getString("id")
        if (layer.optString("type") == "shape" && id.startsWith("warm_flash_")) {
            val fill = layer.optJSONObject("fill")
            val colors = fill?.optJSONArray("colors")
            val opacity = layer.optJSONObject("tracks")?.optJSONArray("opacity")
            if (fill?.optString("kind") == "gradient" && colors?.length() == 3 &&
                opacity != null && opacity.length() > 0
            ) {
                warmFlashes += WarmFlash(
                    msToFrame(layer.getLong("startMs"), fps), msToFrame(layer.getLong("endMs"), fps),
                    (0 until colors.length()).map { argb(colors.getString(it)) },
                    fill.optDouble("angle", 180.0),
                    opacityKeys(opacity), paint,
                )
                continue
            }
        }
        if (layer.optString("type") == "shape" && id !in matteSources && !layer.has("matte") && !layer.has("slices")) {
            val fill = layer.optJSONObject("fill")
            val blend = layer.optString("blend", "normal")
            val tracks = layer.optJSONObject("tracks")?.keys()?.asSequence().orEmpty()
            if (fill?.optString("kind") == "solid" && layer.optJSONObject("clip")?.optString("shape") == "polygon" &&
                blend in setOf("normal", "screen") &&
                tracks.all { it in setOf("x", "y", "scale", "rotate", "anchorX", "anchorY", "opacity", "clipProgress") }
            ) {
                val blocks = blocksOf(layer)
                if ((blocks.clip?.points?.size ?: 0) >= 3) {
                    polygons += SolidPolygon(
                        msToFrame(layer.getLong("startMs"), fps), msToFrame(layer.getLong("endMs"), fps),
                        argb(fill.optString("color", "#FFFFFF")),
                        layer.optJSONObject("geometry")?.optJSONArray("keyframes")?.let(::boxKeys)
                            ?: listOf(BoxKey(0, Rect(0.0, 0.0, 1.0, 1.0), "linear")),
                        blocks, blend == "screen", paint,
                    )
                    continue
                }
            }
        }
        if (layer.optString("type") == "text") {
            val why = textNotDrawn(layer)
            when {
                id in matteSources -> if (why != null) notDrawn += "$id (text as a matte: $why)" // drawn as the matte only
                why == null -> texts += textItem(layer, paint, fps)
                else -> notDrawn += "$id ($why: stage 2)"
            }
            continue
        }
        if (layer.getString("type") != "video_region") {
            notDrawn += "$id (${layer.getString("type")}: stage 4)"
            continue
        }
        val source = layer.getJSONObject("slot").optJSONObject("source")
        if (source == null) {
            notDrawn += "$id (empty slot)"
            continue
        }
        // a cut-out is drawn when its matte is a folder of frames beside the original clip (ADR 0009)
        val matted = assets.getValue(source.getString("assetId"))
        val frames = matted.optJSONObject("matteFrames")
        val parent = matted.optJSONObject("derivedFrom")?.let { assets[it.optString("assetId")] }?.takeIf { frames != null }
        if (layer.has("cutout") && parent == null) {
            notDrawn += "$id (cut-out from an alpha video: Android's decoders drop VP9 alpha)"
            continue
        }
        // a matte from a text the phone draws; any other source (shape, video, a text it cannot draw) is listed
        val matteSource = layer.optJSONObject("matte")?.optString("layerId")?.let { m -> layers.firstOrNull { it.optString("id") == m } }
        val matte = matteSource?.takeIf { it.optString("type") == "text" && textNotDrawn(it) == null }?.let { textItem(it, paint, fps) }
        clipNotDrawn(layer, id in matteSources, drawnMatte = matte != null).forEach { notDrawn += "$id ($it: not drawn yet)" }
        val asset = parent ?: matted
        if (asset.optString("kind") == "image") {
            notDrawn += "$id (image: not drawn yet)"
            continue
        }
        if (asset.optBoolean("alpha")) notDrawn += "$id (transparent source, drawn opaque: not drawn yet)"
        val crop = source.optJSONObject("crop")?.let(::rectOf) ?: Rect(0.0, 0.0, 1.0, 1.0)
        val srcW = asset.getInt("width")
        val srcH = asset.getInt("height")
        val start = msToFrame(layer.getLong("startMs"), fps)
        val stabilization = source.optJSONObject("stabilize")?.let { s ->
            val keys = s.getJSONArray("keyframes")
            Stabilization(s.getDouble("zoom"), (0 until keys.length()).map { i ->
                val k = keys.getJSONObject(i)
                StabilizeKey(k.getLong("tMs"), k.getDouble("dx"), k.getDouble("dy"))
            })
        }
        // the colour clip starts whole frames before the matte asset's time 0 (`matteFrames.ts matteColour`)
        val offsetFrames = if (parent == null) 0 else msToFrame(matted.getJSONObject("derivedFrom").optLong("offsetMs", 0), fps)
        val clip = Clip(
            layerId = id, assetUri = asset.getString("uri"), assetWidth = srcW, assetHeight = srcH,
            inFrame = msToFrame(source.getLong("inMs"), fps) + offsetFrames, startFrame = start,
            endFrame = start + maxOf(1, msToFrame(layer.getLong("endMs"), fps) - start),
            box = boxKeys(layer.getJSONObject("geometry").getJSONArray("keyframes")), crop = crop,
            mask = layer.optJSONObject("mask")?.getJSONArray("keyframes")?.let(::boxKeys) ?: emptyList(), effects = layer.optJSONArray("effects") ?: JSONArray(), stabilization = stabilization,
            blocks = blocksOf(layer), turn = layer.getJSONObject("geometry").optInt("sourceTurn", 0), paint = paint,
            timeMap = layer.optJSONArray("timeMap")?.let(::trackKeys)?.takeIf(::playsForward),
            lastSourceFrame = maxOf(0, msToFrame(source.getLong("outMs"), fps) - msToFrame(source.getLong("inMs"), fps) - 1),
            matte = matte, matteInverse = layer.optJSONObject("matte")?.optString("mode") == "inverse",
            matteFrames = frames?.takeIf { parent != null }?.let {
                MatteFrames(matted.getString("uri"), it.getInt("count"), it.getDouble("fps"), msToFrame(source.getLong("inMs"), fps))
            },
        )
        clips += clip to index
    }
    val music = project.optJSONObject("music")?.optString("assetId")?.takeIf { it.isNotEmpty() }
        ?.let { assets[it] }?.let { Music(it.getString("uri"), project.getJSONObject("music").optLong("offsetMs", 0)) }
    val background = project.getJSONObject("background").optString("color", "#000000")
    val durationMs = meta.getLong("durationMs")
    return RenderPlan(width, height, fps, durationMs, msToFrame(durationMs, fps), argb(background), assignTracks(clips), music, notDrawn, warmFlashes, texts, polygons)
}
