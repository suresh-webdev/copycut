package app.copycut.templates

import android.app.Application
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.copycut.BuildConfig
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import app.copycut.media.Entry
import app.copycut.media.Library
import app.copycut.media.Reel
import app.copycut.media.Status
import app.copycut.media.buildBundle
import app.copycut.media.clipFacts
import app.copycut.media.saveToMovies
import app.copycut.render.FrameRenderer
import app.copycut.render.planFor
import java.io.File
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

data class TemplateItem(val id: String, val durationMs: Long, val width: Int, val height: Int, val slots: Int)

/** A Reel made and saved on this phone: where it is, and how many of the template's shots got a clip. */
data class Made(val uri: String, val templateId: String, val shots: Int, val filled: Int)

data class TemplatesState(
    val templates: List<TemplateItem> = emptyList(),
    val loading: Boolean = true,
    val making: String? = null, // template id being made
    val error: String? = null,
    val fit: TemplateFit? = null, // the last template the videos did not fit well enough
    val made: Made? = null, // the last Reel made on this phone
    val music: String? = null, // the user's own music file (or a video with the song), for Reels made on this phone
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
    private val onMade: (Reel, JSONObject) -> Unit,
) : AndroidViewModel(app) {
    private val _state = MutableStateFlow(TemplatesState())
    val state: StateFlow<TemplatesState> = _state.asStateFlow()

    init {
        refresh()
    }

    /** The list comes from the app itself, so it shows without a connection. */
    fun refresh() {
        viewModelScope.launch {
            val items = withContext(Dispatchers.IO) { bundledTemplates(getApplication<Application>().assets) }
            _state.update { it.copy(templates = items, loading = false, error = null) }
        }
    }

    /** Make the Reel; [onDone] gets the new project's id. */
    fun make(template: TemplateItem, onDone: (String) -> Unit) {
        if (_state.value.making != null) return
        if (BuildConfig.ON_PHONE) {
            makeOnPhone(template)
            return
        }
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

    fun dismissMade() = _state.update { it.copy(made = null) }

    /** The sound is copied into the Reel as it is, so it must already be AAC (an M4A file, or most videos). */
    fun setMusic(uri: Uri?) {
        if (uri == null) {
            _state.update { it.copy(music = null) }
            return
        }
        val app = getApplication<Application>()
        val aac = runCatching {
            val extractor = MediaExtractor()
            try {
                extractor.setDataSource(app, uri, null)
                (0 until extractor.trackCount).any { extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME) == MediaFormat.MIMETYPE_AUDIO_AAC }
            } finally {
                extractor.release()
            }
        }.getOrDefault(false)
        _state.update {
            if (aac) it.copy(music = uri.toString(), error = null)
            else it.copy(error = "This file's sound cannot be used yet. Choose an M4A (AAC) file, or a video that has the song.")
        }
    }

    /**
     * The base version, all on this phone: the picked videos fill the template ([baseFill]), the
     * phone renderer draws it and the result is saved to the gallery. Nothing is sent anywhere.
     */
    private fun makeOnPhone(template: TemplateItem) {
        val picked = videos.value
        if (picked.isEmpty()) {
            _state.update { it.copy(error = "Add a few videos in My videos first.") }
            return
        }
        _state.update { it.copy(making = template.id, error = null, fit = null, made = null) }
        viewModelScope.launch {
            val app = getApplication<Application>()
            val out = File(app.cacheDir, "reel.mp4")
            val music = File(app.cacheDir, "music")
            val opened = HashMap<String, ParcelFileDescriptor>()
            try {
                val made = withContext(Dispatchers.IO) {
                    val clips = picked.mapNotNull { e ->
                        runCatching { clipFacts(app, Uri.parse(e.uri), e.uri) }.getOrNull()
                            ?.let { OwnClip(e.uri, it.durationMs, it.width, it.height, it.fps) }
                    }
                    check(clips.isNotEmpty()) { "no readable video" }
                    val doc = JSONObject(app.assets.open("templates/${template.id}.json").bufferedReader().use { it.readText() })
                    val fill = baseFill(doc, clips, "proj_${UUID.randomUUID()}")
                    check(fill.filled > 0) { "videos too short" }
                    val chosen = _state.value.music
                    if (chosen != null) {
                        // a picked document is not always a plain file underneath: the renderer gets a private copy
                        app.contentResolver.openInputStream(Uri.parse(chosen))!!.use { input -> music.outputStream().use(input::copyTo) }
                        withMusic(fill.project, chosen, fill.project.getJSONObject("meta").getLong("durationMs"))
                    }
                    // the renderer reads files; a picked video is reached through its open descriptor
                    FrameRenderer(app).render(planFor(fill.project), app.cacheDir, out) { uri ->
                        if (uri == chosen) return@render music
                        val fd = opened.getOrPut(uri) { checkNotNull(app.contentResolver.openFileDescriptor(Uri.parse(uri), "r")) }
                        File("/proc/self/fd/${fd.fd}")
                    }
                    val saved = saveToMovies(app, out, "CopyCut-${template.id}-${System.currentTimeMillis()}.mp4")
                    val id = fill.project.getString("id")
                    Reel(id, saved.toString(), template.id, System.currentTimeMillis(), fill.shots, fill.filled) to fill.project
                }
                onMade(made.first, made.second)
                _state.update { it.copy(made = made.first.let { r -> Made(r.uri, r.templateId, r.shots, r.filled) }) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e("CopyCutMake", "make failed: ${e.javaClass.simpleName}") // no names, paths or text
                _state.update { it.copy(error = "Could not make the Reel from these videos. Try other videos.") }
            } finally {
                opened.values.forEach { runCatching { it.close() } }
                out.delete()
                music.delete()
                _state.update { it.copy(making = null) }
            }
        }
    }

    companion object {
        private const val POLL_MS = 1_500L
    }
}
