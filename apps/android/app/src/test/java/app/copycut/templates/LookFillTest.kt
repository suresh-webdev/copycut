package app.copycut.templates

import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LookFillTest {
    private val repo = File("../../..")
    private val template = JSONObject(File(repo, "templates/travel_v10.json").readText())
    private val refs = File(repo, "templates/travel_v10.npz").inputStream().use(::readVectors)

    @Test
    fun linesAreTheMatchers() {
        val config = File(repo, "engine/footage/src/copycut_footage/match_config.toml").readText()
        fun value(key: String) = Regex("(?m)^$key\\s*=\\s*([0-9.]+)").find(config)!!.groupValues[1].toDouble()
        assertEquals(value("unsuitable_look"), UNSUITABLE_LOOK, 0.0)
        assertEquals(value("unjudged_ms"), UNJUDGED_MS.toDouble(), 0.0)
        assertEquals(value("start_share"), START_SHARE, 0.0)
    }

    @Test
    fun referenceVectorsAreRead() {
        assertEquals(78, refs.size)
        val v = refs.getValue("sunset_start")
        assertEquals(768, v.size)
        assertEquals(1.0, v.sumOf { it.toDouble() * it }, 1e-3)
    }

    /** Shots that want the same scene share it; none is pushed onto footage that does not suit it. */
    @Test
    fun reuseNeverSendsAShotToUnsuitableFootage() {
        val blank = FloatArray(768).also { it[0] = 1f }
        val scene = refs.getValue("sunset_mid")
        val same = refs.keys.associateWith { scene } // every shot wants the one scene
        val looks = listOf(List(20) { blank }, List(4) { scene })
        val clips = listOf(OwnClip("a", 20_000, 1920, 1080, 30.0), OwnClip("b", 4_000, 1920, 1080, 30.0))
        val out = lookFill(template, clips, looks, same, "p")
        assertEquals(out.judged, out.suitable)
        shotsOf(out.project).filter { it.getLong("endMs") - it.getLong("startMs") in 100..4_000 }.forEach {
            assertEquals("clip_2", it.getJSONObject("slot").getJSONObject("source").getString("assetId"))
        }
    }

    @Test
    fun autoPickTakesTheVideosThatLookLikeTheTemplateAndNoOthers() {
        val blank = FloatArray(768).also { it[0] = 1f }
        val looks = listOf(List(5) { blank }, listOf(blank, refs.getValue("sunset_mid")), List(3) { blank }, listOf(refs.getValue("birds_mid")))
        val picked = autoPick(template, looks, refs)
        assertEquals(setOf(1, 3), picked.toSet())
        assertTrue(autoPick(template, listOf(List(5) { blank }), refs).isEmpty())
    }

    @Test
    fun galleryRanksOlderClipsAndSkipsUnreadableSamples() {
        val weak = listOf(FloatArray(768))
        val looks = listOf(emptyList<FloatArray>()) + List(15) { weak } + listOf(listOf(refs.getValue("sunset_mid")))
        val picked = autoPick(template, looks, refs, allowWeak = true)
        assertEquals(16, picked.first())
        assertEquals(8, picked.size)
        assertTrue(0 !in picked)
        assertEquals(listOf(0), autoPick(template, listOf(weak), refs, allowWeak = true))
    }

    /** A clip whose second n looks exactly like one shot is where that shot is taken from. */
    @Test
    fun eachShotGoesWhereTheFootageLooksLikeIt() {
        val shots = shotsOf(projectWith(template, emptyList(), "p"))
        val two = shots.filter { it.getLong("endMs") - it.getLong("startMs") >= 400 }.take(2).map { it.getJSONObject("slot").getString("slotId") }
        val blank = FloatArray(768).also { it[0] = 1f }
        // clip 1: nothing like the Reel; clip 2: the first shot's look at 4-6 s, the second's at 9-11 s
        val looks = listOf(
            List(20) { blank },
            List(20) { n -> if (n in 4..6) refs.getValue("${two[0]}_mid") else if (n in 9..11) refs.getValue("${two[1]}_mid") else blank },
        )
        val clips = listOf(OwnClip("a", 20_000, 1920, 1080, 30.0), OwnClip("b", 20_000, 1920, 1080, 30.0))
        val out = lookFill(template, clips, looks, refs, "p")
        assertEquals(out.shots, out.filled)
        val picked = shotsOf(out.project).associate { it.getJSONObject("slot").getString("slotId") to it.getJSONObject("slot").getJSONObject("source") }
        assertEquals("clip_2", picked.getValue(two[0]).getString("assetId"))
        assertTrue(picked.getValue(two[0]).getLong("inMs") in 3_000..6_000)
        assertEquals("clip_2", picked.getValue(two[1]).getString("assetId"))
        assertTrue(picked.getValue(two[1]).getLong("inMs") in 8_000..11_000)
        assertTrue(out.suitable >= 2)
        for (shot in shotsOf(out.project)) {
            val source = shot.getJSONObject("slot").getJSONObject("source")
            assertEquals(shot.getLong("endMs") - shot.getLong("startMs"), source.getLong("outMs") - source.getLong("inMs"))
            assertTrue(source.getLong("inMs") >= 0 && source.getLong("outMs") <= 20_000)
        }
    }
}
