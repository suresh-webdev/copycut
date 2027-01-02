package app.copycut.templates

import android.content.Context
import android.net.Uri
import app.copycut.editor.applyOperation
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs

internal data class Direction(
    val cinematic: Boolean = false,
    val highlights: Map<String, Long> = emptyMap(),
    val accents: List<Long> = emptyList(),
    val rhythm: List<Int> = emptyList(),
    val targetMs: Long = autoEdit.durationMs,
)

// Only aggregate shot lengths. No reference media, captions or source projects leave the phone.
internal fun referenceRhythm(context: Context, count: Int): List<Int> {
    if (count == 0) return emptyList()
    val bins = List(count) { mutableListOf<Int>() }
    for (name in context.assets.list("templates").orEmpty().filter { it.endsWith(".json") }) {
        val doc = context.assets.open("templates/$name").bufferedReader().use { JSONObject(it.readText()) }
        val shots = shotsOf(doc)
        shots.forEachIndexed { i, shot ->
            val duration = shot.getInt("endMs") - shot.getInt("startMs")
            if (duration in 300..5000) bins[i * count / shots.size] += duration
        }
    }
    return bins.map { if (it.isEmpty()) 1200 else it.sorted()[it.size / 2].coerceIn(600, 2400) }
}

internal fun timedLength(time: Long, target: Long, limit: Long, accents: List<Long>): Long {
    val nominal = minOf(target, limit)
    val tolerance = minOf(nominal / 3, 350L)
    return accents.asSequence().map { it - time }
        .filter { it in 350..limit && abs(it - nominal) <= tolerance }
        .minByOrNull { abs(it - nominal) } ?: nominal
}

internal fun finishEdit(project: JSONObject, direction: Direction): JSONObject {
    val shots = shotsOf(project).filterNot { it.getString("id") == "lower_panel" }
    val duration = project.getJSONObject("meta").getLong("durationMs")
    val beats = direction.accents.filter { it in 1 until duration }
    if (beats.isNotEmpty()) project.put("music", JSONObject().put("beatsMs", JSONArray(beats)))
    if (!direction.cinematic) return project
    var result = applyOperation(project, JSONObject().put("op", "set_color_strength").put("layerId", "all").put("strength", 0.38))
    fun fade(index: Int, side: String, ms: Long) {
        val layer = shots[index]
        val length = layer.getLong("endMs") - layer.getLong("startMs")
        if (length < 350) return
        result = applyOperation(result, JSONObject().put("op", "set_transition").put("layerId", layer.getString("id"))
            .put("side", side).put("transition", JSONObject().put("type", "fade").put("durationMs", minOf(ms, length / 3))))
    }
    fade(0, "in", 310)
    fade(shots.lastIndex, "out", 450)
    // Keep accented cuts crisp. Dip once at the closing section if the soundtrack is quiet.
    if (shots.size >= 5 && beats.none { abs(it - shots.last().getLong("startMs")) < 150 }) {
        fade(shots.lastIndex - 1, "out", 160)
        fade(shots.lastIndex, "in", 160)
    }
    return result
}

internal suspend fun direct(context: Context, clips: List<OwnClip>, photos: Set<String>, id: String,
    state: TemplatesState, progress: (String) -> Unit): JSONObject {
    progress("Planning cuts…")
    val target = excerpt(state.music)?.length ?: autoEdit.durationMs
    val accents = state.music?.let { music ->
        progress("Analysing music…")
        withAudio(context, Uri.parse(music), target) { uri ->
            runCatching { musicAccents(context, uri) }.getOrNull()
        }
    }.orEmpty()
    val rhythm = if (state.cinematic) referenceRhythm(context, clips.size) else emptyList()
    if (state.mac && state.cinematic) {
        try {
            return macProject(context, clips, photos, id, accents, rhythm, target, progress)
        } catch (e: Exception) {
            throw IllegalStateException("director unavailable", e)
        }
    }
    val videos = clips.filterNot { it.uri in photos }
    val frames = inspectMedia(context, videos.map { Uri.parse(it.uri) }, true) {
        progress("Finding clear moments · $it of ${videos.size}")
    }
    val highlights = videos.indices.mapNotNull { i -> frames[i]?.let { videos[i].uri to it.at } }.toMap()
    return autoProject(clips, photos, id, Direction(state.cinematic, highlights, accents, rhythm, target))
}
