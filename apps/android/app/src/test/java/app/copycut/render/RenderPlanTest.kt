package app.copycut.render

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class RenderPlanTest {
    @Test
    fun headlampPolygonKeepsFrameBoundsAndTransformsAroundTheBoxCenter() {
        val project = JSONObject(
            """{"meta":{"width":200,"height":100,"fps":30,"durationMs":10000},
              "assets":[],"background":{"color":"#000000"},"layers":[
                {"id":"headlamp_trail","type":"shape","startMs":9467,"endMs":9933,"blend":"screen","zIndex":8,
                 "fill":{"kind":"solid","color":"#FFDCB1"},
                 "clip":{"shape":"polygon","points":[[0,0],[1,0],[0.5,1]]},
                 "tracks":{"clipProgress":[{"tMs":0,"v":0.5}],"scale":[{"tMs":0,"v":0.5}],
                   "rotate":[{"tMs":0,"v":90}],"opacity":[{"tMs":0,"v":0.55}]}},
                {"id":"unimplemented","type":"shape","startMs":9467,"endMs":9933,"blend":"multiply",
                 "fill":{"kind":"solid","color":"#FFFFFF"},"clip":{"shape":"polygon","points":[[0,0],[1,0],[0.5,1]]}}
              ]}""",
        )
        val plan = planFor(project)
        val polygon = plan.shapes.single()
        assertEquals(listOf("unimplemented (shape: stage 4)"), plan.notDrawn)
        assertTrue(polygon.screen)
        assertEquals(1, polygon.paint)
        assertEquals(284L, polygon.startFrame)
        assertEquals(298L, polygon.endFrame)
        assertEquals(null, shapeFrame(polygon, 283, 30, 200, 100))
        assertEquals(null, shapeFrame(polygon, 298, 30, 200, 100))
        val look = checkNotNull(shapeFrame(polygon, 284, 30, 200, 100))
        assertEquals(0.55f, look.opacity, 1e-6f)
        assertEquals(3, look.points.size)
        listOf(112.5 to 25.0, 112.5 to 75.0, 87.5 to 50.0).zip(look.points).forEach { (expected, actual) ->
            assertEquals(expected.first, actual.first, 1e-6)
            assertEquals(expected.second, actual.second, 1e-6)
        }
    }

    @Test
    fun shapeLayersAreDrawnWithTheirFillBoxAndRectClip() {
        val project = JSONObject(
            """{"meta":{"width":200,"height":100,"fps":30,"durationMs":2000},
              "assets":[],"background":{"color":"#000000"},"layers":[
                {"id":"bar","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"solid","color":"#FFFFFF"},
                 "geometry":{"keyframes":[{"tMs":0,"x":0.1,"y":0.2,"w":0.5,"h":0.4,"ease":"hold"}]}},
                {"id":"wash","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"gradient","colors":["#123954","#060F20"],"angle":90},
                 "clip":{"shape":"rect","dir":"right"},"tracks":{"clipProgress":[{"tMs":0,"v":0.25}],"opacity":[{"tMs":0,"v":0.5}]}},
                {"id":"lines","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"grid","color":"#2B2824","cols":3,"rows":3,"width":0.001}},
                {"id":"soft","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"gradient"},"tracks":{"blur":[{"tMs":0,"v":4}]}},
                {"id":"tinted","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"solid"},"tracks":{"sepia":[{"tMs":0,"v":1}]}},
                {"id":"corner","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"solid"},"clip":{"shape":"rect","dir":"topLeft"}},
                {"id":"clipped_lines","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"grid"},"clip":{"shape":"rect","dir":"left"}}
              ]}""",
        )
        val plan = planFor(project)
        assertEquals(listOf("soft (shape: stage 4)", "tinted (shape: stage 4)", "corner (shape: stage 4)", "clipped_lines (shape: stage 4)"), plan.notDrawn)
        val (bar, wash, lines) = plan.shapes
        assertEquals(listOf(20.0 to 20.0, 120.0 to 20.0, 120.0 to 60.0, 20.0 to 60.0), checkNotNull(shapeFrame(bar, 0, 30, 200, 100)).points)
        val shown = checkNotNull(shapeFrame(wash, 0, 30, 200, 100))
        assertEquals(0.5f, shown.opacity, 1e-6f) // opens from the right: the left three quarters are hidden
        assertEquals(listOf(150.0 to 0.0, 200.0 to 0.0, 200.0 to 100.0, 150.0 to 100.0), shown.points)
        assertEquals(ShapeFill.Grid(0xFF2B2824.toInt(), 3, 3, 0.001), lines.fill)
        // CSS gradient line: 90deg runs left to right, 180deg top to bottom, a diagonal reaches the corners
        assertEquals(listOf(0.0, 50.0, 200.0, 50.0), gradientLine(90.0, 200.0, 100.0).map { Math.round(it * 1e6) / 1e6 })
        assertEquals(listOf(100.0, 0.0, 100.0, 100.0), gradientLine(180.0, 200.0, 100.0).map { Math.round(it * 1e6) / 1e6 })
        assertEquals(listOf(0.0, 100.0, 100.0, 0.0), gradientLine(45.0, 100.0, 100.0).map { Math.round(it * 1e6) / 1e6 })
    }

    @Test
    fun shapesWithABrightnessOrBlurTrackAndOtherClipsAreDrawn() {
        val project = JSONObject(
            """{"meta":{"width":200,"height":1080,"fps":30,"durationMs":2000},
              "assets":[],"background":{"color":"#000000"},"layers":[
                {"id":"flash","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"gradient","colors":["#FFF9CC","#CC7235"],"angle":22},
                 "tracks":{"brightness":[{"tMs":0,"v":1.4}],"opacity":[{"tMs":0,"v":0.92}]}},
                {"id":"streak","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"solid","color":"#EEFDFF"},"blend":"screen",
                 "geometry":{"keyframes":[{"tMs":0,"x":0.25,"y":0.5,"w":0.5,"h":0.1}]},"tracks":{"blur":[{"tMs":0,"v":2.5}]}},
                {"id":"glow","type":"shape","startMs":0,"endMs":1000,"fill":{"kind":"solid","color":"#FFF6BF"},
                 "geometry":{"keyframes":[{"tMs":0,"x":0.25,"y":0.5,"w":0.5,"h":0.1}]},"clip":{"shape":"ellipse"},
                 "tracks":{"clipProgress":[{"tMs":0,"v":0.36}],"blur":[{"tMs":0,"v":7}]}}
              ]}""",
        )
        val plan = planFor(project)
        assertEquals(emptyList<String>(), plan.notDrawn)
        val (flash, streak, glow) = plan.shapes.map { checkNotNull(shapeFrame(it, 0, 30, 200, 1080)) }
        assertEquals(listOf(1.4, 0.0, 0.0, 0.0, 0.0, 1.4, 0.0, 0.0, 0.0, 0.0, 1.4, 0.0), flash.filter)
        assertEquals(0.92f, flash.opacity, 1e-6f)
        // no clip: the blur (2.5 px at 1080 high) spills three sigma past the 100 x 108 box
        assertEquals(2.5, streak.blurPx, 1e-9)
        assertEquals(false, streak.clipped)
        assertEquals(listOf(42.5 to 532.5, 157.5 to 532.5, 157.5 to 655.5, 42.5 to 655.5), streak.points)
        // an ellipse clip: nothing is painted outside it, however far the blur reaches
        assertEquals(true, glow.clipped)
        assertTrue(glow.region != null || glow.outline.size > 4)
        assertTrue(glow.points.all { (x, y) -> x in 50.0..150.0 && y in 540.0..648.0 })
    }

    @Test
    fun generatedWarmFlashKeepsFrameTimingAndOpacity() {
        val project = JSONObject(
            """{"meta":{"width":360,"height":640,"fps":30,"durationMs":1000},
              "assets":[],"background":{"color":"#000000"},"layers":[
                {"id":"warm_flash_3","type":"shape","startMs":100,"endMs":500,
                 "fill":{"kind":"gradient","colors":["#401519","#F66B25","#FFF1B0"],"angle":25},
                 "tracks":{"opacity":[{"tMs":0,"v":0.35,"ease":"linear"},
                   {"tMs":200,"v":0.85,"ease":"linear"},{"tMs":400,"v":0}]}}
              ]}""",
        )
        val plan = planFor(project)
        val flash = plan.warmFlashes.single()
        assertTrue(plan.notDrawn.isEmpty())
        assertEquals(3L, flash.startFrame)
        assertEquals(15L, flash.endFrame)
        assertEquals(0.60f, flash.opacityAt(6, plan.fps), 1e-5f)
        assertEquals(0.85f, flash.opacityAt(9, plan.fps), 1e-5f)
    }

    @Test
    fun clipOpacityUsesTheEasingOnTheOutgoingKey() {
        val fade = listOf(OpacityKey(0, 0f, "easeIn"), OpacityKey(200, 1f, "linear"))
        assertEquals(0.125f, opacityAt(fade, 100.0), 1e-5f)
        assertEquals(1f, opacityAt(fade, 250.0), 1e-5f)
        assertEquals(1f, opacityAt(emptyList(), 0.0), 1e-5f)
    }

    @Test
    fun msToFrameMatchesTheWebRenderer() { // engine/renderer lib.test.ts cases (integer fps)
        listOf(Triple(625L, 30, 19L), Triple(22000L, 30, 660L), Triple(0L, 30, 0L), Triple(500L, 25, 13L), Triple(133L, 30, 4L))
            .forEach { (ms, fps, frame) -> assertEquals(frame, msToFrame(ms, fps)) }
        assertEquals(33_333L, frameUs(1, 30))
    }

    @Test
    fun coverWindowMatchesTheWebRenderersPlaceCropped() {
        // a 16:9 source in a 9:16 box, no crop: the middle 0.316 of the width shows
        val w = coverWindow(1080.0, 1920.0, 3840, 2160, Rect(0.0, 0.0, 1.0, 1.0))
        assertEquals(0.3164, w.w, 1e-3); assertEquals(1.0, w.h, 1e-9); assertEquals(0.3418, w.x, 1e-3)
        // the crop's centre is what the box shows
        val c = coverWindow(1080.0, 1920.0, 3840, 2160, Rect(0.0, 0.0, 0.3164, 1.0))
        assertEquals(0.0, c.x, 1e-3)
    }

    @Test
    fun stabilizationTracksTheSameSourceWindowAsTheWebRenderer() {
        val w = coverWindow(1080.0, 1920.0, 3840, 2160, Rect(0.0, 0.0, 1.0, 1.0))
        val track = Stabilization(1.2, listOf(StabilizeKey(0, 0.0, 0.0), StabilizeKey(200, 0.1, 0.4)))
        val at = stabilizedWindow(w, track, 100.0)
        assertEquals(0.418164, at.x, 1e-5)
        assertEquals(1.0 / 6, at.y, 1e-9)
        assertEquals(1.0, at.y + at.h, 1e-9)
    }

    @Test
    fun overlappingClipsKeepThePaintOrder() {
        fun clip(id: String, s: Long, e: Long) = Clip(id, "u", 10, 10, 0, s, e, emptyList(), Rect(0.0, 0.0, 1.0, 1.0), emptyList(), org.json.JSONArray())
        // painted in this order: base under everything, then two strips at once, then a later clip
        val tracks = assignTracks(listOf(clip("base", 0, 3000) to 0, clip("s1", 500, 2000) to 1, clip("s2", 600, 2500) to 2, clip("late", 3000, 4000) to 3))
        val trackOf = tracks.flatMapIndexed { t, cs -> cs.map { it.layerId to t } }.toMap()
        assertTrue(trackOf.getValue("base") < trackOf.getValue("s1"))
        assertTrue(trackOf.getValue("s1") < trackOf.getValue("s2"))
        assertEquals(0, trackOf.getValue("late")) // reuses the lowest free track
        assertEquals(3, tracks.size)
    }

    @Test
    fun boxesEaseLikeTheWebRenderer() {
        val keys = listOf(BoxKey(0, Rect(0.0, 0.5, 1.0, 0.0), "easeInOut"), BoxKey(100, Rect(0.0, 0.3, 1.0, 0.4), "linear"))
        assertEquals(0.0, boxAt(keys, -5.0).rect.h, 1e-9)
        assertEquals(0.2, boxAt(keys, 50.0).rect.h, 1e-9) // easeInOut is half way at the midpoint
        assertEquals(0.4 * 4 * 0.25 * 0.25 * 0.25, boxAt(keys, 25.0).rect.h, 1e-9)
        assertEquals(0.4, boxAt(keys, 500.0).rect.h, 1e-9)
    }

    @Test
    fun animatedBoxesMatchBoxAt() { // the numbers `geometry.ts boxAt` gives for these keyframes
        val keys = listOf(
            BoxKey(0, Rect(0.1, 0.2, 0.3, 0.4), "easeInOut", 0.2), BoxKey(400, Rect(0.5, 0.1, 0.5, 0.8), "hold"),
            BoxKey(800, Rect(0.0, 0.0, 1.0, 1.0), "easeOut"), BoxKey(1000, Rect(0.2, 0.2, 0.6, 0.6), "linear"),
        )
        fun check(t: Double, x: Double, y: Double, w: Double, h: Double, opacity: Double) {
            val b = boxAt(keys, t)
            listOf(x to b.rect.x, y to b.rect.y, w to b.rect.w, h to b.rect.h, opacity to b.opacity).forEach { (want, got) -> assertEquals(want, got, 1e-12) }
        }
        check(-10.0, 0.1, 0.2, 0.3, 0.4, 0.2)
        check(100.0, 0.125, 0.19375, 0.3125, 0.425, 0.25)
        check(300.0, 0.475, 0.10625, 0.4875, 0.775, 0.95)
        check(400.0, 0.5, 0.1, 0.5, 0.8, 1.0)
        check(798.9, 0.5, 0.1, 0.5, 0.8, 1.0) // a hold ends 1 ms before the next key
        check(799.0, 0.0, 0.0, 1.0, 1.0, 1.0)
        check(850.0, 0.115625, 0.115625, 0.76875, 0.76875, 1.0)
        check(2000.0, 0.2, 0.2, 0.6, 0.6, 1.0)
    }

    @Test
    fun eachReelFrameShowsTheLastSourceFrameThatHasStarted() {
        val c = Clip("a", "u", 10, 10, inFrame = 40, startFrame = 100, endFrame = 130, box = emptyList(), crop = Rect(0.0, 0.0, 1.0, 1.0), mask = emptyList(), effects = org.json.JSONArray())
        assertEquals(frameUs(45, 30), sourceUs(c, 105, 30))
        val t = frameUs(45, 30)
        assertTrue(isDue(t + 1, t)) // µs rounding of the same frame
        assertTrue(!isDue(frameUs(46, 30), t)) // the next 30 fps frame
        assertTrue(!isDue(t + 200, t)) // the web does not show a frame 0.2 ms early
        // What the web renderer showed for the first Reel frames of a shot from 233 ms (frame 7
        // at 30 fps) of frame-numbered clips, read back from its render. `units`: the clip's
        // time units a second.
        fun shown(fps: Double, units: Long, frames: Int) = (0 until frames).map { k ->
            (0..200).last { isDue(Math.round(it * 1_000_000.0 / fps), askedUs(frameUs(7L + k, 30), units)) }
        }
        assertEquals(listOf(5, 6, 7, 8, 8, 9, 10, 11, 12, 12), shown(24.0, 12288, 10))
        assertEquals(listOf(5, 6, 7, 8, 9, 10, 10, 11, 12, 13), shown(25.0, 12800, 10))
        assertEquals(listOf(7, 8, 9, 10, 11, 12), shown(30.0, 15360, 6))
        assertEquals(listOf(11, 13, 15, 16, 18, 20, 21, 23), shown(50.0, 12800, 8))
        assertEquals(listOf(14, 16, 18, 20), shown(60.0, 15360, 4))
        assertEquals(listOf(6, 7, 8, 9, 10, 11), shown(30000.0 / 1001, 30000, 6))
        // a clip stamped in whole frames shows its nearest frame, a half going up
        assertEquals(listOf(6, 7, 8, 8, 9, 10, 11, 12, 13, 13), shown(25.0, 25, 10))
        assertEquals(listOf(6, 6, 7, 8, 9, 10, 11, 11, 12, 13), shown(25.0, 50, 10))
        assertEquals(listOf(6, 6, 7, 8, 9, 10, 10, 11, 12, 13), shown(24.0, 24, 10))
        assertEquals(listOf(12, 13, 15, 17, 18, 20, 22, 23), shown(50.0, 50, 8))
        assertEquals(listOf(11, 13, 15, 16, 18, 20, 21, 23), shown(50.0, 100, 8))
        assertEquals(233_333L, askedUs(233_333, null))
    }

    @Test
    fun theVideoTracksTimeUnitIsReadFromTheMp4Index() {
        fun box(type: String, body: ByteArray) = java.nio.ByteBuffer.allocate(8 + body.size).putInt(8 + body.size).put(type.toByteArray()).put(body).array()
        fun hdlr(kind: String) = box("hdlr", ByteArray(8) + kind.toByteArray() + ByteArray(12))
        fun mdhd(units: Int, version: Int) = box("mdhd", byteArrayOf(version.toByte(), 0, 0, 0) + ByteArray(if (version == 1) 16 else 8) + java.nio.ByteBuffer.allocate(4).putInt(units).array() + ByteArray(8))
        fun trak(kind: String, units: Int, version: Int = 0) = box("trak", box("tkhd", ByteArray(20)) + box("mdia", mdhd(units, version) + hdlr(kind)))
        assertEquals(12800L, videoTimescale(box("mvhd", ByteArray(100)) + trak("soun", 48000) + trak("vide", 12800)))
        assertEquals(25L, videoTimescale(trak("vide", 25, version = 1)))
        assertEquals(null, videoTimescale(trak("soun", 48000)))
        assertEquals(null, videoTimescale(byteArrayOf(0, 0, 0, 99, 1, 2, 3, 4)))
    }

    @Test
    fun aSourceThatStopsLongBeforeTheShotEndsIsAFailureNotAStill() {
        // v34's opener: a fragmented MP4 read only to 8.3 s for a shot playing 9.1 to 10.1 s
        assertTrue(endedEarly(8_300_000, 9_133_333))
        assertTrue(!endedEarly(9_966_667, 10_033_333)) // two frames past the last one: held
    }

    @Test
    fun masksAreInTheBoxsOwnUnits() {
        val box = Rect(0.2, 0.4, 0.5, 0.2)
        val m = maskInBox(listOf(BoxKey(0, Rect(0.2, 0.45, 0.25, 0.1), "linear")), box, 333.3)
        listOf(0.0 to m.x, 0.25 to m.y, 0.5 to m.w, 0.5 to m.h).forEach { (want, got) -> assertEquals(want, got, 1e-9) }
        assertEquals(Rect(0.0, 0.0, 1.0, 1.0), maskInBox(emptyList(), box, 333.3))
    }

    @Test
    fun whatAClipAsksForThatIsNotDrawnIsListed() {
        fun layer(id: String, extra: String, geometry: String = "") =
            """{"id": "$id", "type": "video_region", "startMs": 0, "endMs": 1000, $extra
               "geometry": {$geometry "keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}, {"tMs": 500, "x": 0, "y": 0, "w": 0.5, "h": 0.5, "opacity": 0.5}]},
               "slot": {"slotId": "$id", "source": {"assetId": "c", "inMs": 0, "outMs": 1000, "crop": {"x": 0.1, "y": 0, "w": 0.5, "h": 1}}}}"""
        val drawn = """"clip": {"shape": "rect", "dir": "topLeft"}, "tracks": {"clipProgress": [{"tMs": 0, "v": 0}], "invert": [{"tMs": 0, "v": 1}], "scale": [{"tMs": 0, "v": 2}]},"""
        val project = JSONObject(
            """{"meta": {"width": 1080, "height": 1920, "fps": 30, "durationMs": 1000}, "background": {"color": "#000000"},
            "assets": [{"id": "c", "uri": "c.mp4", "width": 1920, "height": 1080}, {"id": "photo", "kind": "image", "uri": "p.jpg", "width": 10, "height": 10}],
            "layers": [${layer("ok", drawn)}, ${layer("still", "").replace("\"assetId\": \"c\"", "\"assetId\": \"photo\"")},
              ${layer("smear", """"tracks": {"sliceAmount": [{"tMs": 0, "v": 9}], "edgeStreak": [{"tMs": 0, "v": 9}], "blur": [{"tMs": 0, "v": 9}], "opacity": [{"tMs": 0, "v": 1}]},""")},
              ${layer("star", """"clip": {"shape": "path", "path": "M0 0"}, "blend": "screen", "matte": {"layerId": "ok"},""")},
              ${layer("turned", """"timeMap": [{"tMs": 0, "v": 1}, {"tMs": 100, "v": 0}],""", """"sourceTurn": 90, "fit": "contain",""")}]}""",
        )
        val plan = planFor(project)
        assertEquals(
            listOf(
                "ok (matte: not drawn yet)", "still (image: not drawn yet)", "smear (block tracks edgeStreak: not drawn yet)", "star (path clip shape: not drawn yet)",
                "star (matte: not drawn yet)", "star (blend: not drawn yet)", "turned (contain fit: not drawn yet)", "turned (time map going back: not drawn yet)",
            ),
            plan.notDrawn,
        )
        val ok = plan.tracks.flatten().first { it.layerId == "ok" }
        assertEquals(ClipShape("rect", "topLeft"), ok.blocks.clip)
        assertEquals(setOf("clipProgress", "invert", "scale"), ok.blocks.tracks.keys)
        assertEquals(Box(Rect(0.0, 0.0, 0.75, 0.75), 0.75), boxAt(ok.box, 250.0))
        assertEquals(Rect(0.1, 0.0, 0.5, 1.0), ok.crop)
        assertEquals(listOf(0, 0, 0, 90), plan.tracks.flatten().sortedBy { it.paint }.map { it.turn })
    }

    @Test
    fun whatStageOneDoesNotDrawIsListedNotDropped() {
        val project = JSONObject(
            """{"meta": {"width": 1080, "height": 1920, "fps": 30, "durationMs": 2000},
            "background": {"type": "solid", "color": "#101010"},
            "music": {"assetId": "music", "offsetMs": 250},
            "assets": [{"id": "clip_01", "uri": "clip_01.mp4", "width": 1920, "height": 1080, "durationMs": 9000},
                       {"id": "music", "uri": "music.m4a", "durationMs": 9000}],
            "layers": [
              {"id": "a", "type": "video_region", "startMs": 0, "endMs": 2000,
               "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
               "slot": {"slotId": "s1", "source": {"assetId": "clip_01", "inMs": 100, "outMs": 2100}}},
              {"id": "empty", "type": "video_region", "startMs": 0, "endMs": 2000,
               "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]}, "slot": {"slotId": "s2", "source": null}},
              {"id": "cut", "type": "video_region", "startMs": 0, "endMs": 500, "cutout": {"subject": "person"},
               "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]}, "slot": {"slotId": "s3", "source": null}},
              {"id": "title", "type": "text", "startMs": 0, "endMs": 2000, "text": "GOA",
               "style": {"fontFamily": "Arial", "sizeRel": 0.08, "color": "#FFFFFF"}},
              {"id": "spun", "type": "text", "startMs": 0, "endMs": 2000, "text": "GOA",
               "style": {"fontFamily": "Arial", "sizeRel": 0.08, "color": "#FFFFFF"},
               "tracks": {"grayscale": [{"tMs": 0, "v": 0}, {"tMs": 500, "v": 1}]}},
              {"id": "tilted", "type": "text", "startMs": 0, "endMs": 2000, "text": "GOA",
               "style": {"fontFamily": "Arial", "sizeRel": 0.08, "color": "#FFFFFF"}, "clip": {"shape": "rect", "dir": "left"},
               "tracks": {"clipProgress": [{"tMs": 0, "v": 0.5}], "rotate": [{"tMs": 0, "v": 90}]}}
            ]}""",
        )
        val plan = planFor(project)
        assertEquals(listOf("a"), plan.tracks.flatten().map { it.layerId })
        assertEquals(listOf("title", "tilted"), plan.texts.map { it.layerId })
        assertEquals(3, plan.texts.first().paint) // above the three video layers
        assertEquals(null, plan.texts.first().blocks)
        // the whole frame is the box: the left half shows, turned a quarter about the frame's centre
        val tilted = checkNotNull(blocksFrame(checkNotNull(plan.texts.last().blocks), listOf(BoxKey(0, Rect(0.0, 0.0, 1.0, 1.0), "linear")), 0.0, 1080, 1920))
        listOf(1500.0 to 420.0, 1500.0 to 960.0, -420.0 to 960.0, -420.0 to 420.0).zip(tilted.points).forEach { (want, got) ->
            assertEquals(want.first, got.first, 1e-6)
            assertEquals(want.second, got.second, 1e-6)
        }
        assertEquals(3, plan.notDrawn.size) // the empty slot, the cut-out, the text with a blur track
        assertEquals(Music("music.m4a", 250), plan.music)
        assertEquals(0xFF101010.toInt(), plan.background)
    }

    @Test
    fun aCutOutWithMatteFramesIsDrawnFromTheOriginalClip() { // ADR 0009; the numbers `matteFrames.test.ts` holds
        fun cut(id: String, asset: String, extra: String = "") =
            """{"id": "$id", "type": "video_region", "startMs": 1000, "endMs": 2000, "cutout": {"subject": "person"}, $extra
               "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}]},
               "slot": {"slotId": "$id", "source": {"assetId": "$asset", "inMs": 200, "outMs": 1200}}}"""
        val plan = planFor(JSONObject(
            """{"meta": {"width": 1080, "height": 1920, "fps": 30, "durationMs": 2000}, "background": {"color": "#000000"},
            "assets": [{"id": "clip", "kind": "video", "uri": "clip.mp4", "width": 2160, "height": 3840},
              {"id": "frames", "kind": "video", "uri": "mattes/cut", "alpha": true, "durationMs": 2000,
               "matteFrames": {"count": 60, "fps": 30}, "derivedFrom": {"assetId": "clip", "offsetMs": 4100}},
              {"id": "vp9", "kind": "video", "uri": "cut.webm", "alpha": true, "width": 2160, "height": 3840, "derivedFrom": {"assetId": "clip"}}],
            "layers": [${cut("drawn", "frames")}, ${cut("held", "frames", """"timeMap": [{"tMs": 0, "v": 0}, {"tMs": 1000, "v": 0}],""")}, ${cut("old", "vp9")}]}""",
        ))
        assertEquals(listOf("old (cut-out from an alpha video: Android's decoders drop VP9 alpha)"), plan.notDrawn)
        val clip = plan.tracks.flatten().first { it.layerId == "drawn" }
        assertEquals("clip.mp4", clip.assetUri) // the colour is the original clip's ...
        assertEquals(2160 to 3840, clip.assetWidth to clip.assetHeight)
        assertEquals(123L + 6L, clip.inFrame) // ... offsetMs (whole frames) into it
        assertEquals(MatteFrames("mattes/cut", 60, 30.0, inFrame = 6), clip.matteFrames)
        assertEquals(listOf(6, 7, 35), listOf(30L, 31L, 59L).map { matteFrameAt(clip, it, 30) })
        val held = plan.tracks.flatten().first { it.layerId == "held" }
        assertEquals(listOf(6, 6), listOf(30L, 59L).map { matteFrameAt(held, it, 30) }) // a held matte keeps its first frame
        assertEquals(59, matteFrameAt(clip.copy(matteFrames = clip.matteFrames!!.copy(inFrame = 100)), 30, 30)) // held at the end
        assertEquals(listOf("000000.png", "000007.png", "123456.png"), listOf(0, 7, 123456).map(::matteFrameName))
    }

    @Test
    fun aTimeMapPicksTheSourceFrameAsTheWebRendererFreezesIt() {
        fun clip(map: List<TrackKey>?) = Clip("c", "a.mp4", 1920, 1080, inFrame = 30, startFrame = 100, endFrame = 130,
            box = emptyList(), crop = Rect(0.0, 0.0, 1.0, 1.0), mask = emptyList(), effects = org.json.JSONArray(),
            timeMap = map, lastSourceFrame = 29)
        // no map: straight on from the interval's start
        assertEquals(frameUs(30 + 7, 30), sourceUs(clip(null), 107, 30))
        // v16 / v21: held on the first source frame for the whole clip
        val freeze = clip(listOf(TrackKey(0, 0.0, "linear"), TrackKey(500, 0.0, "linear")))
        assertEquals(listOf(0L, 0L, 0L), listOf(100L, 112L, 129L).map { sourceOffset(freeze, it, 30) })
        // a ramp to the end over half the clip, then held: round(map x 29)
        val ramp = clip(listOf(TrackKey(0, 0.0, "linear"), TrackKey(500, 1.0, "linear")))
        assertEquals(listOf(0L, 14L, 29L, 29L), listOf(100L, 107L, 115L, 129L).map { sourceOffset(ramp, it, 30) })
        assertEquals(false, playsForward(listOf(TrackKey(0, 1.0, "linear"), TrackKey(100, 0.0, "linear"))))
    }

    @Test
    fun aClipShowsThroughATextMatteAndTheTextIsNotDrawnItself() {
        fun project(mode: String) = JSONObject(
            """{"meta": {"width": 1080, "height": 1920, "fps": 30, "durationMs": 1000}, "background": {"color": "#000000"},
            "assets": [{"id": "c", "uri": "c.mp4", "width": 1920, "height": 1080}],
            "layers": [{"id": "title", "type": "text", "startMs": 0, "endMs": 1000, "text": "THIS IS LONDON",
                        "position": {"x": 0.5, "y": 0.48}, "style": {"sizeRel": 0.075, "weight": 900, "fontFamily": "Arial", "color": "#FFFFFF"}},
              {"id": "fill", "type": "video_region", "startMs": 0, "endMs": 1000, "zIndex": 7, "matte": {"layerId": "title"$mode},
               "geometry": {"keyframes": [{"tMs": 0, "x": 0, "y": 0.31, "w": 1, "h": 0.38}]},
               "slot": {"slotId": "fill", "source": {"assetId": "c", "inMs": 0, "outMs": 1000}}}]}""",
        )
        val plan = planFor(project(""))
        assertEquals(emptyList<String>(), plan.notDrawn)
        assertEquals(emptyList<TextItem>(), plan.texts) // the matte source is not drawn on its own (as on the web)
        val clip = plan.tracks.flatten().single()
        assertEquals("THIS IS LONDON", clip.matte?.text)
        assertEquals(false, clip.matteInverse)
        assertEquals(true, planFor(project(""", "mode": "inverse"""")).tracks.flatten().single().matteInverse)
    }
}
