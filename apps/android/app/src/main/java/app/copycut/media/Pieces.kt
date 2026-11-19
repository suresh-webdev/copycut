package app.copycut.media

import org.json.JSONObject

/** Extra footage kept around each piece (ms): frame-exact cuts never land on the piece's edge. */
const val PIECE_HANDLE_MS = 500L

/** One clip's piece for a render (ADR 0005): the single continuous range of the original that
 *  covers every moment the project uses from it. `key` is the asset's uri (its content key). */
data class Piece(val assetId: String, val key: String, val startMs: Long, val endMs: Long)

/**
 * Pure: the pieces a project needs, one per used clip (continuity: one asset, one continuous
 * interval each — never stitched). Ranges are widened by [handleMs] and clamped to the clip.
 * Assets derived from another (cut-outs) are not pieces: they come from their parent.
 */
fun piecesFor(project: JSONObject, handleMs: Long = PIECE_HANDLE_MS): List<Piece> {
    val assets = project.optJSONArray("assets") ?: return emptyList()
    val byId = (0 until assets.length()).map { assets.getJSONObject(it) }.associateBy { it.getString("id") }
    val ranges = linkedMapOf<String, LongArray>()
    val layers = project.getJSONArray("layers")
    for (i in 0 until layers.length()) {
        val src = layers.getJSONObject(i).optJSONObject("slot")?.optJSONObject("source") ?: continue
        val asset = byId[src.getString("assetId")] ?: continue
        if (asset.has("derivedFrom")) continue
        val r = ranges.getOrPut(asset.getString("id")) { longArrayOf(Long.MAX_VALUE, 0) }
        r[0] = minOf(r[0], src.getLong("inMs"))
        r[1] = maxOf(r[1], src.getLong("outMs"))
    }
    return ranges.map { (id, r) ->
        val a = byId.getValue(id)
        Piece(id, a.getString("uri"), maxOf(0, r[0] - handleMs), minOf(a.getLong("durationMs"), r[1] + handleMs))
    }
}
