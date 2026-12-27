package app.copycut.media

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import java.io.File
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONArray
import org.json.JSONObject

/** A Reel made on this phone: the saved video's uri and the template it was made from. */
data class Reel(val id: String, val uri: String, val templateId: String, val madeAt: Long, val shots: Int, val filled: Int)

/**
 * The Reels made on this phone, in the app's private storage only: `reels.json` (newest first)
 * and each one's project as `reels/<id>.json`. The videos themselves are in the user's gallery.
 */
class Reels(dir: File) {
    private val file = File(dir, "reels.json")
    private val projects = File(dir, "reels")
    private val mattes = File(dir, "mattes")

    fun load(): List<Reel> {
        if (!file.isFile) return emptyList()
        val arr = runCatching { JSONArray(file.readText()) }.getOrElse { return emptyList() }
        return (0 until arr.length()).map(arr::getJSONObject).map {
            Reel(it.getString("id"), it.getString("uri"), it.getString("templateId"), it.getLong("madeAt"), it.getInt("shots"), it.getInt("filled"))
        }
    }

    private fun save(reels: List<Reel>) {
        val arr = JSONArray()
        reels.forEach {
            arr.put(
                JSONObject().put("id", it.id).put("uri", it.uri).put("templateId", it.templateId)
                    .put("madeAt", it.madeAt).put("shots", it.shots).put("filled", it.filled),
            )
        }
        val tmp = File(file.path + ".tmp")
        tmp.writeText(arr.toString())
        check(tmp.renameTo(file)) { "cannot save" }
    }

    fun add(reel: Reel, project: JSONObject): List<Reel> {
        projects.mkdirs()
        File(projects, "${reel.id}.json").writeText(project.toString())
        return (listOf(reel) + load().filter { it.id != reel.id }).also(::save)
    }

    fun project(id: String): JSONObject? =
        runCatching { JSONObject(File(projects, "$id.json").readText()) }.getOrNull()

    /** Forgets the Reel here; the video stays in the gallery. */
    fun delete(id: String): List<Reel> {
        File(projects, "$id.json").delete()
        File(mattes, id).deleteRecursively() // its cut-out mattes
        return load().filter { it.id != id }.also(::save)
    }
}

class ReelsViewModel(app: Application) : AndroidViewModel(app) {
    private val store = Reels(app.filesDir)
    private val _reels = MutableStateFlow(store.load())
    val reels: StateFlow<List<Reel>> = _reels.asStateFlow()

    fun add(reel: Reel, project: JSONObject) {
        _reels.value = store.add(reel, project)
    }

    fun find(id: String): Reel? = _reels.value.firstOrNull { it.id == id }

    fun project(id: String): JSONObject? = store.project(id)

    fun delete(reel: Reel) {
        _reels.value = store.delete(reel.id)
    }
}
