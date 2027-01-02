package app.copycut.templates

import org.junit.Assert.*
import org.junit.Test

class AutoEditTest {
    @Test fun musicSelectionSurvivesSaveAndLimitsAutoEdit() {
        val part = Excerpt("content://music/document/track%201", 97300, 30000)
        assertEquals(part, excerpt(part.reference()))
        assertNull(excerpt("content://track#copycut=0,30001"))
        assertNull(excerpt("content://track#copycut=-1,15000"))
        val clips = List(15) { clip(it, 60000) }
        for (ms in listOf(1000L, 7800L, 30000L)) {
            val project = autoProject(clips, emptySet(), "test", Direction(targetMs = ms))
            val duration = project.getJSONObject("meta").getLong("durationMs")
            assertTrue(duration in 1..ms)
            if (ms == 30000L) assertTrue(duration > 25000)
            withMusic(project, part.reference(), duration)
            assertEquals(part, excerpt(app.copycut.render.planFor(project).music!!.uri))
        }
    }

    private fun clip(i: Int, duration: Long) = OwnClip("content://v/$i", duration, 1080, 1920, 30.0)

    @Test fun cutsStayInsideSourcesAndMeetAtEveryBoundary() {
        for (count in 1..15) {
            val clips = List(count) { clip(it, if (it == 1) 425 else 25000) }
            val project = autoProject(clips, setOf(clips.first().uri), "proj_test")
            val plan = app.copycut.render.planFor(project)
            assertTrue(plan.frames > 0)
            val shots = shotsOf(project)
            assertEquals(count, shots.size)
            var time = 0L
            shots.forEachIndexed { i, shot ->
                assertEquals(time, shot.getLong("startMs"))
                val src = shot.getJSONObject("slot").getJSONObject("source")
                assertEquals("clip_${i + 1}", src.getString("assetId"))
                val start = src.getLong("inMs")
                val end = src.getLong("outMs")
                assertTrue(start >= 0 && end > start && end <= clips[i].durationMs)
                time += end - start
                assertEquals(time, shot.getLong("endMs"))
            }
            assertTrue(time <= 15000)
            assertEquals(time, project.getJSONObject("meta").getLong("durationMs"))
        }
    }

    @Test fun selectionIncludesDistinctSceneAndSkipsMissingFrames() {
        val samples = List(12) { listOf(floatArrayOf(1f, 0f)) } + listOf(emptyList(), listOf(floatArrayOf(0f, 1f)))
        val chosen = variedPicks(samples)
        assertEquals(8, chosen.size)
        assertTrue(13 in chosen && 12 !in chosen)
        assertEquals(chosen.sorted(), chosen)
    }

    @Test fun contrastAndExposureDistinguishBlankFromDetailedFrames() {
        val flat = frameScore(IntArray(100), 10, 0)
        val sharp = frameScore(IntArray(100) { if (it % 2 == 0) 0x333333 else 0xcccccc }, 10, 0)
        assertEquals(listOf(1), rankHighlights(listOf(flat, sharp, null)))
    }

    @Test fun timingSnapsToAccentsWithoutOverrunningSources() {
        assertEquals(listOf(500L, 1000L), accents(List(60) { if (it == 25 || it == 50) 1.0 else 0.0 }))
        assertTrue(accents(List(100) { 0.0 }).isEmpty())
        assertEquals(1000L, timedLength(500, 950, 1200, listOf(1500)))
        assertEquals(900L, timedLength(500, 950, 900, listOf(1500)))
    }

    @Test fun cinematicUsesRenderableTransitionsAndStaysWithinBounds() {
        for (n in 1..15) {
            val clips = List(n) { clip(it, 9000) }
            val direction = Direction(true, clips.associate { it.uri to 8900L }, List(29) { 500L * (it + 1) }, List(n) { 1100 })
            val project = autoProject(clips, setOf(clips.first().uri), "proj_test", direction)
            withMusic(project, "content://audio/1", project.getJSONObject("meta").getLong("durationMs"))
            val plan = app.copycut.render.planFor(project)
            assertTrue(plan.notDrawn.toString(), plan.notDrawn.isEmpty())
            val shots = shotsOf(project)
            if (n >= 5) assertTrue(shots.any { it.getString("id") == "lower_panel" })
            assertTrue(shots.first().has("presets"))
            assertEquals(2, shots.first().getJSONObject("geometry").getJSONArray("keyframes").length())
            if (n > 1) assertEquals(9000L, shots.last().getJSONObject("slot").getJSONObject("source").getLong("outMs"))
        }
    }

    @Test fun directorReordersAndTrimsUsingOriginalSampleIndices() {
        val input = List(3) { clip(it, 20000) }
        val response = org.json.JSONObject("""{"picks":[1,0,0],"order":[2,3,1],"pace":[1,2,3]}""")
        val times = List(3) { listOf(4000L, 14000L) }
        val project = directedProject(input, emptySet(), "proj_test", emptyList(), List(3) { 900 }, times, response)
        val assets = project.getJSONArray("assets")
        assertEquals(input[1].uri, assets.getJSONObject(0).getString("uri"))
        assertEquals(input[0].uri, assets.getJSONObject(2).getString("uri"))
        val last = shotsOf(project).last().getJSONObject("slot").getJSONObject("source")
        assertEquals(28000L, last.getLong("inMs") + last.getLong("outMs"))
        assertTrue(app.copycut.render.planFor(project).notDrawn.isEmpty())
        response.put("order", org.json.JSONArray("[1,1,3]"))
        assertThrows(IllegalArgumentException::class.java) {
            directedProject(input, emptySet(), "proj_test", emptyList(), List(3) { 900 }, times, response)
        }
    }
}
