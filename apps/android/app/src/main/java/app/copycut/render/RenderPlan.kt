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

/** One clip on a track. Times in ms of the Reel; [inMs]..[outMs] in its asset. */
data class Clip(
    val layerId: String,
    val assetUri: String,
    val assetWidth: Int,
    val assetHeight: Int,
    val inMs: Long,
    val outMs: Long,
    val startMs: Long,
    val endMs: Long,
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
    val background: Int, // ARGB
    /** Paint order bottom to top; clips on one track never overlap in time. */
    val tracks: List<List<Clip>>,
    val music: Music?,
    val notDrawn: List<String>,
)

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
        val below = placed.filter { (c, _) -> c.startMs < clip.endMs && clip.startMs < c.endMs }
            .maxOfOrNull { it.second } ?: -1
        var t = below + 1
        while (t < tracks.size && tracks[t].any { it.startMs < clip.endMs && clip.startMs < it.endMs }) t++
        if (t == tracks.size) tracks.add(mutableListOf())
        tracks[t].add(clip)
        placed.add(clip to t)
    }
    return tracks.map { track -> track.sortedBy { it.startMs } }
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
        val clip = Clip(
            layerId = id, assetUri = asset.getString("uri"), assetWidth = srcW, assetHeight = srcH,
            inMs = source.getLong("inMs"), outMs = source.getLong("outMs"),
            startMs = layer.getLong("startMs"), endMs = layer.getLong("endMs"), box = box,
            window = coverWindow(box.w * width, box.h * height, srcW, srcH, crop),
            mask = mask, effects = layer.optJSONArray("effects") ?: JSONArray(),
        )
        clips += clip to index
    }
    val music = project.optJSONObject("music")?.optString("assetId")?.takeIf { it.isNotEmpty() }
        ?.let { assets[it] }?.let { Music(it.getString("uri"), project.getJSONObject("music").optLong("offsetMs", 0)) }
    val background = project.getJSONObject("background").optString("color", "#000000")
    return RenderPlan(width, height, fps, meta.getLong("durationMs"), argb(background), assignTracks(clips), music, notDrawn)
}
