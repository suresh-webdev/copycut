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
 * Text, cut-outs, shape layers and block tracks are listed in [RenderPlan.notDrawn], never
 * silently dropped.
 */

/** A rectangle in output-relative units (0-1, y down). */
data class Rect(val x: Double, val y: Double, val w: Double, val h: Double)

/** One mask keyframe: the visible window at [tMs] (layer time), easing toward the next. */
data class MaskKey(val tMs: Long, val rect: Rect, val ease: String)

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
    val box: Rect,
    /** The part of the source shown: [placeCropped] cover-fit of the source crop into the box. */
    val window: Rect,
    val mask: List<MaskKey>,
    val effects: JSONArray,
)

data class Music(val uri: String, val offsetMs: Long)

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

/** The source time a clip shows on Reel [frame]: it plays its asset straight on from [Clip.inFrame]. */
fun sourceUs(clip: Clip, frame: Long, fps: Int): Long = frameUs(clip.inFrame + frame - clip.startFrame, fps)

/**
 * Nearest-frame rule: a decoded frame starting at [ptsUs] may stand for [targetUs] when it starts
 * less than half a source frame after it (an exact tie goes to the earlier frame). The decoder
 * shows the LAST such frame.
 */
fun isDue(ptsUs: Long, targetUs: Long, sourceFrameUs: Long): Boolean = 2 * (ptsUs - targetUs) < sourceFrameUs

/** The clip's mask on Reel [frame] in its box's own units (0-1, y down); the whole box without one. */
fun maskInBox(clip: Clip, frame: Long, fps: Int): Rect {
    if (clip.mask.isEmpty()) return Rect(0.0, 0.0, 1.0, 1.0)
    val m = maskAt(clip.mask, (frame - clip.startFrame) * 1000.0 / fps) // layer time, as Sequence
    val b = clip.box
    return Rect((m.x - b.x) / b.w, (m.y - b.y) / b.h, m.w / b.w, m.h / b.h)
}

/** `geometry.ts applyEase`: the ease on keyframe k governs the segment k → k+1. */
fun applyEase(ease: String, t: Double): Double = when (ease) {
    "easeIn" -> t * t * t
    "easeOut" -> 1 - Math.pow(1 - t, 3.0)
    "easeInOut" -> if (t < 0.5) 4 * t * t * t else 1 - Math.pow(-2 * t + 2, 3.0) / 2
    "hold" -> 0.0
    else -> t
}

/** `geometry.ts boxAt` for masks: the window at [tMs] (layer time), clamped at both ends. */
fun maskAt(keys: List<MaskKey>, tMs: Double): Rect {
    if (tMs <= keys.first().tMs) return keys.first().rect
    for (i in 0 until keys.size - 1) {
        val a = keys[i]
        val b = keys[i + 1]
        if (tMs < b.tMs) {
            val p = applyEase(a.ease, (tMs - a.tMs) / (b.tMs - a.tMs))
            fun lerp(u: Double, v: Double) = u + (v - u) * p
            return Rect(lerp(a.rect.x, b.rect.x), lerp(a.rect.y, b.rect.y), lerp(a.rect.w, b.rect.w), lerp(a.rect.h, b.rect.h))
        }
    }
    return keys.last().rect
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

private fun rectOf(o: JSONObject) = Rect(o.getDouble("x"), o.getDouble("y"), o.getDouble("w"), o.getDouble("h"))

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
    val order = layers.withIndex().sortedWith(compareBy({ it.value.optInt("zIndex", 0) }, { it.index }))
    for ((index, layer) in order) {
        val id = layer.getString("id")
        if (layer.getString("type") != "video_region") {
            notDrawn += "$id (${layer.getString("type")}: stage 4)"
            continue
        }
        if (layer.has("cutout")) {
            notDrawn += "$id (cut-out: stage 3)"
            continue
        }
        val source = layer.getJSONObject("slot").optJSONObject("source")
        if (source == null) {
            notDrawn += "$id (empty slot)"
            continue
        }
        if (layer.optJSONObject("tracks")?.length() ?: 0 > 0) notDrawn += "$id (block tracks: stage 2)"
        val asset = assets.getValue(source.getString("assetId"))
        val keys = layer.getJSONObject("geometry").getJSONArray("keyframes")
        if (keys.length() > 1) notDrawn += "$id (animated box: first keyframe used, stage 2)"
        val box = rectOf(keys.getJSONObject(0))
        val crop = source.optJSONObject("crop")?.let(::rectOf) ?: Rect(0.0, 0.0, 1.0, 1.0)
        val srcW = asset.getInt("width")
        val srcH = asset.getInt("height")
        val mask = layer.optJSONObject("mask")?.getJSONArray("keyframes")?.let { m ->
            (0 until m.length()).map { i ->
                val k = m.getJSONObject(i)
                MaskKey(k.getLong("tMs"), rectOf(k), k.optString("ease", "linear"))
            }
        } ?: emptyList()
        val start = msToFrame(layer.getLong("startMs"), fps)
        val clip = Clip(
            layerId = id, assetUri = asset.getString("uri"), assetWidth = srcW, assetHeight = srcH,
            inFrame = msToFrame(source.getLong("inMs"), fps), startFrame = start,
            endFrame = start + maxOf(1, msToFrame(layer.getLong("endMs"), fps) - start), box = box,
            window = coverWindow(box.w * width, box.h * height, srcW, srcH, crop),
            mask = mask, effects = layer.optJSONArray("effects") ?: JSONArray(),
        )
        clips += clip to index
    }
    val music = project.optJSONObject("music")?.optString("assetId")?.takeIf { it.isNotEmpty() }
        ?.let { assets[it] }?.let { Music(it.getString("uri"), project.getJSONObject("music").optLong("offsetMs", 0)) }
    val background = project.getJSONObject("background").optString("color", "#000000")
    val durationMs = meta.getLong("durationMs")
    return RenderPlan(width, height, fps, durationMs, msToFrame(durationMs, fps), argb(background), assignTracks(clips), music, notDrawn)
}
