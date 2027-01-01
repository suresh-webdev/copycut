package app.copycut.templates

import android.content.Context
import android.net.Uri
import app.copycut.media.makeProxy
import app.copycut.render.FrameRenderer
import app.copycut.render.planFor
import java.io.File
import java.util.UUID
import org.json.JSONObject

/** The music asset's uri in a project made with the template's own sound (`assets/music/<id>.m4a`). */
const val TEMPLATE_MUSIC = "template-music"

/** A preview is drawn this many pixels on its short side: a quarter of the pixels, so it is ready sooner. */
const val PREVIEW_SHORT_SIDE = 540

/**
 * Draws a project made on this phone into [out]: each clip is read where it is, by its content
 * uri; the music from a private copy (a picked document is not always a plain file, an asset
 * never is), deleted afterwards. With [shortSide] the picture is drawn smaller (same layout:
 * every place in a project is a share of the frame).
 */
suspend fun renderOnPhone(app: Context, project: JSONObject, templateId: String, out: File, shortSide: Int? = null) {
    val assets = project.getJSONArray("assets")
    val musicId = project.optJSONObject("music")?.optString("assetId").orEmpty()
    val musicUri = (0 until assets.length()).map(assets::getJSONObject).firstOrNull { it.getString("id") == musicId }?.getString("uri")
    val music = File(app.cacheDir, "music-${UUID.randomUUID()}")
    try {
        if (musicUri != null) {
            val source = if (musicUri == TEMPLATE_MUSIC) app.assets.open("music/$templateId.m4a") else app.contentResolver.openInputStream(Uri.parse(musicUri))!!
            source.use { input -> music.outputStream().use(input::copyTo) }
        }
        var plan = planFor(project)
        if (shortSide != null && shortSide < minOf(plan.width, plan.height)) {
            val scale = shortSide.toDouble() / minOf(plan.width, plan.height)
            fun even(v: Int) = Math.round(v * scale / 2).toInt() * 2 // encoders want even sides
            plan = plan.copy(width = even(plan.width), height = even(plan.height))
        }
        // cut-out mattes are folders under the app's files, named in the project from there
        FrameRenderer(app).render(plan, app.filesDir, out) { uri -> if (uri == musicUri) Uri.fromFile(music) else Uri.parse(uri) }
    } finally {
        music.delete()
    }
}

// Retry with temporary H.264 sources. Keep the original project URIs for future edits.
suspend fun renderCompatible(app: Context, project: JSONObject, templateId: String, out: File) {
    val copy = JSONObject(project.toString())
    val used = shotsOf(copy).mapNotNull { it.getJSONObject("slot").optJSONObject("source")?.optString("assetId") }.toSet()
    val dir = File(app.cacheDir, "retry-${UUID.randomUUID()}").apply { mkdirs() }
    try {
        val assets = copy.getJSONArray("assets")
        for (i in 0 until assets.length()) {
            val asset = assets.getJSONObject(i)
            if (asset.getString("id") !in used) continue
            val file = File(dir, "$i.mp4")
            makeProxy(app, Uri.parse(asset.getString("uri")), file)
            asset.put("uri", Uri.fromFile(file).toString())
        }
        renderOnPhone(app, copy, templateId, out, PREVIEW_SHORT_SIDE)
    } finally {
        dir.deleteRecursively()
    }
}
