package app.copycut.media

import android.app.Application
import android.content.Intent
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.copycut.BuildConfig
import app.copycut.data.ApiClient
import java.io.File
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * The user's videos (ADR 0005): picked from their own storage, analysed ONCE (a small proxy goes
 * to the server, the profile comes back and stays on the phone, the server deletes its copy),
 * reused for any template. Entries unused for [RETENTION_DAYS] are cleaned up on start; the user
 * can delete any entry at any time.
 */
class LibraryViewModel(app: Application, private val api: ApiClient) : AndroidViewModel(app) {
    private val library = Library(app.filesDir)
    private val lock = Mutex() // one writer of library.json at a time
    private val runner = Mutex() // one analysis loop at a time
    private val _entries = MutableStateFlow<List<Entry>>(emptyList())
    val entries: StateFlow<List<Entry>> = _entries.asStateFlow()
    private val _error = MutableStateFlow<String?>(null)
    val error: StateFlow<String?> = _error.asStateFlow()

    init {
        viewModelScope.launch {
            lock.withLock {
                val all = library.load()
                val old = expired(all, System.currentTimeMillis())
                old.forEach { release(it) }
                // an analysis interrupted by the app closing starts again
                _entries.value = library.delete(old, all).map {
                    if (it.status == Status.Analysing ||
                        (it.status == Status.Ready && library.needsCameraProfile(it.profileKey))
                    ) it.copy(status = Status.New) else it
                }
            }
            analysePending()
        }
    }

    fun add(uris: List<Uri>) {
        val resolver = getApplication<Application>().contentResolver
        viewModelScope.launch {
            lock.withLock {
                val now = System.currentTimeMillis()
                val known = _entries.value.map { it.uri }.toSet()
                val fresh = uris.filter { it.toString() !in known }.map { uri ->
                    // keep read access across restarts; the picker grants it for this session only
                    runCatching { resolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
                    Entry(uri.toString(), now, now)
                }
                _entries.value = _entries.value + fresh
                library.save(_entries.value)
            }
            analysePending()
        }
    }

    /** Manual delete: the entry, its profile and our read access go; the video stays in the gallery. */
    fun delete(entry: Entry) {
        viewModelScope.launch {
            lock.withLock {
                release(entry)
                _entries.value = library.delete(listOf(entry), _entries.value)
            }
        }
    }

    /** These videos were used (a match): their 60-day clock starts again. */
    fun markUsed(keys: Set<String>) {
        viewModelScope.launch {
            lock.withLock {
                val now = System.currentTimeMillis()
                _entries.value = _entries.value.map { if (it.profileKey in keys) it.copy(lastUsedAt = now) else it }
                library.save(_entries.value)
            }
        }
    }

    /** "Delete my account": everything CopyCut keeps on this phone goes too. */
    suspend fun deleteAll() {
        lock.withLock {
            _entries.value.forEach { release(it) }
            _entries.value = library.delete(_entries.value, _entries.value)
            library.profiles.deleteRecursively()
        }
    }

    fun retry(entry: Entry) {
        viewModelScope.launch {
            update(entry.uri) { it.copy(status = Status.New) }
            analysePending()
        }
    }

    fun dismissError() {
        _error.value = null
    }

    private fun release(entry: Entry) {
        runCatching {
            getApplication<Application>().contentResolver
                .releasePersistableUriPermission(Uri.parse(entry.uri), Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
    }

    private suspend fun analysePending() {
        if (BuildConfig.ON_PHONE) return // a picked video is used as it is; nothing is sent anywhere
        if (!runner.tryLock()) return // one loop at a time; it picks up videos added meanwhile
        try {
            analyseLoop()
        } finally {
            runner.unlock()
        }
    }

    private suspend fun analyseLoop() {
        while (true) {
            val next = _entries.value.firstOrNull { it.status == Status.New } ?: return
            update(next.uri) { it.copy(status = Status.Analysing) }
            val key = try {
                analyse(Uri.parse(next.uri))
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _error.value = "A video could not be analysed. Check your connection and tap it to retry."
                null
            }
            update(next.uri) {
                if (key == null) it.copy(status = Status.Failed)
                else {
                    if (it.profileKey != null && it.profileKey != key &&
                        _entries.value.none { other -> other.uri != it.uri && other.profileKey == it.profileKey }
                    ) File(library.profiles, it.profileKey).deleteRecursively()
                    val used = if (it.profileKey == null) System.currentTimeMillis() else it.lastUsedAt
                    it.copy(status = Status.Ready, profileKey = key, lastUsedAt = used)
                }
            }
        }
    }

    /** proxy → upload → wait → download → unpack; the server copy is deleted whatever happens. */
    private suspend fun analyse(source: Uri): String {
        val app = getApplication<Application>()
        val proxy = File(app.cacheDir, "proxy.mp4")
        val zip = File(app.cacheDir, "profile.zip")
        var jobId: String? = null
        try {
            makeProxy(app, source, proxy)
            val job = api.createAnalysis()
            jobId = job.getString("jobId")
            api.uploadProxy(job.getJSONObject("upload").getString("url"), proxy)
            proxy.delete()
            while (true) {
                when (api.analysisState(jobId).optString("status")) {
                    "ready" -> break
                    "failed" -> error("analysis failed")
                }
                delay(POLL_MS)
            }
            api.downloadProfile(jobId, zip)
            return lock.withLock { library.unpack(zip) }
        } finally {
            proxy.delete()
            zip.delete()
            jobId?.let { runCatching { api.deleteAnalysis(it) } } // else the server's 1-hour cap
        }
    }

    private suspend fun update(uri: String, change: (Entry) -> Entry) = lock.withLock {
        _entries.value = _entries.value.map { if (it.uri == uri) change(it) else it }
        library.save(_entries.value)
    }

    companion object {
        private const val POLL_MS = 2_000L
    }
}
