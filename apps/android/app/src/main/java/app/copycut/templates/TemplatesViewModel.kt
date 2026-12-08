package app.copycut.templates

import android.app.Application
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import app.copycut.media.Entry
import app.copycut.media.Library
import app.copycut.media.Status
import app.copycut.media.buildBundle
import app.copycut.media.clipFacts
import java.io.File
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class TemplateItem(val id: String, val durationMs: Long, val width: Int, val height: Int, val slots: Int)

data class TemplatesState(
    val templates: List<TemplateItem> = emptyList(),
    val loading: Boolean = true,
    val making: String? = null, // template id being made
    val error: String? = null,
    val fit: TemplateFit? = null, // the last template the videos did not fit well enough
)

/**
 * Pick a template and make the Reel from the user's analysed videos (ADR 0005): only the clips'
 * facts and profiles go to the server, which fills the template and keeps the project JSON; the
 * job's files are deleted when the project is collected (or on DELETE / after an hour).
 */
class TemplatesViewModel(
    app: Application,
    private val api: ApiClient,
    private val videos: StateFlow<List<Entry>>,
    private val onUsed: (Set<String>) -> Unit,
) : AndroidViewModel(app) {
    private val _state = MutableStateFlow(TemplatesState())
    val state: StateFlow<TemplatesState> = _state.asStateFlow()

    init {
        refresh()
    }

    fun refresh() {
        viewModelScope.launch {
            try {
                val arr = api.templates()
                val items = (0 until arr.length()).map { i ->
                    val o = arr.getJSONObject(i)
                    TemplateItem(o.getString("id"), o.getLong("durationMs"), o.getInt("width"), o.getInt("height"), o.getInt("slots"))
                }
                _state.update { it.copy(templates = items, loading = false, error = null) }
            } catch (e: ApiException) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    /** Make the Reel; [onDone] gets the new project's id. */
    fun make(template: TemplateItem, onDone: (String) -> Unit) {
        if (_state.value.making != null) return
        val ready = videos.value.filter { it.status == Status.Ready && it.profileKey != null }
        if (ready.isEmpty()) {
            _state.update { it.copy(error = "Add a few videos in My videos first and wait until they are Ready.") }
            return
        }
        _state.update { it.copy(making = template.id, error = null, fit = null) }
        viewModelScope.launch {
            val app = getApplication<Application>()
            val bundle = File(app.cacheDir, "match.zip")
            var jobId: String? = null
            try {
                withContext(Dispatchers.IO) {
                    val facts = ready.map { clipFacts(app, Uri.parse(it.uri), it.profileKey!!) }
                    buildBundle(facts, Library(app.filesDir).profiles, bundle)
                }
                val job = api.createMatch(template.id)
                val id = job.getString("jobId")
                jobId = id
                api.upload(job.getJSONObject("upload").getString("url"), bundle, "application/zip")
                bundle.delete()
                while (true) {
                    val s = api.matchState(id)
                    when (s.optString("status")) {
                        "done" -> {
                            jobId = null // the server already deleted the job's files
                            onUsed(ready.mapNotNull { it.profileKey }.toSet())
                            onDone(s.getString("projectId"))
                            return@launch
                        }
                        "unsuitable" -> {
                            // no project was made, so there is nothing to preview or export
                            jobId = null
                            _state.update { it.copy(fit = parseFit(template.id, s.getJSONObject("fit"))) }
                            return@launch
                        }
                        "failed" -> error("match failed")
                    }
                    delay(POLL_MS)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(error = (e as? ApiException)?.message ?: "Could not make the Reel. Try again.") }
            } finally {
                bundle.delete()
                jobId?.let { runCatching { api.deleteMatch(it) } }
                _state.update { it.copy(making = null) }
            }
        }
    }

    fun dismissFit() = _state.update { it.copy(fit = null) }

    companion object {
        private const val POLL_MS = 1_500L
    }
}
