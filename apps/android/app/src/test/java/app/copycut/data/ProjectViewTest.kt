package app.copycut.data

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProjectViewTest {
    private val project = JSONObject(
        """
        {"meta": {"durationMs": 3000, "width": 1080, "height": 1920},
         "music": {"sections": [{"name": "intro", "startMs": 0}, {"name": "features", "startMs": 1000}]},
         "warnings": [{"code": "UPSCALE", "layerId": "b", "message": "Enlarged 1.8x."},
                      {"code": "LOW_CONFIDENCE", "message": "Project-wide note."}],
         "assets": [{"id": "clip", "kind": "video", "durationMs": 9000},
                    {"id": "clip_cut", "kind": "video", "alpha": true},
                    {"id": "song", "kind": "audio", "durationMs": 5000}],
         "layers": [
           {"id": "b", "type": "video_region", "startMs": 1000, "endMs": 3000,
            "transitionIn": {"type": "fade", "durationMs": 200},
            "slot": {"slotId": "s2", "signature": {"notes": "Wide valley."},
                     "source": {"assetId": "clip", "inMs": 4000, "outMs": 6000,
                                "crop": {"x": 0.2, "y": 0.2, "w": 0.6, "h": 0.6}}}},
           {"id": "a", "type": "video_region", "startMs": 0, "endMs": 1000,
            "effects": [{"type": "color_grade", "params": {"look": "cinematic", "strength": 0.4}}],
            "transitionIn": {"type": "cut"}, "slot": {"slotId": "s1", "source": null}},
           {"id": "a_cut", "type": "video_region", "startMs": 500, "endMs": 1000,
            "cutout": {"subject": "person"}, "slot": {"slotId": "s3", "source": null}},
           {"id": "title", "type": "text", "startMs": 0, "endMs": 2000, "text": "GOA",
            "style": {"fontFamily": "X", "sizeRel": 0.05, "color": "#FFFFFF"}}
         ]}
        """.trimIndent(),
    )

    @Test
    fun readsClipsInTimelineOrderWithTheirSection() {
        val view = parseProject(project)
        assertEquals(listOf("a", "a_cut", "b"), view.clips.map { it.id })
        assertEquals(listOf("intro", "intro", "features"), view.clips.map { it.section })
        val b = view.clips.last()
        assertEquals(2000L, b.lengthMs)
        assertEquals(200, b.fadeInMs)
        assertEquals(4000L, b.inMs)
        assertEquals("Wide valley.", b.description)
        assertEquals(Crop(0.2, 0.2, 0.6, 0.6), b.crop)
    }

    @Test
    fun emptySlotsAndCutoutsAreMarked() {
        val view = parseProject(project)
        val a = view.clips.first()
        assertNull(a.assetId)
        assertEquals(0, a.fadeInMs)
        assertFalse(a.isCutout)
        assertTrue(view.clips[1].isCutout)
    }

    @Test
    fun onlyPlainVideoCountsAsFootage() {
        assertEquals(listOf(FootageItem("clip", 9000)), parseProject(project).footage)
    }

    @Test
    fun readsTextWithStyleDefaults() {
        val title = parseProject(project).texts.single()
        assertEquals("GOA", title.text)
        assertTrue(title.editable)
        assertEquals(0.0, title.letterSpacing, 0.0)
    }

    @Test
    fun operationsHaveTheSharedShape() {
        assertEquals("edit_text", Ops.editText("title", "x").getString("op"))
        assertEquals(-200L, Ops.slide("a", -200).getLong("deltaMs"))
        assertEquals("cut", Ops.transitionIn("a", 0).getJSONObject("transition").getString("type"))
        val fade = Ops.transitionIn("a", 300).getJSONObject("transition")
        assertEquals("fade", fade.getString("type"))
        assertEquals(300, fade.getInt("durationMs"))
        assertTrue(Ops.crop("a", null).isNull("crop"))
        assertEquals(0.5, Ops.crop("a", Crop(0.0, 0.0, 0.5, 0.5)).getJSONObject("crop").getDouble("w"), 0.0)
    }

    @Test
    fun readsTheColourLook() {
        val clips = parseProject(project).clips.associateBy { it.id }
        assertEquals(0.4, clips.getValue("a").colorStrength, 0.0)
        assertEquals(0.0, clips.getValue("b").colorStrength, 0.0)
    }

    @Test
    fun newOperationsHaveTheSharedShape() {
        assertEquals("snap_to_beat", Ops.snapToBeat("a").getString("op"))
        val reorder = Ops.reorder(listOf("b", "a"))
        assertEquals("reorder_slots", reorder.getString("op"))
        assertEquals("b", reorder.getJSONArray("layerIds").getString(0))
        val add = Ops.addClip("clip", 1000, 3000)
        assertEquals(listOf("add_clip", "clip"), listOf(add.getString("op"), add.getString("assetId")))
        assertEquals(3000L, add.getLong("outMs"))
        val colour = Ops.colorStrength(Ops.ALL_CLIPS, 0.5)
        assertEquals("all", colour.getString("layerId"))
        assertEquals(0.5, colour.getDouble("strength"), 0.0)
        assertEquals("intro", Ops.useSection("intro").getString("section"))
    }

    @Test
    fun attachesWarningsToTheirClip() {
        val clips = parseProject(project).clips.associateBy { it.id }
        assertEquals(listOf("Enlarged 1.8x."), clips.getValue("b").warnings)
        assertEquals(emptyList<String>(), clips.getValue("a").warnings)
    }

    @Test
    fun readsOutputDimensions() {
        val view = parseProject(project)
        assertEquals(1080, view.width)
        assertEquals(1920, view.height)
    }

    @Test
    fun zoomCropStaysInsideTheCurrentFraming() {
        val base = Crop(0.2, 0.2, 0.6, 0.6)
        assertEquals(base, zoomCrop(base, 1.0, 0.5, 0.5))
        val tight = zoomCrop(base, 2.0, 1.0, 0.0) // top-right corner of the current framing
        assertEquals(0.3, tight.w, 1e-9)
        assertEquals(0.5, tight.x, 1e-9)
        assertEquals(0.2, tight.y, 1e-9)
        assertEquals(Crop(0.25, 0.25, 0.5, 0.5), zoomCrop(null, 2.0, 0.5, 0.5))
    }

    @Test
    fun serverErrorsBecomeReadableMessages() {
        assertEquals("nothing to undo", ApiClient.errorMessage(409, """{"detail": "nothing to undo"}"""))
        assertEquals(
            "too long\nbad colour",
            ApiClient.errorMessage(422, """{"detail": [{"message": "too long"}, {"message": "bad colour"}]}"""),
        )
        assertEquals("Request failed (500)", ApiClient.errorMessage(500, "<html>"))
    }

    @Test
    fun timingStaysInsideTheFootage() {
        val view = parseProject(project)
        val b = view.clips.last() // footage 4000..6000 of a 9000 ms asset
        assertTrue(view.canSlide(b, -4000))
        assertFalse(view.canSlide(b, -4001))
        assertTrue(view.canSlide(b, 3000))
        assertFalse(view.canSlide(b, 3001))
        assertFalse(view.canSlide(view.clips.first(), 200)) // empty slot: nothing to slide
    }

    @Test
    fun snapsTimesToWholeFrames() {
        assertEquals(5000L, snapToFrame(5007.0, 30))
        assertEquals(5033L, snapToFrame(5020.0, 30))
        assertEquals(6533L, snapToFrame(6530.0, 30)) // frame 196 = round_half_up(6533.33)
        assertEquals(40L, snapToFrame(30.0, 25))
    }
}
