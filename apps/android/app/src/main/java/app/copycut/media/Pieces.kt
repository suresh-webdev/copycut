package app.copycut.media

import app.copycut.data.ApiException
import org.json.JSONObject

/** Extra footage kept around each piece (ms): frame-exact cuts never land on the piece's edge. */
const val PIECE_HANDLE_MS = 500L

/** One clip's piece for a render (ADR 0005): the single continuous range of the original that
 *  covers every moment the project uses from it. `key` is the asset's uri (its content key). */
data class Piece(val assetId: String, val key: String, val startMs: Long, val endMs: Long)

/**
 * Pure: the pieces a project needs, one per used clip (continuity: one asset, one continuous
 * interval each — never stitched). Ranges are widened by [handleMs] and clamped to the clip.
 * Matte frames get their colour from the original, so reserve its matching source interval.
 */
fun piecesFor(project: JSONObject, handleMs: Long = PIECE_HANDLE_MS): List<Piece> {
    val assets = project.optJSONArray("assets") ?: return emptyList()
    val byId = (0 until assets.length()).map { assets.getJSONObject(it) }.associateBy { it.getString("id") }
    val ranges = linkedMapOf<String, LongArray>()
    val layers = project.getJSONArray("layers")
    for (i in 0 until layers.length()) {
        val src = layers.getJSONObject(i).optJSONObject("slot")?.optJSONObject("source") ?: continue
        val asset = byId[src.getString("assetId")] ?: continue
        val parent = asset.optJSONObject("derivedFrom")
        if (parent != null && !asset.has("matteFrames")) continue // self-contained alpha has its own colour
        val id = parent?.getString("assetId") ?: asset.getString("id")
        if (id !in byId) continue
        val r = ranges.getOrPut(id) { longArrayOf(Long.MAX_VALUE, 0) }
        // The renderer rounds the nonnegative matte origin separately from its selected frames.
        val start = parent?.getLong("offsetMs") ?: src.getLong("inMs")
        val end = (parent?.getLong("offsetMs") ?: 0L) + src.getLong("outMs")
        r[0] = minOf(r[0], start)
        r[1] = maxOf(r[1], end)
    }
    return ranges.map { (id, r) ->
        val a = byId.getValue(id)
        Piece(id, a.getString("uri"), maxOf(0, r[0] - handleMs), minOf(a.getLong("durationMs"), r[1] + handleMs))
    }
}

/** The piece upload carries source clips, not the separate mask/alpha inputs. */
internal fun checkPieceRenderSupported(project: JSONObject) {
    val assets = project.optJSONArray("assets") ?: return
    val derived = (0 until assets.length()).map { assets.getJSONObject(it) }
        .filter { it.has("derivedFrom") }.map { it.getString("id") }.toSet()
    if (derived.isEmpty()) return
    val layers = project.getJSONArray("layers")
    for (i in 0 until layers.length()) {
        val source = layers.getJSONObject(i).optJSONObject("slot")?.optJSONObject("source")
        val assetId = source?.optString("assetId") ?: continue
        if (assetId in derived) {
            throw ApiException("This edit uses a cutout mask that this preview and export path can’t include. Your clips weren’t uploaded.")
        }
    }
}
