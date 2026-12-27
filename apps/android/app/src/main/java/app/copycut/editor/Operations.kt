package app.copycut.editor

import kotlin.math.floor
import org.json.JSONArray
import org.json.JSONObject

/** The operation is malformed or cannot apply. `code` is safe to log; the message is for the user. */
class OperationError(val code: String, message: String) : Exception(message)

private const val MAX_TEXT_LEN = 500
private val STYLE_FIELDS = setOf("fontFamily", "weight", "sizeRel", "color", "letterSpacing", "align")
private val AUTO_LOOKS = setOf("golden_warm", "lush_vivid", "muted_film", "clean_airy", "night")
private const val COLOR_LOOK = "cinematic"
private const val ALL_LAYERS = "all"

/**
 * The editor's operations on the phone: `copycut_schema/operations.py` in Kotlin, so a Reel made
 * here is edited here, with no server. Returns a new project; `doc` is never changed. MUST do what
 * the Python does for each operation it has (the unit test holds cases worked by the Python).
 * snap_to_beat and use_template_section are in `TimingOperations.kt`. Not here: apply_preset /
 * remove_preset (the phone has no preset registry; the only presets it writes are the editor's fades).
 */
fun applyOperation(doc: JSONObject, op: JSONObject): JSONObject {
    if (doc.optString("kind") != "project") throw OperationError("NOT_A_PROJECT", "This is a template, not a Reel.")
    val result = JSONObject(doc.toString())
    when (op.optString("op")) {
        "edit_text" -> editText(result, op)
        "set_text_style" -> setTextStyle(result, op)
        "set_crop" -> setCrop(result, op)
        "swap_source" -> swapSource(result, op)
        "slide_interval" -> slideInterval(result, op)
        "set_transition" -> setTransition(result, op)
        "remove_slot" -> removeSlot(result, op)
        "reorder_slots" -> reorderSlots(result, op)
        "add_clip" -> addClip(result, op)
        "set_color_strength" -> setColorStrength(result, op)
        "snap_to_beat" -> snapToBeat(result, op)
        "use_template_section" -> useTemplateSection(result, op)
        "set_music" -> setMusic(result, op)
        "apply_preset", "remove_preset" -> throw OperationError("NOT_ON_PHONE", "This tool is not in the app yet.")
        else -> throw OperationError("UNKNOWN_OPERATION", "Unknown edit.")
    }
    checkSources(result)
    return result
}

internal fun bad(what: String): Nothing = throw OperationError("BAD_OPERATION", what)

internal fun JSONArray.objects(): List<JSONObject> = (0 until length()).map(::getJSONObject)

internal fun layersOf(doc: JSONObject): List<JSONObject> = doc.getJSONArray("layers").objects()

internal fun str(op: JSONObject, key: String): String = op.opt(key) as? String ?: bad("'$key' is missing")

internal fun whole(op: JSONObject, key: String): Long = when (val v = op.opt(key)) {
    is Int -> v.toLong()
    is Long -> v
    else -> bad("'$key' is missing")
}

internal fun layer(doc: JSONObject, id: String, type: String): JSONObject {
    val found = layersOf(doc).firstOrNull { it.getString("id") == id }
        ?: throw OperationError("UNKNOWN_LAYER", "That part of the Reel is no longer there.")
    if (found.getString("type") != type) throw OperationError("WRONG_LAYER_TYPE", "This edit does not fit that part of the Reel.")
    return found
}

internal fun length(layer: JSONObject): Long = layer.getLong("endMs") - layer.getLong("startMs")

internal fun source(layer: JSONObject): JSONObject? = layer.getJSONObject("slot").optJSONObject("source")

internal fun linkedCutouts(doc: JSONObject, slotId: String): List<JSONObject> =
    layersOf(doc).filter { it.optJSONObject("cutout")?.optString("continues") == slotId }

internal fun frameMs(frame: Long, fps: Double): Long = floor(frame * 1000 / fps + 0.5).toLong()

internal fun msFrame(ms: Long, fps: Double): Long = floor(ms * fps / 1000 + 0.5).toLong()

/** The other text layers that are this text drawn again (its glow, its outline). */
private fun drawnAgain(doc: JSONObject, layer: JSONObject): List<JSONObject> {
    fun at(l: JSONObject) = l.optJSONObject("position")?.let { it.optDouble("x") to it.optDouble("y") }
    return layersOf(doc).filter {
        it !== layer && it.getString("type") == "text" && it.getString("text") == layer.getString("text") &&
            at(it) == at(layer) && it.getLong("startMs") == layer.getLong("startMs") && it.getLong("endMs") == layer.getLong("endMs")
    }
}

private fun editText(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "text")
    if (!layer.optBoolean("editable", true)) throw OperationError("NOT_EDITABLE", "This text is part of the template.")
    val text = str(op, "text")
    if (text.length > MAX_TEXT_LEN) throw OperationError("TEXT_TOO_LONG", "Text can be up to $MAX_TEXT_LEN characters.")
    (drawnAgain(doc, layer) + layer).forEach { it.put("text", text) }
}

private fun setTextStyle(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "text")
    if (!layer.optBoolean("editable", true)) throw OperationError("NOT_EDITABLE", "This text is part of the template.")
    val style = op.optJSONObject("style") ?: bad("'style' is missing")
    val fields = style.keys().asSequence().toList()
    if (fields.isEmpty() || fields.any { it !in STYLE_FIELDS }) bad("'style' has no or unknown fields")
    val own = layer.getJSONObject("style")
    for (drawn in drawnAgain(doc, layer)) {
        // only what the copy shares with the text: a glow of another colour keeps its own
        val theirs = drawn.getJSONObject("style")
        fields.filter { theirs.opt(it)?.toString() == own.opt(it)?.toString() }.forEach { theirs.put(it, style.get(it)) }
    }
    fields.forEach { own.put(it, style.get(it)) }
}

private fun setCrop(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "video_region")
    val source = source(layer) ?: throw OperationError("SLOT_EMPTY", "This shot has no video to reframe.")
    if (!op.has("crop")) bad("'crop' is required")
    source.remove("stabilize")
    if (op.isNull("crop")) {
        source.remove("crop")
        return
    }
    val crop = op.optJSONObject("crop") ?: bad("'crop' must be an object or null")
    val v = listOf("x", "y", "w", "h").map { (crop.opt(it) as? Number)?.toDouble() ?: Double.NaN }
    val (x, y, w, h) = v
    if (v.any { it.isNaN() } || x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > 1.0001 || y + h > 1.0001) {
        throw OperationError("OUT_OF_RANGE", "The frame must stay inside the video.")
    }
    source.put("crop", JSONObject().put("x", x).put("y", y).put("w", w).put("h", h))
}

private fun swapSource(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "video_region")
    val inMs = whole(op, "inMs")
    if (inMs < 0) bad("'inMs' must be >= 0")
    val source = JSONObject().put("assetId", str(op, "assetId")).put("inMs", inMs).put("outMs", inMs + length(layer))
    op.optJSONObject("crop")?.let { source.put("crop", it) }
    layer.getJSONObject("slot").put("source", source)
    // cut-outs of the old footage no longer belong to this shot
    linkedCutouts(doc, layer.getJSONObject("slot").getString("slotId")).forEach { it.getJSONObject("slot").put("source", JSONObject.NULL) }
}

private fun slideInterval(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "video_region")
    val delta = whole(op, "deltaMs")
    if (source(layer) == null) throw OperationError("SLOT_EMPTY", "This shot has no video to move.")
    // linked cut-outs are the same footage at the same moment: they move with their shot
    val assets = assetsOf(doc)
    for (target in listOf(layer) + linkedCutouts(doc, layer.getJSONObject("slot").getString("slotId"))) {
        val source = source(target) ?: continue
        // a cut-out made on the phone has mattes for its own moment only: moved off them it is
        // left out (to be cut out again), not a reason to refuse the move
        val matte = assets[source.getString("assetId")]?.takeIf { target !== layer && it.has("matteFrames") }
        if (matte != null && (source.getLong("inMs") + delta < 0 || source.getLong("outMs") + delta > matte.optLong("durationMs", 0))) {
            target.getJSONObject("slot").put("source", JSONObject.NULL)
            continue
        }
        if (source.getLong("inMs") + delta < 0) throw OperationError("OUT_OF_RANGE", "The video does not start that early.")
        source.put("inMs", source.getLong("inMs") + delta).put("outMs", source.getLong("outMs") + delta)
        if (delta != 0L) source.remove("stabilize")
    }
}

/** What `expand_presets` writes for a clip's fade_in / fade_out presets (opacity is 1 at rest). */
internal fun fadeOpacity(uses: List<JSONObject>): JSONArray? {
    val windows = uses.filter { it.getString("name") in setOf("fade_in", "fade_out") }.sortedBy { it.getLong("fromMs") }
    if (windows.isEmpty()) return null
    val keys = mutableListOf<JSONObject>()
    if (windows.first().getLong("fromMs") > 0) keys += JSONObject().put("tMs", 0).put("v", 1.0).put("ease", "hold")
    for (w in windows) {
        val up = w.getString("name") == "fade_in"
        if (keys.lastOrNull()?.optLong("tMs", -1) != w.getLong("fromMs")) {
            keys.lastOrNull()?.takeIf { keys.size > 1 }?.put("ease", "hold")
            keys += JSONObject().put("tMs", w.getLong("fromMs")).put("v", if (up) 0.0 else 1.0)
        }
        keys += JSONObject().put("tMs", w.getLong("toMs")).put("v", if (up) 1.0 else 0.0)
    }
    return JSONArray(keys)
}

private fun sameKeys(a: JSONArray?, b: JSONArray?): Boolean {
    fun plain(k: JSONArray?) = k?.objects()?.map { it.getLong("tMs") to it.getDouble("v") }
    return plain(a) == plain(b)
}

private fun setTransition(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "video_region")
    val side = op.optString("side", "in")
    if (side != "in" && side != "out") bad("'side' must be 'in' or 'out'")
    val transition = op.optJSONObject("transition") ?: bad("'transition' is missing")
    val kind = transition.optString("type", "cut")
    if (kind !in setOf("cut", "fade", "dip_to_black")) bad("unknown transition")
    val before = layer.optJSONArray("presets")?.objects().orEmpty()
    val tracks = layer.optJSONObject("tracks")
    // an opacity the template animates in its own way is not ours to replace with a fade
    if (!sameKeys(tracks?.optJSONArray("opacity"), fadeOpacity(before))) {
        throw OperationError("TEMPLATE_EDIT", "This shot's fade is part of the template's edit.")
    }
    val name = "fade_$side"
    val uses = before.filter { it.getString("name") != name }.toMutableList()
    if (kind != "cut") {
        val length = length(layer)
        val d = transition.optLong("durationMs", 300).coerceIn(1, length)
        uses += JSONObject().put("name", name).put("fromMs", if (side == "in") 0 else length - d).put("toMs", if (side == "in") d else length)
    }
    val fades = uses.filter { it.getString("name").startsWith("fade_") }
    if (fades.size == 2 && fades.minOf { it.getLong("toMs") } > fades.maxOf { it.getLong("fromMs") }) {
        throw OperationError("PRESET_OVERLAP", "The fade in and the fade out would overlap. Make one shorter.")
    }
    if (uses.isEmpty()) layer.remove("presets") else layer.put("presets", JSONArray(uses))
    val opacity = fadeOpacity(uses)
    when {
        opacity != null -> layer.put("tracks", (tracks ?: JSONObject()).put("opacity", opacity))
        tracks != null -> {
            tracks.remove("opacity")
            if (tracks.length() == 0) layer.remove("tracks")
        }
    }
}

private fun setMusic(doc: JSONObject, op: JSONObject) {
    if (!op.has("assetId")) bad("'assetId' is required (null removes the music)")
    val id = if (op.isNull("assetId")) JSONObject.NULL else op.opt("assetId") as? String ?: bad("'assetId' must be a string or null")
    doc.put("music", (doc.optJSONObject("music") ?: JSONObject()).put("assetId", id))
}

private fun removeSlot(doc: JSONObject, op: JSONObject) {
    val layer = layer(doc, str(op, "layerId"), "video_region")
    val gone = (listOf(layer) + linkedCutouts(doc, layer.getJSONObject("slot").getString("slotId"))).map { it.getString("id") }.toSet()
    doc.put("layers", JSONArray(layersOf(doc).filter { it.getString("id") !in gone }))
    doc.optJSONArray("warnings")?.let { w -> doc.put("warnings", JSONArray(w.objects().filter { it.optString("layerId") !in gone })) }
}

internal fun assetsOf(doc: JSONObject): Map<String, JSONObject> =
    doc.optJSONArray("assets")?.objects().orEmpty().associateBy { it.getString("id") }

/** Point the shot's cut-outs at the moment of its new footage, or empty them to be cut out again. */
private fun relinkCutouts(doc: JSONObject, layer: JSONObject) {
    val assets = assetsOf(doc)
    val source = source(layer)
    for (cut in linkedCutouts(doc, layer.getJSONObject("slot").getString("slotId"))) {
        val cutSrc = source(cut) ?: continue
        val cutAsset = assets[cutSrc.getString("assetId")]
        val parent = cutAsset?.optJSONObject("derivedFrom")
        val parentId = parent?.getString("assetId") ?: cutSrc.getString("assetId")
        if (source != null && parentId == source.getString("assetId")) {
            val inMs = source.getLong("inMs") + cut.getLong("startMs") - layer.getLong("startMs") - (parent?.optLong("offsetMs", 0) ?: 0)
            val duration = cutAsset?.optLong("durationMs", -1)?.takeIf { it >= 0 } ?: (inMs + length(cut))
            if (inMs >= 0 && inMs + length(cut) <= duration) {
                if (cutSrc.getLong("inMs") != inMs) cutSrc.remove("stabilize")
                cutSrc.put("inMs", inMs).put("outMs", inMs + length(cut))
                continue
            }
        }
        cut.getJSONObject("slot").put("source", JSONObject.NULL)
    }
}

private fun reorderSlots(doc: JSONObject, op: JSONObject) {
    val ids = op.optJSONArray("layerIds")?.let { a -> (0 until a.length()).map { a.opt(it) as? String ?: bad("'layerIds' holds layer ids") } }
        ?: bad("'layerIds' is missing")
    if (ids.size < 2 || ids.toSet().size != ids.size) bad("'layerIds' needs two or more different layer ids")
    val layers = ids.map { layer(doc, it, "video_region") }
    if (layers.any { it.has("cutout") }) throw OperationError("WRONG_LAYER_TYPE", "A cut-out follows its shot. Swap the shots.")
    val slots = layers.sortedWith(compareBy({ it.getLong("startMs") }, { it.getString("id") }))
    val sources = layers.map { l -> source(l)?.let { JSONObject(it.toString()) } }
    val assets = assetsOf(doc)
    for ((slot, moved) in slots.zip(sources)) {
        if (moved != null) {
            moved.remove("stabilize") // its crop margin was worked out for the old place
            moved.put("outMs", moved.getLong("inMs") + length(slot))
            val duration = assets[moved.getString("assetId")]?.optLong("durationMs", -1) ?: -1
            if (duration >= 0 && moved.getLong("outMs") > duration) {
                throw OperationError("OUT_OF_RANGE", "One of these videos is too short for the other shot.")
            }
        }
        slot.getJSONObject("slot").put("source", moved ?: JSONObject.NULL)
    }
    slots.forEach { relinkCutouts(doc, it) }
}

private fun addClip(doc: JSONObject, op: JSONObject) {
    val assetId = str(op, "assetId")
    val inMs = whole(op, "inMs")
    val outMs = whole(op, "outMs")
    if (inMs < 0 || outMs <= inMs) bad("need 0 <= inMs < outMs")
    if (assetsOf(doc)[assetId]?.optBoolean("alpha", false) == true) throw OperationError("ASSET_KIND", "A cut-out cannot be added as a clip.")
    val meta = doc.getJSONObject("meta")
    val fps = meta.getDouble("fps")
    val frames = msFrame(outMs - inMs, fps)
    if (frames < 1) throw OperationError("OUT_OF_RANGE", "The clip must be at least one frame long.")
    val start = meta.getLong("durationMs")
    val end = frameMs(msFrame(start, fps) + frames, fps)
    val taken = layersOf(doc).flatMap { listOfNotNull(it.getString("id"), it.optJSONObject("slot")?.optString("slotId")) }.toSet()
    val id = generateSequence(1) { it + 1 }.map { "added_%02d".format(it) }.first { it !in taken }
    val key = JSONObject().put("tMs", 0).put("x", 0).put("y", 0).put("w", 1).put("h", 1)
    doc.getJSONArray("layers").put(
        JSONObject().put("id", id).put("type", "video_region").put("startMs", start).put("endMs", end).put("zIndex", 0)
            .put("geometry", JSONObject().put("keyframes", JSONArray().put(key)).put("fit", "cover"))
            .put("slot", JSONObject().put("slotId", id).put("source", JSONObject().put("assetId", assetId).put("inMs", inMs).put("outMs", inMs + end - start)))
            .put("effects", JSONArray()),
    )
    meta.put("durationMs", end)
}

private fun setColorStrength(doc: JSONObject, op: JSONObject) {
    val target = str(op, "layerId")
    val strength = (op.opt("strength") as? Number)?.toDouble() ?: bad("'strength' is missing")
    if (strength !in 0.0..1.0) throw OperationError("OUT_OF_RANGE", "Strength is between 0 and 1.")
    val layers = if (target == ALL_LAYERS) {
        layersOf(doc).filter { it.getString("type") == "video_region" }
    } else {
        layer(doc, target, "video_region").let { listOf(it) + linkedCutouts(doc, it.getJSONObject("slot").getString("slotId")) }
    }
    for (la in layers) {
        val effects = la.optJSONArray("effects")?.objects().orEmpty()
        val auto = effects.firstOrNull { it.getString("type") == "color_grade" && it.optJSONObject("params")?.optString("look") in AUTO_LOOKS }
        if (auto != null) {
            // the grader's own look: the slider sets its strength; 0 keeps it so it can come back
            auto.getJSONObject("params").put("strength", strength)
            continue
        }
        val kept = effects.filter { it.getString("type") != "color_grade" }.toMutableList()
        if (strength > 0) {
            val grade = JSONObject().put("type", "color_grade").put("params", JSONObject().put("look", COLOR_LOOK).put("strength", strength))
            kept.add(if (kept.firstOrNull()?.getString("type") == "color_correct") 1 else 0, grade)
        }
        la.put("effects", JSONArray(kept))
    }
}

/**
 * The continuity rule on the result (`validate.py`): every filled shot is one stretch of one
 * video of the project, as long as the shot (within a frame) and inside that video.
 */
private fun checkSources(doc: JSONObject) {
    val assets = assetsOf(doc)
    val frame = 1000.0 / doc.getJSONObject("meta").getDouble("fps")
    for (layer in layersOf(doc).filter { it.getString("type") == "video_region" }) {
        val source = source(layer) ?: continue
        val asset = assets[source.getString("assetId")] ?: throw OperationError("UNKNOWN_ASSET", "That video is not part of this Reel.")
        if (asset.optString("kind") != "video" || asset.optBoolean("alpha", false) != layer.has("cutout")) {
            throw OperationError("ASSET_KIND", "That file cannot fill this shot.")
        }
        val (inMs, outMs) = source.getLong("inMs") to source.getLong("outMs")
        val duration = asset.optLong("durationMs", -1)
        if (inMs < 0 || Math.abs((outMs - inMs) - length(layer)) > frame + 0.5 || (duration >= 0 && outMs > duration)) {
            throw OperationError("OUT_OF_RANGE", "The video is too short for this shot from there.")
        }
    }
}
