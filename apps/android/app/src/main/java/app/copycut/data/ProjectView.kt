package app.copycut.data

import kotlin.math.roundToLong
import org.json.JSONArray
import org.json.JSONObject

/*
 * What the editor shows, read from the project JSON. This is deliberately NOT a full model of
 * the project schema (those types come from `make schema`): it holds only the fields the
 * guided editor displays. The project itself stays an opaque JSON document owned by the server.
 */

data class Crop(val x: Double, val y: Double, val w: Double, val h: Double)

data class TextItem(
    val id: String,
    val text: String,
    val startMs: Long,
    val endMs: Long,
    val editable: Boolean,
    val sizeRel: Double,
    val color: String,
    val letterSpacing: Double,
    val x: Double = 0.5, // centre of the text box, relative to the canvas
    val y: Double = 0.5,
    val scaleY: Double = 1.0, // vertical stretch of the letters (schema style.scaleY)
)

data class ClipItem(
    val id: String,
    val startMs: Long,
    val endMs: Long,
    val section: String,
    val isCutout: Boolean,
    val assetId: String?,
    val inMs: Long?,
    val fadeInMs: Int, // 0 = hard cut
    val crop: Crop?,
    val description: String,
    val warnings: List<String> = emptyList(), // server-computed notes for this clip (e.g. upscaled)
    val colorStrength: Double = 0.0, // cinematic colour look, 0 = none
) {
    val lengthMs: Long get() = endMs - startMs
}

/** [uri]: where the video is on this phone, for its small pictures; null when the project does not say. */
data class FootageItem(val id: String, val durationMs: Long, val uri: String? = null)

data class ProjectView(
    val durationMs: Long,
    val width: Int,
    val height: Int,
    val texts: List<TextItem>,
    val clips: List<ClipItem>,
    val sections: List<String>,
    val footage: List<FootageItem>,
    val fps: Int = 30,
    val beats: Int = 0, // how many beats the music carries (Beat needs some)
) {
    /** The renderer omits unfilled cut-outs rather than hiding the footage underneath. */
    val missingCutouts: Int get() = clips.count { it.isCutout && it.assetId == null }

    /** Whether Timing can move this clip by `deltaMs` and stay inside its footage. */
    fun canSlide(clip: ClipItem, deltaMs: Long): Boolean {
        val inMs = clip.inMs ?: return false
        val newIn = inMs + deltaMs
        // footage of unknown length: only the start is checked here, the server checks the end
        val duration = footage.firstOrNull { it.id == clip.assetId }?.durationMs ?: 0
        return newIn >= 0 && (duration <= 0 || newIn + clip.lengthMs <= duration)
    }
}

/**
 * Largest `sizeRel` at which this text, centred where it is, stays inside the canvas. Mirrors the
 * renderer's text box (engine/renderer TextLayer: font size = sizeRel x height, letter spacing
 * in em after every glyph plus the same padding on the left, line height 1, stretched by
 * `scaleY` about its centre). Glyph widths are
 * unknown here, so each glyph is taken as [WIDE_GLYPH_EM] wide: generous for capitals in the
 * curated sans fonts, so the guard errs on the side of keeping the text inside.
 */
fun maxTextSize(text: TextItem, spacing: Double, canvasWidth: Int, canvasHeight: Int): Double {
    val lines = text.text.split('\n')
    val glyphs = lines.maxOf { it.length }.coerceAtLeast(1)
    val ems = glyphs * (WIDE_GLYPH_EM + spacing) + spacing.coerceAtLeast(0.0)
    val room = 2 * minOf(text.x, 1 - text.x).coerceAtLeast(0.0) * canvasWidth
    val byWidth = room / (ems.coerceAtLeast(WIDE_GLYPH_EM) * canvasHeight)
    val byHeight = 2 * minOf(text.y, 1 - text.y).coerceAtLeast(0.0) / (lines.size * text.scaleY)
    return minOf(byWidth, byHeight)
}

const val WIDE_GLYPH_EM = 0.7

/** A fade length on a [stepMs] grid, then on a whole frame so the cut stays frame-exact. */
fun snapToStep(ms: Double, stepMs: Int, fps: Int): Long =
    snapToFrame(Math.round(ms / stepMs).coerceAtLeast(1) * stepMs.toDouble(), fps)

/** Nearest whole-frame time, so cuts stay frame-exact. */
fun snapToFrame(ms: Double, fps: Int): Long = (Math.round(ms * fps / 1000.0) * 1000.0 / fps).roundToLong()

fun parseProject(doc: JSONObject): ProjectView {
    val meta = doc.getJSONObject("meta")
    val sections = buildList {
        val arr = doc.optJSONObject("music")?.optJSONArray("sections")
        for (i in 0 until (arr?.length() ?: 0)) {
            val s = arr!!.getJSONObject(i)
            add(s.getString("name") to s.getLong("startMs"))
        }
    }.sortedBy { it.second }
    fun sectionAt(ms: Long): String = sections.lastOrNull { it.second <= ms }?.first ?: "clips"

    val warningsByLayer = buildMap<String, MutableList<String>> {
        val arr = doc.optJSONArray("warnings")
        for (i in 0 until (arr?.length() ?: 0)) {
            val w = arr!!.getJSONObject(i)
            val layerId = w.optString("layerId")
            if (layerId.isNotEmpty()) getOrPut(layerId) { mutableListOf() } += w.getString("message")
        }
    }

    val texts = mutableListOf<TextItem>()
    val clips = mutableListOf<ClipItem>()
    val layers = doc.getJSONArray("layers")
    for (i in 0 until layers.length()) {
        val layer = layers.getJSONObject(i)
        val start = layer.getLong("startMs")
        val end = layer.getLong("endMs")
        if (layer.getString("type") == "text") {
            val style = layer.getJSONObject("style")
            texts += TextItem(
                id = layer.getString("id"),
                text = layer.getString("text"),
                startMs = start,
                endMs = end,
                editable = layer.optBoolean("editable", true),
                sizeRel = style.getDouble("sizeRel"),
                color = style.getString("color"),
                letterSpacing = style.optDouble("letterSpacing", 0.0),
                x = layer.optJSONObject("position")?.optDouble("x", 0.5) ?: 0.5,
                y = layer.optJSONObject("position")?.optDouble("y", 0.5) ?: 0.5,
                scaleY = style.optDouble("scaleY", 1.0),
            )
            continue
        }
        if (layer.optString("type") != "video_region") continue // shape layers: drawn, not edited here
        val slot = layer.getJSONObject("slot")
        val source = slot.optJSONObject("source")
        val cropJson = source?.optJSONObject("crop")
        // a fade is a fade_in preset from the clip's start (ADR 0003)
        val presets = layer.optJSONArray("presets")
        val fadeIn = (0 until (presets?.length() ?: 0)).map { presets!!.getJSONObject(it) }
            .firstOrNull { it.optString("name") == "fade_in" && it.optInt("fromMs", -1) == 0 }
        val effects = layer.optJSONArray("effects")
        val grade = (0 until (effects?.length() ?: 0)).map { effects!!.getJSONObject(it) }
            .firstOrNull { it.optString("type") == "color_grade" }
        clips += ClipItem(
            id = layer.getString("id"),
            startMs = start,
            endMs = end,
            section = sectionAt(start),
            isCutout = layer.has("cutout"),
            assetId = source?.getString("assetId"),
            inMs = source?.getLong("inMs"),
            fadeInMs = fadeIn?.optInt("toMs", 0) ?: 0,
            crop = cropJson?.let {
                Crop(it.getDouble("x"), it.getDouble("y"), it.getDouble("w"), it.getDouble("h"))
            },
            description = slot.optJSONObject("signature")?.optString("notes").orEmpty(),
            warnings = warningsByLayer[layer.getString("id")].orEmpty(),
            colorStrength = grade?.optJSONObject("params")?.optDouble("strength", 0.0) ?: 0.0,
        )
    }

    val footage = buildList {
        val assets = doc.optJSONArray("assets")
        for (i in 0 until (assets?.length() ?: 0)) {
            val a = assets!!.getJSONObject(i)
            // audio is music, alpha assets are cut-out elements: neither can fill a normal slot
            if (a.getString("kind") == "audio" || a.optBoolean("alpha", false)) continue
            add(FootageItem(a.getString("id"), a.optLong("durationMs", 0), a.optString("uri").ifEmpty { null }))
        }
    }
    return ProjectView(
        durationMs = meta.getLong("durationMs"),
        width = meta.getInt("width"),
        height = meta.getInt("height"),
        texts = texts,
        clips = clips.sortedBy { it.startMs },
        sections = sections.map { it.first },
        footage = footage,
        fps = meta.optInt("fps", 30),
        beats = doc.optJSONObject("music")?.optJSONArray("beatsMs")?.length() ?: 0,
    )
}

/** Builders for the shared editor operations (CLAUDE.md §5.3). The server validates each one. */
object Ops {
    private fun op(name: String, layerId: String) =
        JSONObject().put("op", name).put("layerId", layerId)

    fun editText(layerId: String, text: String): JSONObject =
        op("edit_text", layerId).put("text", text)

    fun textStyle(layerId: String, sizeRel: Double, color: String, spacing: Double): JSONObject =
        op("set_text_style", layerId).put(
            "style",
            JSONObject().put("sizeRel", sizeRel).put("color", color).put("letterSpacing", spacing),
        )

    fun slide(layerId: String, deltaMs: Long): JSONObject =
        op("slide_interval", layerId).put("deltaMs", deltaMs)

    fun replace(layerId: String, assetId: String, inMs: Long): JSONObject =
        op("swap_source", layerId).put("assetId", assetId).put("inMs", inMs)

    fun transitionIn(layerId: String, fadeMs: Int): JSONObject {
        val transition = if (fadeMs > 0) {
            JSONObject().put("type", "fade").put("durationMs", fadeMs)
        } else {
            JSONObject().put("type", "cut")
        }
        return op("set_transition", layerId).put("side", "in").put("transition", transition)
    }

    fun crop(layerId: String, crop: Crop?): JSONObject = op("set_crop", layerId).put(
        "crop",
        crop?.let { JSONObject().put("x", it.x).put("y", it.y).put("w", it.w).put("h", it.h) }
            ?: JSONObject.NULL,
    )

    fun remove(layerId: String): JSONObject = op("remove_slot", layerId)

    /** Move the cut at the end of this clip to the nearest beat. */
    fun snapToBeat(layerId: String): JSONObject = op("snap_to_beat", layerId)

    /** Footage in its new order: the footage of layerIds[k] goes to the k-th of those clips. */
    fun reorder(layerIds: List<String>): JSONObject =
        JSONObject().put("op", "reorder_slots").put("layerIds", JSONArray(layerIds))

    fun addClip(assetId: String, inMs: Long, outMs: Long): JSONObject =
        JSONObject().put("op", "add_clip").put("assetId", assetId).put("inMs", inMs).put("outMs", outMs)

    /** `layerId` may be [ALL_CLIPS]. Strength 0 removes the look. */
    fun colorStrength(layerId: String, strength: Double): JSONObject =
        op("set_color_strength", layerId).put("strength", strength)

    fun useSection(section: String): JSONObject =
        JSONObject().put("op", "use_template_section").put("section", section)

    const val ALL_CLIPS = "all"
}

/**
 * Reframe: zoom into the part of the footage a slot currently shows. `zoom` >= 1; `focusX` and
 * `focusY` in 0..1 choose where inside the current framing the tighter window sits.
 */
fun zoomCrop(current: Crop?, zoom: Double, focusX: Double, focusY: Double): Crop {
    val base = current ?: Crop(0.0, 0.0, 1.0, 1.0)
    val w = base.w / zoom
    val h = base.h / zoom
    return Crop(
        x = base.x + (base.w - w) * focusX.coerceIn(0.0, 1.0),
        y = base.y + (base.h - h) * focusY.coerceIn(0.0, 1.0),
        w = w,
        h = h,
    )
}
