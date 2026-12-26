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
    return TemplateItem(id, meta.getLong("durationMs"), meta.getInt("width"), meta.getInt("height"), slots)
}

/** The templates that ship inside the app, by name. No server is asked. */
fun bundledTemplates(assets: AssetManager): List<TemplateItem> =
    assets.list(FOLDER).orEmpty().filter { it.endsWith(".json") }.sorted().mapNotNull { name ->
        val doc = runCatching { JSONObject(assets.open("$FOLDER/$name").bufferedReader().use { it.readText() }) }.getOrNull()
        doc?.let { templateItem(name.removeSuffix(".json"), it) }
    }
