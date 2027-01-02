package app.copycut.templates

import android.app.Application
import android.net.Uri
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.copycut.BuildConfig
import app.copycut.analysis.ClipLooksStore
import app.copycut.analysis.CutoutMaker
import app.copycut.analysis.ModelPack
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import app.copycut.media.ClipFacts
import app.copycut.media.GalleryIndex
import app.copycut.media.isPhoto
import app.copycut.media.readPhoto
import app.copycut.media.Entry
import app.copycut.media.Library
import app.copycut.media.Reel
import app.copycut.media.Status
import app.copycut.media.buildBundle
import app.copycut.media.clipFacts
import app.copycut.media.galleryVideos
import app.copycut.media.saveToMovies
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
    private val galleryStore = ClipLooksStore(app)
    private val index = GalleryIndex(app)

    private var indexJob: kotlinx.coroutines.Job? = null

    fun cancelIndex() {
        indexJob?.cancel()
    }

    fun indexDenied() = _state.update { it.copy(indexStatus = "Allow gallery access or select individual items.") }

    fun buildIndex(picked: List<Uri>? = null, refresh: Boolean = false) {
        if (state.value.indexing || state.value.selecting || state.value.making != null) return
        _state.update { it.copy(indexing = true, indexStatus = "Reading media…", work = WorkProgress(0)) }
        indexJob = viewModelScope.launch {
            try {
                val timer = WorkStage(0, 99)
                val count = withContext(Dispatchers.IO) {
                    index.build(galleryStore, picked, refresh) { n, total ->
                        _state.update { it.copy(indexStatus = "Indexed $n of $total", work = timer.at(n.toLong(), total.toLong())) }
                    }
                }
                _state.update { it.copy(indexCount = count, indexStatus = "Ready · $count indexed · 100%") }
            } catch (e: CancellationException) {
                _state.update { it.copy(indexStatus = "Indexing stopped.") }
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(indexStatus = "No index update. Check media access and available space.") }
            } finally {
                _state.update { it.copy(indexing = false, work = null) }
            }
        }
    }

    fun clearIndex() {
        cancelIndex()
        index.clear()
        galleryStore.clearDiscovery()
        _state.update { it.copy(indexCount = 0, indexStatus = "Index cleared. Your media is unchanged.") }
    }

    fun addMedia(uris: List<Uri>) {
        val resolver = getApplication<Application>().contentResolver
        uris.forEach { uri ->
            runCatching { resolver.takePersistableUriPermission(uri, android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        }
        _state.update {
            val all = (it.selection + uris.map(Uri::toString)).distinct()
            val limit = it.chosen?.id == autoEdit.id && all.size > 15
            it.copy(selection = if (limit) all.take(15) else all, low = null,
                error = if (limit) "Auto Edit uses up to 15 items. Kept the first 15." else null)
        }
    }

    fun removeMedia(uri: String) = _state.update { it.copy(selection = it.selection - uri, low = null, error = null) }

    private val timings = app.getSharedPreferences("reel-timings", 0)

    fun galleryDenied() = _state.update { it.copy(error = "Allow video access to scan your gallery, or use Add to select videos.") }

    val state: StateFlow<TemplatesState> = _state.asStateFlow()

    init {
        refresh()
    }

    /** The list comes from the app itself, so it shows without a connection. */
    fun refresh() {
        viewModelScope.launch {
            val items = withContext(Dispatchers.IO) { bundledTemplates(getApplication<Application>().assets) }
            val app = getApplication<Application>()
            val offerPack = withContext(Dispatchers.IO) {
                "downloads.json" !in app.assets.list("").orEmpty() && "looks.onnx" !in app.assets.list("models").orEmpty() && !ModelPack.complete(File(app.filesDir, "models"))
            }
            val indexed = withContext(Dispatchers.IO) { index.count() }
            _state.update { it.copy(indexCount = indexed, offerPack = offerPack, templates = items, loading = false, error = null) }
        }
    }

    fun importModels(uri: Uri) {
        if (_state.value.selecting || _state.value.making != null) return
        _state.update { it.copy(selecting = true, progress = "Verifying and extracting AI models…", error = null) }
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    val app = getApplication<Application>()
                    requireNotNull(app.contentResolver.openInputStream(uri)).use {
                        ModelPack.install(it, File(app.filesDir, "models"))
                    }
                }
                _state.update { it.copy(offerPack = false) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(error = "Import failed. Choose copycut-models.zip or the original full APK and check free storage.") }
            } finally {
                _state.update { it.copy(selecting = false, progress = null, work = null) }
            }
        }
    }

    /** Make the Reel; [onDone] gets the new project's id. */
    fun make(template: TemplateItem, onDone: (String) -> Unit, anyway: Boolean = false, draft: Boolean = false, side: Int? = null) {
        if (_state.value.making != null) return
        if (BuildConfig.ON_PHONE) {
            makeOnPhone(template, anyway, draft, side)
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

    fun dismissMade() = _state.update { it.copy(made = null, note = null) }

    fun dismissLow() = _state.update { it.copy(low = null) }

    fun noMusic() = _state.update { it.copy(music = null, silent = true) }

    /** True when the app carries [template]'s own sound. */
    fun hasOwnMusic(template: TemplateItem): Boolean =
        getApplication<Application>().assets.list("music").orEmpty().contains("${template.id}.m4a")

    /** Template first: the videos are chosen for it afterwards. */
    fun choose(template: TemplateItem?) = _state.update { it.forStyle(template) }

    /**
     * Auto-select: looks through the newest videos of the gallery, on this phone, and hands the
     * ones that look like [template]'s scenes to [onPicked]. Needs the gallery permission.
     */
    fun autoSelect(template: TemplateItem, indexed: Boolean = false, onPicked: (List<Uri>) -> Unit) {
        if (_state.value.selecting || _state.value.making != null) return
        _state.update { it.copy(selecting = true, error = null, work = WorkProgress(0)) }
        viewModelScope.launch {
            val app = getApplication<Application>()
            try {
                val picked = withContext(Dispatchers.IO) {
                    val store = galleryStore
                    val refs = runCatching { app.assets.open("templates/${template.id}.npz").use(::readVectors) }.getOrDefault(emptyMap())
                    val selected = state.value.selection.toSet()
                    if (template.id == autoEdit.id) {
                        val scan = WorkStage(0, 99)
                        return@withContext suggestMedia(app, if (indexed) index else null, selected) { n, total ->
                            _state.update { it.copy(progress = "Checking quality · $n of $total", work = scan.at(n.toLong(), total.toLong())) }
                        }
                    }
                    if (indexed) {
                        _state.update { it.copy(progress = "Matching indexed media…") }
                        val snapshot = index.read()
                        val allowed = index.accessible(snapshot).mapTo(hashSetOf()) { it.revision }
                        val candidates = snapshot.items.filter { it.media.revision in allowed && it.media.uri.toString() !in selected }
                        val samples = candidates.map { listOf(it.vector) }
                        val ranking = if (snapshot.colour) store.byColour(template.id, samples) else {
                            val templateDoc = JSONObject(app.assets.open("templates/${template.id}.json").bufferedReader().use { it.readText() })
                            autoPick(templateDoc, samples, refs, allowWeak = true)
                        }
                        val greetings = Greetings(app)
                        return@withContext ranking.filterNot { greetings.graphic(candidates[it].vector) }.map { candidates[it].media.uri }
                    }
                    val gallery = galleryVideos(app).filterNot { it.uri.toString() in selected }
                    _state.update { it.copy(progress = "Scanning ${gallery.size} videos…") }
                    val scan = WorkStage(0, 99)
                    val progress: (Int) -> Unit = { n ->
                        _state.update { it.copy(work = scan.at(n.toLong(), gallery.size.toLong()), progress = "Scanned $n of ${gallery.size} videos…") }
                    }
                    val colour = store.lightweight || refs.isEmpty()
                    val looks = try {
                        store.discover(gallery, colour, progress)
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        Log.w("CopyCutMake", "Gallery inference failed: ${e.javaClass.simpleName}")
                        emptyList()
                    }
                    if (colour || looks.none { it.isNotEmpty() }) {
                        val samples = if (colour) looks else store.discover(gallery, true, progress)
                        val order = store.byColour(template.id, samples)
                        return@withContext order.map { gallery[it].uri }
                    }
                    val doc = JSONObject(app.assets.open("templates/${template.id}.json").bufferedReader().use { it.readText() })
                    val matches = autoPick(doc, looks, refs, allowWeak = true)
                    matches.map { gallery[it].uri }
                }
                if (picked.isEmpty()) {
                    _state.update { it.copy(error = "No more usable media found. Check access or add clips manually.") }
                } else {
                    onPicked(picked)
                    _state.update { it.copy(work = WorkProgress(100, 0), progress = if (indexed) "Matches ready" else "Gallery scan complete") }
                    delay(400)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e("CopyCutMake", "auto-select failed: ${e.javaClass.simpleName}")
                _state.update { it.copy(error = "Could not look through your gallery.") }
            } finally {
                _state.update { it.copy(selecting = false, progress = null, work = null) }
            }
        }
    }

    fun cinematic(enabled: Boolean, mac: Boolean = false) = _state.update { it.copy(mac = mac, cinematic = enabled, error = null) }

    fun setMusic(uri: Uri?) {
        _state.update { it.copy(music = uri?.toString(), silent = false, error = null) }
    }

    private fun makeOnPhone(template: TemplateItem, anyway: Boolean, draft: Boolean, side: Int?) {
        val snapshot = state.value
        val picked = snapshot.selection
        if (picked.isEmpty()) {
            _state.update { it.copy(error = "Add a few videos in My videos first.") }
            return
        }
        _state.update { it.copy(making = template.id, error = null, fit = null, made = null, low = null, note = null, work = WorkProgress(0), progress = "Reading video details…") }
        viewModelScope.launch {
            val app = getApplication<Application>()
            var stage = "reading your videos"
            val out = File(app.cacheDir, "reel.mp4")
            try {
                val made = withContext(Dispatchers.IO) {
                    val photos = mutableSetOf<String>()
                    val facts = picked.mapNotNull { key -> runCatching {
                        val uri = Uri.parse(key)
                        if (app.isPhoto(uri)) {
                            val bitmap = app.readPhoto(uri, 1080)
                            photos.add(key)
                            ClipFacts(key, template.durationMs, bitmap.width, bitmap.height, 30.0, "none")
                                .also { bitmap.recycle() }
                        } else clipFacts(app, uri, key)
                    }.getOrNull() }
                    // HDR video needs its brightness mapped down before it can sit beside ordinary video: not on the phone yet
                    val clips = facts.filter { it.hdr == "none" }.map { OwnClip(it.key, it.durationMs, it.width, it.height, it.fps) }
                    val hdr = facts.size - clips.size
                    if (clips.isEmpty() && hdr > 0) throw HdrOnly()
                    check(clips.isNotEmpty()) { "no readable video" }
                    if (hdr > 0) _state.update { it.copy(note = if (hdr == 1) "1 HDR video was left out: HDR is not supported yet." else "$hdr HDR videos were left out: HDR is not supported yet.") }
                    val id = "proj_${UUID.randomUUID()}"
                    val automatic = template.id == autoEdit.id
                    val doc = if (automatic) direct(app, clips, photos, id, snapshot) { label ->
                        _state.update { it.copy(progress = label) }
                    } else
                        JSONObject(app.assets.open("templates/${template.id}.json").bufferedReader().use { it.readText() })
                    val duration = doc.getJSONObject("meta").getLong("durationMs")
                    val refs = if (automatic) emptyMap() else runCatching { app.assets.open("templates/${template.id}.npz").use(::readVectors) }.getOrDefault(emptyMap())
                    val store = ClipLooksStore(app)
                    // with the looks model and the template's vectors each shot takes the footage most like it
                    val useAI = !automatic && !draft && !store.lightweight
                    val timingKey = if (draft) "draft" else "full"
                    // Seed the first estimate, then use this phone's measured seconds per second of footage.
                    val exportSeconds = maxOf(1L, (duration * timings.getFloat(timingKey, if (draft) 1f else 3f) / 1000).toLong())
                    val effectSeconds = if (useAI) (template.cutouts * timings.getFloat("cutout", 3f)).toLong() else 0L
                    val seen = if (useAI && refs.isNotEmpty()) try {
                        val analysis = WorkStage(2, 43)
                        val lengths = clips.map { if (it.uri in photos) 1L else maxOf(1L, (it.durationMs + 500) / 1000) }
                        val total = lengths.sum()
                        val samples = LongArray(clips.size)
                        _state.update { it.copy(progress = "Preparing video analysis…", work = WorkProgress(2)) }
                        val looks = store.looksOf(clips.map { it.uri }, onSample = { index, n ->
                            synchronized(samples) {
                                samples[index] = maxOf(samples[index], minOf(n.toLong(), lengths[index]))
                                val done = samples.sum()
                                _state.update { it.copy(progress = "Analysing video · $done of $total samples", work = analysis.at(done, total).withRemaining(effectSeconds + exportSeconds + 1)) }
                            }
                        }) { }
                        _state.update { it.copy(progress = "Matching shots…", work = WorkProgress(44)) }
                        val valid = clips.indices.filter { looks[it].isNotEmpty() }
                        if (valid.size in 1 until clips.size) _state.update {
                            it.copy(note = listOfNotNull(it.note, "Skipped ${clips.size - valid.size} videos that could not be analysed.").joinToString(" "))
                        }
                        if (valid.isEmpty()) null else lookFill(doc, valid.map(clips::get), valid.map(looks::get), refs, id)
                            .takeIf { it.filled > 0 }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        Log.w("CopyCutMake", "Using timing only: ${e.javaClass.simpleName}")
                        null
                    } else null
                    // too few shots have footage like the template's: say so instead of making a poor Reel,
                    // unless the user asked for it anyway (CLAUDE.md §2.6: never force bad footage; users may override)
                    if (seen != null && !anyway && seen.percent < (START_SHARE * 100).toInt()) {
                        _state.update { it.copy(low = LowMatch(template.id, seen.percent, seen.judged, seen.suitable)) }
                        return@withContext null
                    }
                    val fill = if (automatic) shotsOf(doc).size.let { Filled(doc, it, it) } else seen?.let { Filled(it.project, it.shots, it.filled) } ?: baseFill(doc, clips, id)
                    check(fill.filled > 0) { "videos too short" }
                    // the user's own music, else the template's own sound, unless they took the music off
                    val own = snapshot.music
                    val chosen = own ?: TEMPLATE_MUSIC.takeIf { !_state.value.silent && hasOwnMusic(template) }
                    if (automatic) _state.update { it.copy(note = listOfNotNull(it.note, "${if (snapshot.mac) "Mac Director" else if (snapshot.cinematic) "Cinematic" else "Simple"} · ${duration / 1000.0} s").joinToString(" ")) }
                    else if (draft) _state.update { it.copy(note = listOfNotNull(it.note, "Without AI · ${side ?: PREVIEW_SHORT_SIDE}p · timing only").joinToString(" ")) }
                    else if (seen == null) _state.update { it.copy(note = listOfNotNull(it.note, "Used clip timing because visual matching was unavailable.").joinToString(" ")) }
                    stage = "adding effects"
                    val effectsStart = System.nanoTime()
                    val effects = WorkStage(45, 55, effectsStart)
                    if (useAI) _state.update { it.copy(progress = "Preparing effects…", work = WorkProgress(45)) }
                    try {
                        if (useAI) CutoutMaker(app).fill(fill.project, onFrame = { index, cuts, done, frames ->
                            val work = effects.at(index.toLong() * frames + done, cuts.toLong() * frames)
                            _state.update { it.copy(work = work.withRemaining(exportSeconds + 1)) }
                        }) { n, of ->
                            _state.update { it.copy(work = effects.at(n.toLong(), of.toLong()).withRemaining(exportSeconds + 1), progress = "Cutting out subject ${n + 1} of $of…") }
                        }
                    } catch (e: Exception) {
                        Log.w("CopyCutMake", "Skipping cutouts: ${e.javaClass.simpleName}")
                    }
                    if (useAI && template.cutouts > 0) {
                        val seconds = (System.nanoTime() - effectsStart) / 1e9f
                        timings.edit().putFloat("cutout", seconds / template.cutouts).apply()
                    }
                    if (chosen != null) withMusic(fill.project, chosen, fill.project.getJSONObject("meta").getLong("durationMs"))
                    stage = "exporting the video"
                    suspend fun export(retry: Boolean) {
                        val start = if (retry) (_state.value.work?.percent ?: 55) else if (draft || !useAI) 2 else 55
                        val started = System.nanoTime()
                        val render = WorkStage(start, 98, started)
                        val label = if (retry) "Compatibility export" else "Exporting"
                        _state.update { it.copy(progress = "$label…", work = WorkProgress(start)) }
                        renderOnPhone(app, fill.project, template.id, out, side ?: if (retry || draft) PREVIEW_SHORT_SIDE else null, retry) { n, total ->
                            _state.update { it.copy(progress = "$label · frame $n of $total", work = render.at(n, total).withRemaining(1)) }
                        }
                        if (!retry && duration > 0) {
                            val rate = (System.nanoTime() - started) / 1e6f / duration
                            timings.edit().putFloat(timingKey, rate).apply()
                        }
                    }
                    try {
                        export(false)
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        Log.w("CopyCutMake", "Retrying export: ${exportDiagnostic(e)}")
                        stage = "exporting in compatibility mode"
                        export(true)
                        _state.update { it.copy(note = listOfNotNull(it.note, if (side == null) "Exported at reduced resolution for compatibility." else "Used compatibility mode at ${side}p.").joinToString(" ")) }
                    }
                    stage = "saving to Movies"
                    _state.update { it.copy(progress = "Saving to your gallery…", work = WorkProgress(99, 0)) }
                    val bytes = formatMB(out.length())
                    _state.update { it.copy(note = listOfNotNull(it.note, "Saved file · $bytes").joinToString(" ")) }
                    val saved = saveToMovies(app, out, "CopyCut-${template.id}-${System.currentTimeMillis()}.mp4")
                    Triple(Reel(id, saved.toString(), template.id, System.currentTimeMillis(), fill.shots, fill.filled), fill.project, seen)
                }
                val (reel, project, seen) = made ?: return@launch
                stage = "opening the saved Reel"
                onMade(reel, project)
                _state.update { it.copy(progress = "Saved to your gallery", work = WorkProgress(100, 0)) }
                delay(400)
                _state.update {
                    it.copy(made = Made(reel.uri, reel.templateId, reel.shots, reel.filled, seen?.judged ?: 0, seen?.suitable ?: 0, seen?.percent, reel.id))
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: HdrOnly) {
                _state.update { it.copy(error = "These are HDR videos, which are not supported yet. Add videos filmed without HDR.") }
            } catch (e: Exception) {
                Log.e("CopyCutMake", "make failed: ${e.javaClass.simpleName}") // no names, paths or text
                _state.update { it.copy(error = when (e.message) {
                    "No playable audio. Choose an unprotected audio file or a video with sound." -> e.message
                    "director unavailable" -> "Check the Mac Director and Wi-Fi, or choose on-phone Cinematic."
                    "videos too short" -> "Add a longer video to fill this style’s shots."
                    "no readable video" -> "No videos could be opened. Check gallery access and select them again."
                    "no compatible frame" -> "A video could not be decoded. Check that the selected clips play in your gallery. " + exportDiagnostic(e)
                    else -> "CopyCut stopped while $stage. ${exportDiagnostic(e)}"
                }) }
            } finally {
                out.delete()
                _state.update { it.copy(making = null, progress = null, work = null) }
            }
        }
    }

    // Report the failing component and source line without revealing gallery URIs or filenames.
    private fun exportDiagnostic(e: Exception): String {
        val frame = e.stackTrace.firstOrNull { it.className.startsWith("app.copycut.") }
        val location = frame?.let { "${it.className.substringAfterLast('.')}:${it.lineNumber}" }.orEmpty()
        val reason = when (e) {
            is android.media.MediaCodec.CodecException -> "Codec error ${e.errorCode}"
            else -> e.javaClass.simpleName
        }
        return "$reason · $location"
    }

    private class HdrOnly : Exception()

    companion object {
        private const val POLL_MS = 1_500L
    }
}
