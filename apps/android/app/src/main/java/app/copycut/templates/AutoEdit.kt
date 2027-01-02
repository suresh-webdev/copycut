package app.copycut.templates

import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.min

internal val autoEdit = TemplateItem("auto-edit", 15000, 1080, 1920, 0, "auto-edit")

/** Farthest-first selection on cached colour histograms or vision embeddings.
 * Keep the gallery order after sampling so the finished sequence follows the trip. */
internal fun variedPicks(samples: List<List<FloatArray>>, limit: Int = 8): List<Int> {
    val vectors = samples.map { it.firstOrNull() }
    val candidates = vectors.indices.filter { vectors[it]?.isNotEmpty() == true }.toMutableList()
    val nearest = DoubleArray(samples.size) { Double.POSITIVE_INFINITY }
    val result = mutableListOf<Int>()
    while (result.size < limit && candidates.isNotEmpty()) {
        val next = candidates.maxBy { nearest[it] }
        candidates.remove(next)
        result.add(next)
        val a = vectors[next]!!
        for (i in candidates) {
            val b = vectors[i]!!
            var distance = 0.0
            if (a.size == b.size) for (j in a.indices) {
                val delta = (a[j] - b[j]).toDouble()
                distance += delta * delta
            }
            nearest[i] = min(nearest[i], distance)
        }
    }
    return result.sorted()
}

/** One highlight per input, with longer opening and closing shots.
 * Reserve a share of the remaining time for every later shot. Never loop short media. */
internal fun autoProject(inputs: List<OwnClip>, photos: Set<String>, id: String, direction: Direction = Direction()): JSONObject {
    val target = direction.targetMs.coerceIn(1L, 30000L)
    val clips = inputs.filter { it.durationMs >= 100 }.take((target / 350).toInt().coerceIn(1, 15))
    require(clips.isNotEmpty()) { "No usable clips" }
    val weights = clips.indices.map {
        val pacing = if (it == 0 || it == clips.lastIndex) 3 else if (it % 2 == 0) 2 else 1
        val base = if (direction.cinematic) (pacing(it, clips.size, 0) * 1100).toInt() else pacing * 600
        base + (direction.rhythm.getOrNull(it) ?: 0)
    }
    // Reserve enough time on earlier shots when later sources cannot fill the selection.
    val capacities = clips.map { clip ->
        minOf(clip.durationMs, when {
            clip.uri in photos -> 2000L
            clips.size <= 3 -> 5000L
            else -> 3000L
        })
    }
    var available = capacities.sum()
    var remaining = weights.sum()
    var time = 0L
    val layers = JSONArray()
    clips.forEachIndexed { i, clip ->
        val budget = ((target - time) * weights[i] / remaining).coerceAtLeast(350L)
        remaining -= weights[i]
        available -= capacities[i]
        val limit = minOf(capacities[i], target - time - (clips.lastIndex - i) * 350)
        val length = timedLength(time, budget, limit, if (i == clips.lastIndex) emptyList() else direction.accents)
            .coerceAtLeast(minOf(limit, target - time - available))
        val key = "shot_$i"
        val frame = JSONObject().put("tMs", 0).put("x", 0).put("y", 0).put("w", 1).put("h", 1).put("ease", "hold")
        val keys = JSONArray().put(frame)
        if (direction.cinematic && clip.uri in photos) {
            frame.put("ease", "linear")
            keys.put(JSONObject(frame.toString()).put("tMs", length).put("x", -0.04).put("y", -0.04).put("w", 1.08).put("h", 1.08))
        }
        layers.put(JSONObject().put("id", key).put("type", "video_region").put("zIndex", 0)
            .put("startMs", time).put("endMs", time + length)
            .put("geometry", JSONObject().put("fit", "cover").put("keyframes", keys))
            .put("slot", JSONObject().put("slotId", key).put("source", JSONObject.NULL)))
        time += length
    }
    val meta = JSONObject().put("title", "Auto Edit").put("durationMs", time).put("fps", autoEdit.fps)
        .put("width", autoEdit.width).put("height", autoEdit.height).put("styleFamily", autoEdit.style)
    val doc = JSONObject().put("schemaVersion", "1.1").put("id", "generated").put("kind", "template").put("meta", meta).put("layers", layers)
        .put("background", JSONObject().put("type", "solid").put("color", "#000000"))
        .put("provenance", JSONObject().put("createdBy", "auto_style"))
    val project = projectWith(doc, clips, id)
    shotsOf(project).forEachIndexed { i, shot ->
        val clip = clips[i]
        val length = shot.getLong("endMs") - shot.getLong("startMs")
        val start = if (clip.uri in photos) 0L else
            ((direction.highlights[clip.uri] ?: (clip.durationMs / 2)) - length / 2).coerceIn(0, clip.durationMs - length)
        val source = JSONObject().put("assetId", "clip_${i + 1}").put("inMs", start).put("outMs", start + length)
        shot.getJSONObject("slot").put("source", source)
    }
    if (direction.cinematic) addReveal(project)
    return finishEdit(project, direction)
}
