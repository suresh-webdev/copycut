package app.copycut.templates

import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipInputStream
import kotlin.math.roundToInt
import org.json.JSONObject

// the matcher's own lines (`engine/footage` match_config.toml [outcome]; a unit test compares them)
const val UNSUITABLE_LOOK = 0.64
const val UNJUDGED_MS = 100L
const val START_SHARE = 0.8

/** Windows are tried this far apart along a clip. */
private const val STEP_MS = 500L

/** What a window loses for showing a stretch another shot already shows, per share of it. */
private const val REUSE = 0.3

/** What a window loses for coming from the clip the shot before it came from. */
private const val SAME_CLIP = 0.03

/** A template's reference vectors (`templates/<id>.npz`, numpy's file of named float32 arrays), by name. */
fun readVectors(npz: InputStream): Map<String, FloatArray> {
    val out = HashMap<String, FloatArray>()
    ZipInputStream(npz).use { zip ->
        while (true) {
            val entry = zip.nextEntry ?: break
            val bytes = zip.readBytes()
            // .npy: magic (6), version (2), header length (2 bytes, or 4 from version 2), a text header, the numbers
            if (bytes.size < 10 || bytes[0] != 0x93.toByte()) continue
            val wide = bytes[6] >= 2
            val head = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
            val length = if (wide) head.getInt(8) else head.getShort(8).toInt() and 0xffff
            val start = (if (wide) 12 else 10) + length
            if (!String(bytes, if (wide) 12 else 10, length, Charsets.ISO_8859_1).contains("'<f4'")) continue
            val numbers = ByteBuffer.wrap(bytes, start, bytes.size - start).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
            out[entry.name.removeSuffix(".npy")] = FloatArray(numbers.remaining()).also(numbers::get)
        }
    }
    return out
}

private fun alike(a: FloatArray, b: FloatArray): Double {
    var sum = 0.0
    for (i in a.indices) sum += a[i] * b[i]
    return sum
}

/** A filled template, and how many of the shots that can be judged got footage that looks like the reference's. */
data class LookFilled(val project: JSONObject, val shots: Int, val filled: Int, val judged: Int, val suitable: Int) {
    val percent: Int get() = if (judged == 0) 100 else (100.0 * suitable / judged).roundToInt()
}

/**
 * The fill that looks at the pictures (a base version of `engine/footage`'s matcher, on the
 * phone): each shot takes the window, of any clip, whose looks at its start, middle and end are
 * most like the reference shot's ([refs]; [looks] holds one vector for every second of each
 * clip). Shots are taken in order, not searched together as the matcher does: a window loses
 * score for footage another shot already shows and a little for staying on the last shot's clip,
 * but a window over the matcher's "not suitable" line always beats one under it.
 * Linked shots (`sameClipAs`) stay on one clip. A shot under [UNJUDGED_MS] or without reference
 * vectors is filled but not judged. One clip and one continuous stretch per shot, as always.
 */
fun lookFill(template: JSONObject, clips: List<OwnClip>, looks: List<List<FloatArray>>, refs: Map<String, FloatArray>, id: String): LookFilled {
    val project = projectWith(template, clips, id)
    val used = clips.map { ArrayList<LongRange>() }
    val clipOf = HashMap<String, Int>()
    var last = -1
    var filled = 0
    var judged = 0
    var suitable = 0
    for (shot in shotsOf(project)) {
        val slot = shot.getJSONObject("slot")
        val length = shot.getLong("endMs") - shot.getLong("startMs")
        val names = slot.optJSONObject("signature")?.optJSONArray("refFrames")
        val wanted = (0 until (names?.length() ?: 0)).mapNotNull { refs[names!!.getString(it).removePrefix("emb:ref/")] }
        val linked = clipOf[slot.optString("sameClipAs")]
        var best: Triple<Int, Long, Double>? = null // clip, start, its likeness
        var bestScore = Double.NEGATIVE_INFINITY
        for (c in clips.indices) {
            if (linked != null && c != linked && clips[linked].durationMs >= length) continue
            val room = clips[c].durationMs - length
            if (room < 0 || looks[c].isEmpty()) continue
            val starts = generateSequence(0L) { it + STEP_MS }.takeWhile { it < room }.toList() + room
            for (start in starts) {
                val like = if (wanted.isEmpty()) 0.0 else wanted.indices.map { k ->
                    val at = start + length * k / maxOf(1, wanted.size - 1)
                    alike(wanted[k], looks[c][(at / 1000.0).roundToInt().coerceIn(0, looks[c].size - 1)])
                }.average()
                val shared = minOf(length, used[c].sumOf { maxOf(0L, minOf(it.last, start + length) - maxOf(it.first, start)) })
                // footage that suits the shot always beats footage that does not, however often it was shown
                val suits = if (like >= UNSUITABLE_LOOK) 1.0 else 0.0
                val score = suits + like - REUSE * shared / maxOf(1L, length) - if (c == last && c != linked) SAME_CLIP else 0.0
                if (score > bestScore) {
                    bestScore = score
                    best = Triple(c, start, like)
                }
            }
        }
        val (clip, start, like) = best ?: continue
        used[clip] += start..(start + length)
        slot.put("source", JSONObject().put("assetId", "clip_${clip + 1}").put("inMs", start).put("outMs", start + length))
        clipOf[slot.getString("slotId")] = clip
        last = clip
        filled++
        if (wanted.isNotEmpty() && length >= UNJUDGED_MS) {
            judged++
            if (like >= UNSUITABLE_LOOK) suitable++
        }
    }
    return LookFilled(project, shotsOf(project).size, filled, judged, suitable)
}

/**
 * Auto-select: which of the gallery's videos to use for a template. Every shot that can be judged
 * votes for the video that has the moment most like it, if that moment is over the "not
 * suitable" line; the videos with votes are returned, most wanted first, at most [limit]. Empty
 * when nothing in the gallery looks like the template: no video is forced in.
 */
fun autoPick(template: JSONObject, looks: List<List<FloatArray>>, refs: Map<String, FloatArray>, limit: Int = 8, allowWeak: Boolean = false): List<Int> {
    val peak = DoubleArray(looks.size) { Double.NEGATIVE_INFINITY }
    val votes = IntArray(looks.size)
    for (shot in shotsOf(template)) {
        if (shot.getLong("endMs") - shot.getLong("startMs") < UNJUDGED_MS) continue
        val names = shot.getJSONObject("slot").optJSONObject("signature")?.optJSONArray("refFrames") ?: continue
        val wanted = (0 until names.length()).mapNotNull { refs[names.getString(it).removePrefix("emb:ref/")] }
        if (wanted.isEmpty()) continue
        val best = looks.map { video -> video.maxOfOrNull { second -> wanted.map { alike(it, second) }.average() } ?: 0.0 }
        for (i in best.indices) if (looks[i].isNotEmpty()) peak[i] = maxOf(peak[i], best[i])
        val winner = best.indices.filter { looks[it].isNotEmpty() }.maxByOrNull { best[it] } ?: continue
        if (best[winner] >= UNSUITABLE_LOOK) votes[winner]++
    }
    return votes.indices.filter { votes[it] > 0 || (allowWeak && looks[it].isNotEmpty()) }
        .sortedWith(compareByDescending<Int> { votes[it] }.thenByDescending { peak[it] }).take(limit)
}
