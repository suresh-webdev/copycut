package app.copycut.media

import java.io.File
import java.util.zip.ZipInputStream
import org.json.JSONArray
import org.json.JSONObject

/** Kept this long after last use, then deleted (ADR 0005: ~2 months; the API's profile store
 *  uses the same `[profile] retention_days`). */
const val RETENTION_DAYS = 60
private const val DAY_MS = 86_400_000L

enum class Status { New, Analysing, Ready, Failed }

/** One video the user picked. `uri` points into their own storage; nothing is copied. */
data class Entry(
    val uri: String,
    val addedAt: Long,
    val lastUsedAt: Long,
    val status: Status = Status.New,
    val profileKey: String? = null, // folder under profiles/ once analysed
)

/** Pure: which entries the retention rule removes at [now]. */
fun expired(entries: List<Entry>, now: Long, days: Int = RETENTION_DAYS): List<Entry> =
    entries.filter { now - it.lastUsedAt > days * DAY_MS }

/**
 * The user's picked videos and their analysis, in the app's private storage only (ADR 0005):
 * `library.json` plus `profiles/<key>/` per analysed clip. Deleting an entry deletes its profile;
 * the video itself stays in the user's gallery.
 */
class Library(private val dir: File) {
    private val file = File(dir, "library.json")
    val profiles = File(dir, "profiles")

    fun needsCameraProfile(key: String?): Boolean = runCatching {
        val doc = JSONObject(File(profiles, "$key/profile.json").readText())
        doc.getJSONObject("params").getInt("version") < 5
    }.getOrDefault(true)

    fun load(): List<Entry> {
        if (!file.isFile) return emptyList()
        val arr = runCatching { JSONArray(file.readText()) }.getOrElse { return emptyList() }
        return (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i)
            Entry(
                o.getString("uri"), o.getLong("addedAt"), o.getLong("lastUsedAt"),
                runCatching { Status.valueOf(o.getString("status")) }.getOrDefault(Status.New),
                o.optString("profileKey").ifEmpty { null },
            )
        }
    }

    fun save(entries: List<Entry>) {
        val arr = JSONArray()
        entries.forEach { e ->
            arr.put(JSONObject().put("uri", e.uri).put("addedAt", e.addedAt).put("lastUsedAt", e.lastUsedAt)
                .put("status", e.status.name).put("profileKey", e.profileKey ?: ""))
        }
        dir.mkdirs()
        val tmp = File(dir, "library.json.tmp")
        tmp.writeText(arr.toString())
        tmp.renameTo(file) // atomic: a crash never leaves half a library
    }

    /** Remove entries and everything derived from them. */
    fun delete(entries: List<Entry>, all: List<Entry>): List<Entry> {
        val gone = entries.map { it.uri }.toSet()
        entries.forEach { e -> e.profileKey?.let { File(profiles, it).deleteRecursively() } }
        val kept = all.filterNot { it.uri in gone }
        save(kept)
        return kept
    }

    /** Unpack a profile zip from the server into profiles/<key>/ (the zip holds one `<key>/`). */
    fun unpack(zip: File): String {
        var key: String? = null
        ZipInputStream(zip.inputStream()).use { z ->
            while (true) {
                val entry = z.nextEntry ?: break
                val name = entry.name
                // only plain `<key>/<file>` names: nothing can be written outside profiles/
                require(Regex("^[0-9a-f]{64}/[A-Za-z0-9_.]+$").matches(name)) { "unexpected file in profile" }
                key = name.substringBefore('/')
                val out = File(profiles, name)
                out.parentFile?.mkdirs()
                out.outputStream().use { z.copyTo(it) }
            }
        }
        return checkNotNull(key) { "empty profile" }
    }
}
