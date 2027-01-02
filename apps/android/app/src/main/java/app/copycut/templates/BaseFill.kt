package app.copycut.templates

import org.json.JSONArray
import org.json.JSONObject

/** One of the user's videos, as the fill needs it. [uri] becomes the asset's uri. */
data class OwnClip(val uri: String, val durationMs: Long, val width: Int, val height: Int, val fps: Double)

/** A template filled with the user's clips, and how many of its shots got one. */
data class Filled(val project: JSONObject, val shots: Int, val filled: Int)

/**
 * The base fill (owner, 2026-12-27: a base version on the phone first, then better): every shot
 * takes ONE continuous stretch of ONE clip, the clips in turn, each clip read on from where its
 * last shot ended. It does not look at the pictures: which clip suits which shot is the
 * matcher's work (`engine/footage`), not on the phone yet. Shots the template takes from one
 * clip (`sameClipAs`) stay on one clip. A shot longer than every clip is left empty, never
 * filled from two clips. Cut-outs are left empty: they need mattes.
 */
fun baseFill(template: JSONObject, clips: List<OwnClip>, id: String): Filled {
    val project = projectWith(template, clips, id)
    val shots = shotsOf(project)
    val next = LongArray(clips.size) // where each clip is read on from
    val clipOf = HashMap<String, Int>() // slot id → its clip, for the shots linked to it
    var turn = 0
    var filled = 0
    for (shot in shots) {
        val slot = shot.getJSONObject("slot")
        val length = shot.getLong("endMs") - shot.getLong("startMs")
        val linked = clipOf[slot.optString("sameClipAs")]
        val order = listOfNotNull(linked) + clips.indices.map { (turn + it) % clips.size }
        val pick = order.firstOrNull { clips[it].durationMs >= length } ?: continue
        val start = if (next[pick] + length <= clips[pick].durationMs) next[pick] else 0L
        next[pick] = start + length
        slot.put("source", JSONObject().put("assetId", "clip_${pick + 1}").put("inMs", start).put("outMs", start + length))
        clipOf[slot.getString("slotId")] = pick
        if (pick != linked) turn = (pick + 1) % clips.size
        filled++
    }
    return Filled(project, shots.size, filled)
}

/** A copy of [template] as a project whose assets are the user's clips (`clip_1`, ...), every shot still empty. */
internal fun projectWith(template: JSONObject, clips: List<OwnClip>, id: String): JSONObject {
    val project = JSONObject(template.toString()).put("kind", "project").put("id", id)
    val assets = JSONArray()
    clips.forEachIndexed { i, c ->
        assets.put(
            JSONObject().put("id", "clip_${i + 1}").put("kind", "video").put("uri", c.uri).put("durationMs", c.durationMs)
                .put("width", c.width).put("height", c.height).put("fps", c.fps),
        )
    }
    return project.put("assets", assets)
}

/** The footage shots in the order they come on screen; cut-outs are not among them. */
internal fun shotsOf(project: JSONObject): List<JSONObject> {
    val layers = project.getJSONArray("layers")
    return (0 until layers.length()).map(layers::getJSONObject)
        .filter { it.optString("type") == "video_region" && !it.has("cutout") }
        .sortedBy { it.getLong("startMs") }
}

/** The user's own music under the Reel: its sound is copied as it is, from its start. */
fun withMusic(project: JSONObject, uri: String, durationMs: Long): JSONObject {
    project.getJSONArray("assets").put(JSONObject().put("id", "music").put("kind", "audio").put("uri", uri).put("durationMs", durationMs))
    val music = project.optJSONObject("music") ?: JSONObject().also { project.put("music", it) }
    if (excerpt(uri) != null) music.remove("offsetMs")
    music.put("assetId", "music")
    return project
}
