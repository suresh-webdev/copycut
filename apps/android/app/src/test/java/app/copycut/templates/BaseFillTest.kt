package app.copycut.templates

import app.copycut.render.planFor
import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BaseFillTest {
    private val files = File("../../../templates").listFiles { f -> f.extension == "json" }!!.sortedBy { it.name }
    private val clips = listOf(
        OwnClip("a", 12_000, 1920, 1080, 30.0), OwnClip("b", 7_000, 1080, 1920, 30.0), OwnClip("c", 40_000, 3840, 2160, 60.0),
    )

    private fun sources(project: JSONObject): List<Pair<JSONObject, JSONObject>> {
        val layers = project.getJSONArray("layers")
        return (0 until layers.length()).map(layers::getJSONObject)
            .mapNotNull { layer -> layer.optJSONObject("slot")?.optJSONObject("source")?.let { layer to it } }
    }

    /** The continuity rule on every template: one clip, one stretch inside it, as long as the shot. */
    @Test
    fun everyShotIsOneStretchOfOneClip() {
        for (file in files) {
            val out = baseFill(JSONObject(file.readText()), clips, "proj_test")
            assertEquals(file.name, out.shots, out.filled)
            assertEquals("project", out.project.getString("kind"))
            for ((layer, source) in sources(out.project)) {
                val clip = clips[source.getString("assetId").removePrefix("clip_").toInt() - 1]
                val length = source.getLong("outMs") - source.getLong("inMs")
                assertEquals(layer.getLong("endMs") - layer.getLong("startMs"), length)
                assertTrue(source.getLong("inMs") >= 0 && source.getLong("outMs") <= clip.durationMs)
                assertTrue(!layer.has("cutout"))
            }
            planFor(out.project) // the phone renderer reads it
        }
    }

    @Test
    fun linkedShotsStayOnOneClip() {
        val out = baseFill(JSONObject(File("../../../templates/travel_v10.json").readText()), clips, "p")
        val bySlot = sources(out.project).associate { (layer, source) -> layer.getJSONObject("slot").getString("slotId") to source.getString("assetId") }
        val links = sources(out.project).mapNotNull { (layer, _) ->
            val slot = layer.getJSONObject("slot")
            slot.optString("sameClipAs").takeIf { it.isNotEmpty() }?.let { slot.getString("slotId") to it }
        }
        assertTrue(links.isNotEmpty())
        links.forEach { (slot, first) -> assertEquals(bySlot[first], bySlot[slot]) }
    }

    @Test
    fun musicIsWhatTheRendererPlays() {
        val out = baseFill(JSONObject(File("../../../templates/travel_v10.json").readText()), clips, "p")
        val plan = planFor(withMusic(out.project, "content://song", 10_000))
        assertEquals("content://song", plan.music!!.uri)
    }

    @Test
    fun aShotLongerThanEveryClipIsLeftEmpty() {
        val out = baseFill(JSONObject(File("../../../templates/himachal_v1.json").readText()), listOf(OwnClip("a", 200, 1920, 1080, 30.0)), "p")
        assertTrue(out.filled < out.shots)
        sources(out.project).forEach { (layer, _) -> assertTrue(layer.getLong("endMs") - layer.getLong("startMs") <= 200) }
    }
}
