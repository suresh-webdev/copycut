package app.copycut.editor

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.copycut.BuildConfig
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import app.copycut.data.ProjectView
import app.copycut.data.parseProject
import app.copycut.templates.TEMPLATE_MUSIC
import java.io.File
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

sealed interface Selection {
    val id: String

    data class Text(override val id: String) : Selection
    data class Clip(override val id: String) : Selection
}

enum class PreviewStatus { None, Rendering, Ready, Failed }
enum class ExportStatus { None, Rendering, Ready, Failed, Saved }

data class EditorUiState(
    val loading: Boolean = true,
    val busy: Boolean = false, // an operation is on its way to the server
    val projectId: String? = null,
    val version: Int = 0,
    val canUndo: Boolean = false,
    val view: ProjectView? = null,
    val selection: Selection? = null,
    val preview: PreviewStatus = PreviewStatus.None,
    val export: ExportStatus = ExportStatus.None,
    val canRequestPiecePreview: Boolean = false,
    val localPreview: File? = null,
    val shownVersion: Int? = null, // project version the player is showing
    val seek: SeekRequest? = null,
    val error: String? = null,
    val mediaHeaders: Map<String, String> = emptyMap(), // for the player and the download
    val onPhone: Boolean = false, // edited on this phone: no server behind any button
    val savedVideo: String? = null, // on the phone: the Reel's saved video, shown until the first edit
    val music: String = "none", // on the phone: "none", "template" or "yours"
    val templateMusic: Boolean = false, // on the phone: the template's own music can be chosen
)

/** Ask the player to jump; `token` makes repeated jumps to the same time distinct. */
data class SeekRequest(val ms: Long, val token: Int)

/** Export through the user's own videos (ADR 0005): pieces cut on the phone, nothing kept. */
interface OwnVideos {
    /** Every clip the project uses is one of the user's videos on this phone. */
    fun covers(project: JSONObject): Boolean

    /** Render and save to Movies; returns where it was saved. */
    suspend fun export(projectId: String, project: JSONObject): android.net.Uri

    /** Debug preview artifact, privately cached. The editor owns its lifetime after return. */
    suspend fun preview(projectId: String, version: Int, project: JSONObject): File
}

/** A Reel made on this phone, edited on this phone: nothing here reaches a server. */
interface PhoneReels {
    /** The Reel's project and the video last saved for it, or null when it is no longer kept. */
    fun open(reelId: String): Pair<JSONObject, String>?

    /** Keep the edited project (the saved video stays as it was until the next export). */
    fun save(reelId: String, project: JSONObject)

    /** Draw a small preview of [project] into [out]. */
    suspend fun preview(reelId: String, project: JSONObject, out: File)

    /** Draw [project] at full size, save it to the gallery and list it as this Reel's video. */
    suspend fun export(reelId: String, project: JSONObject)

    /** [project] with the cut-outs an edit emptied made again from the new footage, where the phone can. */
    suspend fun recut(reelId: String, project: JSONObject): JSONObject

    /** Whether the Reel's template has its own music in this app. */
    fun templateMusic(reelId: String): Boolean

    /** Whether the sound of the file at [uri] can be laid under a Reel as it is (AAC). */
    fun usableMusic(uri: String): Boolean
}

internal class PiecePreviewRequest(val projectId: String, val version: Int) {
    fun accepts(active: PiecePreviewRequest?, state: EditorUiState): Boolean =
        active === this && state.projectId == projectId && state.version == version
}

class EditorViewModel(val api: ApiClient, private val own: OwnVideos? = null, private val phone: PhoneReels? = null) : ViewModel() {
    private val history = ArrayDeque<JSONObject>() // on the phone: the projects before each edit, for Undo
    private val drawing = Mutex() // on the phone: one preview or export is drawn at a time
    private var raw: JSONObject? = null // the project as the server last returned it
    private val _state = MutableStateFlow(EditorUiState())
    val state: StateFlow<EditorUiState> = _state.asStateFlow()
    private var previewJob: Job? = null
    private var pieceRequest: PiecePreviewRequest? = null
    private var loadJob: Job? = null
    private var generation = 0
    private var matched = false
    private var seekCount = 0

    init {
        start()
    }

    /** Development flow: open the sample project the server offers and start editing it. */
    fun start() {
        resetProject(matched = false)
        if (phone != null) {
            _state.value = EditorUiState(loading = false, onPhone = true)
            return
        }
        loadJob = viewModelScope.launch {
            call {
                val created = api.createProject(api.sampleProject())
                _state.update { it.copy(projectId = created.getString("id"), loading = false) }
                adopt(created)
            }
            _state.update { it.copy(loading = false) }
        }
    }

    /** Open a project the server made (a matched template, ADR 0005) instead of the sample. */
    fun open(projectId: String) {
        resetProject(matched = true)
        loadJob = viewModelScope.launch {
            call {
                val body = api.project(projectId)
                _state.update { it.copy(projectId = projectId, loading = false) }
                adopt(body)
            }
            _state.update { it.copy(loading = false) }
        }
    }

    /** Open a Reel made on this phone. It is edited, previewed and exported here. */
    fun openReel(reelId: String) {
        val reels = phone ?: return
        resetProject(matched = true)
        val (project, video) = reels.open(reelId) ?: run {
            _state.value = EditorUiState(loading = false, onPhone = true, error = "This Reel is no longer kept on this phone.")
            return
        }
        _state.value = EditorUiState(loading = false, onPhone = true, projectId = reelId, savedVideo = video)
        adopt(JSONObject().put("project", project).put("version", 0))
    }

    /** On the phone: the edit is worked out here, kept, and a new preview drawn. */
    private fun edited(next: JSONObject, recut: Boolean = false) {
        val id = _state.value.projectId ?: return
        val reels = phone ?: return
        reels.save(id, next)
        val version = _state.value.version + 1
        adopt(JSONObject().put("project", next).put("version", version).put("canUndo", history.isNotEmpty()))
        _state.update { it.copy(preview = PreviewStatus.Rendering, export = ExportStatus.None) }
        previewJob = viewModelScope.launch {
            val file = File.createTempFile("edit-preview", ".mp4")
            try {
                drawing.withLock {
                    var project = next
                    if (recut) {
                        // the edit put other footage under a cut-out: cut the subject out of it again
                        project = reels.recut(id, next)
                        if (_state.value.projectId != id || _state.value.version != version) return@withLock
                        if (project !== next) {
                            reels.save(id, project)
                            raw = project
                            _state.update { it.copy(view = parseProject(project)) }
                        }
                    }
                    reels.preview(id, project, file)
                }
                if (_state.value.projectId == id && _state.value.version == version) {
                    _state.update { it.copy(localPreview = file, shownVersion = version, preview = PreviewStatus.Ready) }
                } else file.delete()
            } catch (e: CancellationException) {
                file.delete()
                throw e
            } catch (e: Exception) {
                file.delete()
                // where it failed, never the message: a message can carry a file's path
                val at = e.stackTrace.firstOrNull { it.className.startsWith("app.copycut") }
                android.util.Log.w("CopyCutRender", "preview failed: ${e.javaClass.simpleName} at ${at?.fileName}:${at?.lineNumber}")
                _state.update { it.copy(preview = PreviewStatus.Failed, error = "Couldn't draw the preview. A video this Reel uses may have been moved or deleted.") }
            }
        }
    }

    private fun resetProject(matched: Boolean) {
        history.clear()
        generation++
        loadJob?.cancel()
        previewJob?.cancel()
        discardPiecePreview()
        this.matched = matched
        raw = null
        _state.value = EditorUiState()
    }

    fun discardPiecePreview() {
        if (!matched) return
        pieceRequest = null
        previewJob?.cancel()
        val oldFile = _state.value.localPreview
        _state.update { it.copy(localPreview = null, shownVersion = null, preview = PreviewStatus.None) }
        oldFile?.delete()
    }

    override fun onCleared() {
        discardPiecePreview()
        super.onCleared()
    }

    fun requestPiecePreview() {
        val current = _state.value
        val id = current.projectId ?: return
        val project = raw ?: return
        val videos = own ?: return
        if (!current.canRequestPiecePreview || current.busy || current.preview == PreviewStatus.Rendering) return
        if (!videos.covers(project)) {
            _state.update { it.copy(error = "A clip used in this Reel is no longer in My videos.") }
            return
        }
        discardPiecePreview()
        val request = PiecePreviewRequest(id, current.version)
        pieceRequest = request
        _state.update { it.copy(preview = PreviewStatus.Rendering, error = null) }
        previewJob = viewModelScope.launch {
            var file: File? = null
            try {
                file = videos.preview(id, request.version, project)
                if (request.accepts(pieceRequest, _state.value)) {
                    _state.update { it.copy(localPreview = file, shownVersion = request.version, preview = PreviewStatus.Ready) }
                    file = null // the current editor state owns it now
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (request.accepts(pieceRequest, _state.value)) {
                    val error = (e as? ApiException)?.message ?: "Couldn't create the preview. Try again."
                    _state.update { it.copy(preview = PreviewStatus.Failed, error = error) }
                }
            } finally {
                file?.delete()
            }
        }
    }

    fun select(selection: Selection?) {
        val view = _state.value.view
        val startMs = when (selection) {
            is Selection.Text -> view?.texts?.firstOrNull { it.id == selection.id }?.startMs
            is Selection.Clip -> view?.clips?.firstOrNull { it.id == selection.id }?.startMs
            null -> null
        }
        _state.update {
            it.copy(
                selection = selection,
                seek = startMs?.let { ms -> SeekRequest(ms, ++seekCount) } ?: it.seek,
            )
        }
    }

    fun send(op: JSONObject) {
        val id = _state.value.projectId ?: return
        if (_state.value.busy) return
        if (phone != null) {
            val current = raw ?: return
            try {
                val next = applyOperation(current, op)
                history.addLast(current)
                edited(next, recut = op.optString("op") in MOVES_FOOTAGE)
            } catch (e: OperationError) {
                _state.update { it.copy(error = e.message) }
            }
            return
        }
        val originated = generation
        discardPiecePreview()
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            call {
                val response = api.applyOperation(id, op)
                if (originated == generation) adopt(response)
            }
            if (originated == generation) _state.update { it.copy(busy = false) }
        }
    }

    fun undo() {
        val id = _state.value.projectId ?: return
        if (_state.value.busy) return
        if (phone != null) {
            history.removeLastOrNull()?.let { edited(it) }
            return
        }
        val originated = generation
        discardPiecePreview()
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            call {
                val response = api.undo(id)
                if (originated == generation) adopt(response)
            }
            if (originated == generation) _state.update { it.copy(busy = false) }
        }
    }

    /** On the phone: other music under the Reel. Null takes it off; [TEMPLATE_MUSIC] is the template's own. */
    fun setMusic(uri: String?) {
        val reels = phone ?: return
        val current = raw ?: return
        if (uri != null && uri != TEMPLATE_MUSIC && !reels.usableMusic(uri)) {
            _state.update { it.copy(error = "This file's sound cannot be used yet. Choose an M4A (AAC) file, or a video that has the song.") }
            return
        }
        val next = JSONObject(current.toString())
        val assets = next.getJSONArray("assets")
        val kept = (0 until assets.length()).map(assets::getJSONObject).filter { it.getString("id") != MUSIC_ASSET }.toMutableList()
        if (uri != null) {
            kept += JSONObject().put("id", MUSIC_ASSET).put("kind", "audio").put("uri", uri)
                .put("durationMs", next.getJSONObject("meta").getLong("durationMs"))
        }
        next.put("assets", org.json.JSONArray(kept))
        try {
            val set = JSONObject().put("op", "set_music").put("assetId", if (uri == null) JSONObject.NULL else MUSIC_ASSET)
            val done = applyOperation(next, set)
            history.addLast(current)
            edited(done)
        } catch (e: OperationError) {
            _state.update { it.copy(error = e.message) }
        }
    }

    fun dismissError() = _state.update { it.copy(error = null) }

    fun export() {
        val id = _state.value.projectId ?: return
        if (_state.value.export == ExportStatus.Rendering) return
        val project = raw
        if (phone != null) {
            project ?: return
            viewModelScope.launch {
                _state.update { it.copy(export = ExportStatus.Rendering) }
                try {
                    drawing.withLock { phone.export(id, project) }
                    _state.update { if (it.projectId == id) it.copy(export = ExportStatus.Saved) else it }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    _state.update { it.copy(export = ExportStatus.Failed, error = "Couldn't save the Reel. A video it uses may have been moved or deleted.") }
                }
            }
            return
        }
        if (own != null && project != null && own.covers(project)) {
            viewModelScope.launch {
                _state.update { it.copy(export = ExportStatus.Rendering) }
                try {
                    own.export(id, project)
                    _state.update { it.copy(export = ExportStatus.Saved) }
                } catch (e: ApiException) {
                    _state.update { it.copy(export = ExportStatus.Failed, error = e.message) }
                } catch (e: java.io.IOException) {
                    _state.update { it.copy(export = ExportStatus.Failed, error = OFFLINE) }
                }
            }
            return
        }
        viewModelScope.launch {
            _state.update { it.copy(export = ExportStatus.Rendering) }
            try {
                api.requestExport(id)
                while (true) {
                    when (api.exportState(id).optString("status")) {
                        "ready" -> {
                            val headers = api.headers()
                            _state.update { it.copy(export = ExportStatus.Ready, mediaHeaders = headers) }
                            return@launch
                        }
                        "rendering" -> Unit
                        // "failed", or "none" when the server lost the job (restart): stop polling.
                        else -> {
                            _state.update { it.copy(export = ExportStatus.Failed) }
                            return@launch
                        }
                    }
                    delay(POLL_MS)
                }
            } catch (e: ApiException) {
                _state.update { it.copy(export = ExportStatus.Failed, error = e.message) }
            } catch (e: java.io.IOException) {
                _state.update { it.copy(export = ExportStatus.Failed, error = OFFLINE) }
            }
        }
    }

    /** Adopt the new edit. Matched projects never upload preview clips automatically. */
    private fun adopt(body: JSONObject) {
        discardPiecePreview()
        raw = body.getJSONObject("project")
        val view = parseProject(body.getJSONObject("project"))
        _state.update { old ->
            // a removed layer cannot stay selected
            val stillThere = when (val s = old.selection) {
                is Selection.Text -> view.texts.any { it.id == s.id }
                is Selection.Clip -> view.clips.any { it.id == s.id }
                null -> false
            }
            old.copy(
                version = body.getInt("version"),
                canUndo = body.optBoolean("canUndo", false),
                canRequestPiecePreview = matched && BuildConfig.DEBUG && own != null,
                music = musicOf(body.getJSONObject("project")),
                templateMusic = phone != null && old.projectId != null && phone.templateMusic(old.projectId),
                view = view,
                selection = old.selection.takeIf { stillThere },
                export = if (old.export == ExportStatus.Rendering) old.export else ExportStatus.None,
            )
        }
        if (!matched) refreshPreview()
    }

    private fun refreshPreview() {
        val id = _state.value.projectId ?: return
        previewJob?.cancel()
        previewJob = viewModelScope.launch {
            _state.update { it.copy(preview = PreviewStatus.Rendering) }
            try {
                api.requestPreview(id)
                while (true) {
                    val status = api.previewState(id)
                    val wanted = _state.value.version
                    if (status.optString("status") == "failed") {
                        _state.update { it.copy(preview = PreviewStatus.Failed) }
                        return@launch
                    }
                    if (status.optInt("readyVersion", -1) == wanted) {
                        val headers = api.headers()
                        _state.update {
                            it.copy(preview = PreviewStatus.Ready, shownVersion = wanted, mediaHeaders = headers)
                        }
                        return@launch
                    }
                    delay(POLL_MS)
                }
            } catch (e: ApiException) {
                _state.update { it.copy(preview = PreviewStatus.Failed, error = e.message) }
            } catch (e: java.io.IOException) {
                _state.update { it.copy(preview = PreviewStatus.Failed, error = OFFLINE) }
            }
        }
    }

    private suspend fun call(block: suspend () -> Unit) {
        try {
            block()
        } catch (e: ApiException) {
            _state.update { it.copy(error = e.message) }
        } catch (e: java.io.IOException) {
            _state.update { it.copy(error = OFFLINE) }
        }
    }

    private fun musicOf(project: JSONObject): String {
        val id = project.optJSONObject("music")?.optString("assetId").orEmpty()
        val assets = project.optJSONArray("assets") ?: return "none"
        val uri = (0 until assets.length()).map(assets::getJSONObject).firstOrNull { it.getString("id") == id }?.optString("uri")
        return when (uri) {
            null -> "none"
            TEMPLATE_MUSIC -> "template"
            else -> "yours"
        }
    }

    private companion object {
        const val MUSIC_ASSET = "music" // `BaseFill.withMusic`'s asset id
        val MOVES_FOOTAGE = setOf("swap_source", "slide_interval", "reorder_slots", "set_crop") // what empties a cut-out
        const val POLL_MS = 1000L
        const val OFFLINE = "Can't reach the server. Check that it is running, then try again."
    }
}
