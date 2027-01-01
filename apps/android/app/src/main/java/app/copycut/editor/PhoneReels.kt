package app.copycut.editor

import java.io.File
import org.json.JSONObject

/** A Reel made on this phone, edited on this phone: nothing here reaches a server. */
interface PhoneReels {
    /** The Reel's project and the video last saved for it, or null when it is no longer kept. */
    fun open(reelId: String): Pair<JSONObject, String>?

    /** Keep the edited project (the saved video stays as it was until the next export). */
    fun save(reelId: String, project: JSONObject)

    /** Draw a small preview of [project] into [out]. */
    suspend fun preview(reelId: String, project: JSONObject, out: File)

    /** Render at the chosen short side and report the saved file size. */
    suspend fun export(reelId: String, project: JSONObject, side: Int, progress: (String) -> Unit): String

    /** [project] with the cut-outs an edit emptied made again from the new footage, where the phone can. */
    suspend fun recut(reelId: String, project: JSONObject): JSONObject

    /** Whether the Reel's template has its own music in this app. */
    fun templateMusic(reelId: String): Boolean

    /** Whether the sound of the file at [uri] can be laid under a Reel as it is (AAC). */
    fun usableMusic(uri: String): Boolean
}
