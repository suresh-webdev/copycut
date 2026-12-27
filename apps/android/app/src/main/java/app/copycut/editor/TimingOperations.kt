package app.copycut.editor

import kotlin.math.abs
import org.json.JSONArray
import org.json.JSONObject

// The two operations that change when things happen: `operations.py _snap_to_beat` and
// `sections.py`, in Kotlin. A project made on the phone has no presets but the editor's fades
// and no stabilization track, which is what makes this short: a fade's window is fitted here
// and its opacity written as `expand_presets` would; a stabilization track is dropped where
// the Python would re-time it.

private fun split(layer: JSONObject, edge: String) = OperationError(
    "SECTION_SPLITS_ANIMATION", "Something is still moving at the $edge of that section (${layer.getString("id").replace('_', ' ')}), so it cannot be cut there.",
)

/** Python's `round`: halves go to the even number. */
private fun round(v: Double): Long = Math.rint(v).toLong()

private fun keyframes(layer: JSONObject): List<JSONObject> =
    listOfNotNull(layer.optJSONObject("geometry"), layer.optJSONObject("mask")).flatMap { it.getJSONArray("keyframes").objects() }

private fun uses(layer: JSONObject): List<JSONObject> = layer.optJSONArray("presets")?.objects().orEmpty()

/** Write the layer's fades back: the preset list and the opacity they stand for. */
private fun putFades(layer: JSONObject, fades: List<JSONObject>) {
    val had = uses(layer).isNotEmpty()
    if (fades.isEmpty()) layer.remove("presets") else layer.put("presets", JSONArray(fades))
    val tracks = layer.optJSONObject("tracks") ?: JSONObject()
    val opacity = fadeOpacity(fades)
    if (opacity != null) tracks.put("opacity", opacity) else if (had) tracks.remove("opacity")
    if (tracks.length() == 0) layer.remove("tracks") else layer.put("tracks", tracks)
}

/** After a shot's length changed: its footage keeps its start and takes the new length. */
private fun fitSource(layer: JSONObject) {
    val length = length(layer)
    source(layer)?.let { it.put("outMs", it.getLong("inMs") + length) }
    val signature = layer.getJSONObject("slot").optJSONObject("signature")
    if (signature != null && signature.optLong("minContinuousMs", 0) > length) signature.put("minContinuousMs", length)
}

internal fun snapToBeat(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "video_region")
    if (layer.has("cutout")) throw OperationError("WRONG_LAYER_TYPE", "A cut-out follows its shot. Snap the shot.")
    val beats = doc.optJSONObject("music")?.optJSONArray("beatsMs")?.let { b -> (0 until b.length()).map(b::getLong) }.orEmpty()
    if (beats.isEmpty()) throw OperationError("NO_BEATS", "This Reel's music has no beats to snap to.")
    val following = layersOf(doc).filter {
        it.getString("type") == "video_region" && !it.has("cutout") &&
            it.optInt("zIndex", 0) == layer.optInt("zIndex", 0) && it.getLong("startMs") == layer.getLong("endMs")
    }
    if (following.size != 1) throw OperationError("NO_NEXT_CLIP", "No single shot follows this one.")
    val next = following[0]
    if (layer.has("timeMap") || next.has("timeMap")) throw OperationError("RETIME_CONFLICT", "This cut is timed by the template's speed change.")
    val fps = doc.getJSONObject("meta").getDouble("fps")
    val cut = layer.getLong("endMs")
    val beat = beats.minByOrNull { abs(it - cut) }!!
    val target = frameMs(msFrame(beat, fps), fps)
    if (target == cut) throw OperationError("ALREADY_ON_BEAT", "This cut is already on a beat.")
    val at = msFrame(target, fps)
    if (at <= msFrame(layer.getLong("startMs"), fps) || msFrame(next.getLong("endMs"), fps) <= at) {
        throw OperationError("OUT_OF_RANGE", "The nearest beat would leave a shot shorter than one frame.")
    }
    val delta = target - cut
    val old = listOf(length(layer), length(next))
    layer.put("endMs", target)
    next.put("startMs", target)
    source(next)?.let {
        if (it.getLong("inMs") + delta < 0) throw OperationError("OUT_OF_RANGE", "The next shot's video does not start that early.")
        it.put("inMs", it.getLong("inMs") + delta)
    }
    for ((la, was) in listOf(layer, next).zip(old)) {
        val now = length(la)
        keyframes(la).forEach { it.put("tMs", round(it.getLong("tMs").toDouble() * now / was)) }
        source(la)?.remove("stabilize")
        fitSource(la)
        // the editor's fades stretch with the shot, as its keyframes do
        if (uses(la).isNotEmpty()) {
            putFades(la, uses(la).map { JSONObject(it.toString()).put("fromMs", round(it.getLong("fromMs").toDouble() * now / was)).put("toMs", round(it.getLong("toMs").toDouble() * now / was)) })
        }
        // the template's own tracks keep their times: one that runs past the new end cannot stay
        val tracks = la.optJSONObject("tracks")
        val late = tracks?.keys()?.asSequence()?.any { p -> tracks.getJSONArray(p).objects().any { it.getLong("tMs") > now } } ?: false
        if (late) throw OperationError("TRACK_ORDER", "This shot's effect is timed by the template, so its cut cannot move there.")
    }
    if (layer.has("endBeat")) layer.put("endBeat", beats.indexOf(beat))
    next.put("startBeat", beats.indexOf(beat))
}

/** Start [layer] `cut` ms later without changing what it shows from there on. */
private fun trimHead(layer: JSONObject, start: Long) {
    val cut = start - layer.getLong("startMs")
    // fades: one that already played goes; one still running is an animation across the cut
    val kept = uses(layer).filter { it.getLong("toMs") > cut }
    if (kept.any { it.getLong("fromMs") < cut }) throw split(layer, "start")
    val fades = kept.map { JSONObject(it.toString()).put("fromMs", it.getLong("fromMs") - cut).put("toMs", it.getLong("toMs") - cut) }
    val faded = uses(layer).isNotEmpty()
    val tracks = layer.optJSONObject("tracks")
    for (prop in tracks?.keys()?.asSequence()?.toList().orEmpty()) {
        if (faded && prop == "opacity") continue // written again from the fades
        val keys = tracks!!.getJSONArray(prop).objects()
        val after = keys.filter { it.getLong("tMs") > cut }
        val last = keys.lastOrNull { it.getLong("tMs") <= cut }
        if (last != null && after.isNotEmpty() && last.getLong("tMs") < cut && last.optString("ease") != "hold" && last.getDouble("v") != after[0].getDouble("v")) {
            throw split(layer, "start")
        }
        tracks.put(prop, JSONArray(listOfNotNull(last?.let { JSONObject(it.toString()).put("tMs", 0) }) + after.map { it.put("tMs", it.getLong("tMs") - cut) }))
    }
    putFades(layer, fades)
    if (layer.getString("type") == "text") {
        val anim = layer.optJSONObject("animation")
        if (anim != null && anim.optString("in", "none") != "none") {
            if (cut < anim.optLong("durationMs", 400)) throw split(layer, "start")
            anim.put("in", "none") // it already played before the cut
        }
    } else {
        for (holder in listOfNotNull(layer.optJSONObject("geometry"), layer.optJSONObject("mask"))) {
            val keys = holder.getJSONArray("keyframes").objects()
            val after = keys.filter { it.getLong("tMs") > cut }
            val last = keys.lastOrNull { it.getLong("tMs") <= cut }
            if (last != null && after.isNotEmpty() && last.getLong("tMs") < cut && last.optString("ease") != "hold" &&
                listOf("x", "y", "w", "h", "opacity").any { last.optDouble(it, 1.0) != after[0].optDouble(it, 1.0) }
            ) throw split(layer, "start")
            holder.put("keyframes", JSONArray(listOfNotNull(last?.let { JSONObject(it.toString()).put("tMs", 0) }) + after.map { it.put("tMs", it.getLong("tMs") - cut) }))
        }
        layer.optJSONObject("slot")?.optJSONObject("source")?.let { it.put("inMs", it.getLong("inMs") + cut) }
    }
    layer.put("startMs", start)
}

/** End [layer] at [end] without changing what it shows up to there. */
private fun trimTail(layer: JSONObject, end: Long) {
    val length = end - layer.getLong("startMs")
    val kept = uses(layer).filter { it.getLong("fromMs") < length }
    if (kept.any { it.getLong("toMs") > length }) throw split(layer, "end")
    val faded = uses(layer).isNotEmpty()
    val tracks = layer.optJSONObject("tracks")
    for (prop in tracks?.keys()?.asSequence()?.toList().orEmpty()) {
        if (faded && prop == "opacity") continue
        if (tracks!!.getJSONArray(prop).objects().any { it.getLong("tMs") > length }) throw split(layer, "end")
    }
    putFades(layer, kept)
    if (layer.getString("type") == "text") {
        val anim = layer.optJSONObject("animation")
        if (anim != null && anim.optString("out", "none") != "none") {
            // an exit is anchored to the layer's end: one that would only start after the cut never showed
            if (layer.getLong("endMs") - end < anim.optLong("durationMs", 400)) throw split(layer, "end")
            anim.put("out", "none")
        }
    } else if (keyframes(layer).any { it.getLong("tMs") > length }) throw split(layer, "end")
    layer.put("endMs", end)
}

internal fun useTemplateSection(doc: JSONObject, op: JSONObject) {
    val name = str(op, "section")
    val music = doc.optJSONObject("music") ?: JSONObject()
    val sections = music.optJSONArray("sections")?.objects().orEmpty().sortedBy { it.getLong("startMs") }
    val index = sections.indexOfFirst { it.getString("name") == name }
    if (index < 0) throw OperationError("UNKNOWN_SECTION", "This Reel has no section with that name.")
    val meta = doc.getJSONObject("meta")
    val start = sections[index].getLong("startMs")
    val end = minOf(sections.getOrNull(index + 1)?.getLong("startMs") ?: Long.MAX_VALUE, meta.getLong("durationMs"))
    if (end <= start) throw OperationError("OUT_OF_RANGE", "That section is empty.")
    val over = layersOf(doc).filter { it.getLong("startMs") < end && it.getLong("endMs") > start }
    val regions = over.filter { it.getString("type") == "video_region" }.map { it.getJSONObject("slot").getString("slotId") }.toSet()
    // a cut-out whose shot is gone goes with it
    val kept = over.filter { la -> la.optJSONObject("cutout")?.optString("continues")?.let { it in regions } ?: true }
    val beats = music.optJSONArray("beatsMs")?.let { b -> (0 until b.length()).map(b::getLong) }.orEmpty()
    val newIndex = beats.indices.filter { beats[it] in start until end }.withIndex().associate { (n, i) -> i to n }
    for (la in kept) {
        val (oldStart, oldEnd) = la.getLong("startMs") to la.getLong("endMs")
        if (la.has("timeMap") && (oldStart < start || oldEnd > end)) throw split(la, if (oldStart < start) "start" else "end")
        if (oldStart < start) trimHead(la, start)
        if (oldEnd > end) trimTail(la, end)
        if (la.getString("type") == "video_region") {
            if (la.getLong("startMs") != oldStart || la.getLong("endMs") != oldEnd) source(la)?.remove("stabilize")
            fitSource(la)
        }
        la.put("startMs", la.getLong("startMs") - start).put("endMs", la.getLong("endMs") - start)
        for (key in listOf("startBeat", "endBeat")) {
            if (la.has(key)) newIndex[la.getInt(key)]?.let { la.put(key, it) } ?: la.remove(key)
        }
    }
    val ids = kept.map { it.getString("id") }.toSet()
    doc.put("layers", JSONArray(kept))
    doc.optJSONArray("warnings")?.let { w -> doc.put("warnings", JSONArray(w.objects().filter { !it.has("layerId") || it.getString("layerId") in ids })) }
    meta.put("durationMs", end - start)
    if (doc.has("music") && !doc.isNull("music")) {
        music.put("offsetMs", music.optLong("offsetMs", 0) + start)
        music.put("beatsMs", JSONArray(beats.filter { it in start until end }.map { it - start }))
        music.put("sections", JSONArray().put(JSONObject().put("name", name).put("startMs", 0)))
    }
}
