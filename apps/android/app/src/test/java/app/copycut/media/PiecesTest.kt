package app.copycut.media

import app.copycut.data.ApiException
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class PiecesTest {
    private fun project(): JSONObject = JSONObject(
        """
        {"assets": [
          {"id": "clip_01", "uri": "k1", "durationMs": 60000},
          {"id": "clip_02", "uri": "k2", "durationMs": 10000},
          {"id": "cut", "uri": "a.webm", "durationMs": 500, "derivedFrom": {"assetId": "clip_01", "offsetMs": 0}}
        ], "layers": [
          {"id": "a", "slot": {"source": {"assetId": "clip_01", "inMs": 40000, "outMs": 41000}}},
          {"id": "b", "slot": {"source": {"assetId": "clip_01", "inMs": 44000, "outMs": 45000}}},
          {"id": "c", "slot": {"source": {"assetId": "clip_02", "inMs": 200, "outMs": 9900}}},
          {"id": "d", "slot": {"source": {"assetId": "cut", "inMs": 0, "outMs": 500}}},
          {"id": "e", "slot": {"source": null}},
          {"id": "t", "type": "text"}
        ]}
        """,
    )

    @Test
    fun aUsedCutoutIsRejectedBeforePreparingAnUpload() {
        val doc = project()
        val failure = assertThrows(ApiException::class.java) { checkPieceRenderSupported(doc) }
        assertEquals(
            "This edit uses a cutout mask that this preview and export path can’t include. Your clips weren’t uploaded.",
            failure.message,
        )
        doc.getJSONArray("layers").getJSONObject(3).getJSONObject("slot").put("source", JSONObject.NULL)
        checkPieceRenderSupported(doc) // the unused derived asset no longer blocks the render
    }

    @Test
    fun includesTheParentRangeEvenWhenTheMatteIsItsOnlyUse() {
        val doc = project()
        val alpha = doc.getJSONArray("assets").getJSONObject(2)
        alpha.put("matteFrames", JSONObject())
        alpha.getJSONObject("derivedFrom").put("offsetMs", 10_000)
        val layer = doc.getJSONArray("layers").getJSONObject(3)
        layer.getJSONObject("slot").getJSONObject("source").put("inMs", 200)
        doc.put("layers", org.json.JSONArray().put(layer))
        assertEquals(listOf(Piece("clip_01", "k1", 10_000, 10_500)), piecesFor(doc, handleMs = 0))
    }

    @Test
    fun oneContinuousPiecePerUsedClipWithHandlesClampedToTheClip() {
        assertEquals(
            listOf(Piece("clip_01", "k1", 39_500, 45_500), Piece("clip_02", "k2", 0, 10_000)),
            piecesFor(project()),
        )
    }
}
