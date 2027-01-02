package app.copycut.templates

import android.content.Context
import android.net.Uri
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
suspend fun renderOnPhone(app: Context, project: JSONObject, templateId: String, out: File, shortSide: Int? = null, compatible: Boolean = false, onFrame: (Long, Long) -> Unit = { _, _ -> }) {
    val assets = project.getJSONArray("assets")
    val musicId = project.optJSONObject("music")?.optString("assetId").orEmpty()
    val musicUri = (0 until assets.length()).map(assets::getJSONObject).firstOrNull { it.getString("id") == musicId }?.getString("uri")
    suspend fun draw(music: Uri?) {
        var plan = planFor(project)
        if (shortSide != null) {
            val size = exportSize(plan.width, plan.height, shortSide)
            plan = plan.copy(width = size.width, height = size.height)
        }
        // cut-out mattes are folders under the app's files, named in the project from there
        FrameRenderer(app, compatible, onFrame).render(plan, app.filesDir, out) { uri -> if (uri == musicUri && music != null) music else Uri.parse(uri) }
    }
    when (musicUri) {
        null -> draw(null)
        TEMPLATE_MUSIC -> {
            val music = File(app.cacheDir, "music-${UUID.randomUUID()}")
            try {
                app.assets.open("music/$templateId.m4a").use { input -> music.outputStream().use(input::copyTo) }
                draw(Uri.fromFile(music))
            } finally {
                music.delete()
            }
        }
        else -> {
            val end = project.getJSONObject("meta").getLong("durationMs") + project.getJSONObject("music").optLong("offsetMs")
            withAudio(app, Uri.parse(musicUri), end) { draw(it) }
        }
    }
}
