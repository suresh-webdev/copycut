package app.copycut.templates

import kotlin.math.cos
import org.json.JSONArray
import org.json.JSONObject

/** Ridge fit over 38 local edit plans. Columns predict relative hold and simultaneous layers. */
private val editWeights = arrayOf(
    doubleArrayOf(0.88462678, 0.28222226),
    doubleArrayOf(-0.35708632, -0.17545009),
    doubleArrayOf(0.23046597, 0.07365522),
    doubleArrayOf(0.54162514, 0.12376282),
    doubleArrayOf(0.64981050, -0.25996024),
    doubleArrayOf(1.20837541, 0.00167326),
    doubleArrayOf(0.08312003, -0.00229096),
)

internal fun pacing(i: Int, count: Int, output: Int): Double {
    val p = (i + 0.5) / count
    val features = doubleArrayOf(1.0, p, p*p, p*p*p, if (i == 0) 1.0 else 0.0,
        if (i == count - 1) 1.0 else 0.0, cos(p * 4 * Math.PI))
    return features.indices.sumOf { features[it] * editWeights[it][output] }
}

/** A short two-panel reveal using the outgoing shot as the lower panel. */
internal fun addReveal(project: JSONObject) {
    val shots = shotsOf(project)
    if (shots.size < 5) return
    fun length(i: Int) = shots[i].getLong("endMs") - shots[i].getLong("startMs")
    val i = (1 until shots.lastIndex).filter { length(it) >= 650 && length(it-1) >= 450 }
        .maxByOrNull { pacing(it, shots.size, 1) } ?: return
    val incoming = shots[i]
    val outgoing = JSONObject(shots[i-1].toString())
    val at = incoming.getLong("startMs")
    val span = minOf(length(i) / 2, 520L, length(i-1))
    val src = outgoing.getJSONObject("slot").getJSONObject("source")
    src.put("inMs", src.getLong("outMs") - span)
    outgoing.put("id", "lower_panel").put("zIndex", 1).put("startMs", at).put("endMs", at + span)
    outgoing.getJSONObject("slot").put("slotId", "lower_panel")
    fun key(t: Long, y: Double, h: Double) = JSONObject().put("tMs", t).put("x", 0).put("y", y)
        .put("w", 1).put("h", h).put("ease", "linear")
    val upper = JSONArray().put(key(0, 0.0, 0.5)).put(key(span/2, 0.0, 0.5)).put(key(span, 0.0, 1.0))
    val lower = JSONArray().put(key(0, 0.5, 0.5)).put(key(span/2, 0.5, 0.5)).put(key(span, 1.0, 0.5))
    incoming.getJSONObject("geometry").put("keyframes", upper)
    outgoing.getJSONObject("geometry").put("keyframes", lower)
    project.getJSONArray("layers").put(outgoing)
}
