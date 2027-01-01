package app.copycut.templates

import android.content.res.AssetManager
import org.json.JSONObject

/** Where the build puts the repo's `templates/` JSON files inside the app. */
private const val FOLDER = "templates"

/** The list entry of one template; null when [doc] is not a template. The API's `/v1/templates` rule. */
fun templateItem(id: String, doc: JSONObject): TemplateItem? {
    if (doc.optString("kind") != "template") return null
    val meta = doc.getJSONObject("meta")
    val layers = doc.getJSONArray("layers")
    val slots = (0 until layers.length()).map(layers::getJSONObject).count { it.optString("type") == "video_region" && !it.has("cutout") }
    val cutouts = (0 until layers.length()).map(layers::getJSONObject).count { it.has("cutout") }
    return TemplateItem(id, meta.getLong("durationMs"), meta.getInt("width"), meta.getInt("height"), slots, meta.optString("styleFamily"), cutouts, meta.optInt("fps", 30), posterFrames(doc))
}

/** The templates that ship inside the app, by name. No server is asked. */
fun bundledTemplates(assets: AssetManager): List<TemplateItem> =
    assets.list(FOLDER).orEmpty().filter { it.endsWith(".json") }.sorted().mapNotNull { name ->
        val doc = runCatching { JSONObject(assets.open("$FOLDER/$name").bufferedReader().use { it.readText() }) }.getOrNull()
        doc?.let { templateItem(name.removeSuffix(".json"), it) }
    }

/** The name a template goes by on screen: its style family in words ("city-red-editorial" → "City Red Editorial"). */
fun templateName(style: String, id: String): String =
    style.ifEmpty { id }.split('-', '_').filter { it.isNotEmpty() }
        .joinToString(" ") { if (it == "bg") "Background" else it.replaceFirstChar(Char::uppercase) }

// A layer's box at Reel time t: its mask when it has one (a strip is a mask on a wider picture), else its geometry.
private fun boxAt(layer: JSONObject, t: Long): List<Float>? {
    val keys = (layer.optJSONObject("mask") ?: layer.optJSONObject("geometry"))?.optJSONArray("keyframes") ?: return null
    if (keys.length() == 0) return null
    val local = t - layer.getLong("startMs")
    val key = (0 until keys.length()).map(keys::getJSONObject).let { all -> all.lastOrNull { it.getLong("tMs") <= local } ?: all.first() }
    return listOf("x", "y", "w", "h").map { (Math.round(key.getDouble(it) * 100) / 100.0).toFloat() }
}

/**
 * The frames on screen at the template's busiest moment (the first moment with the most separate
 * boxes), as shares of the picture: what a poster draws to show the layout. One whole-picture
 * frame, or none, means the template shows one clip at a time.
 */
fun posterFrames(doc: JSONObject): List<FloatArray> {
    val layers = doc.getJSONArray("layers")
    val shots = (0 until layers.length()).map(layers::getJSONObject).filter { it.optString("type") == "video_region" && !it.has("cutout") }
    var best = emptyList<List<Float>>()
    var t = 0L
    val end = doc.getJSONObject("meta").getLong("durationMs")
    while (t < end) {
        val boxes = shots.filter { it.getLong("startMs") <= t && t < it.getLong("endMs") }.mapNotNull { boxAt(it, t) }
            .filter { it[2] * it[3] > 0.005f }.distinct()
        if (boxes.size > best.size) best = boxes
        t += 200
    }
    return best.sortedByDescending { it[2] * it[3] }.take(12).map { it.toFloatArray() }
}
