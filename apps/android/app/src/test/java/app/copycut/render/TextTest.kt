package app.copycut.render

import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TextTest {
    // Gradle runs unit tests from the module folder (apps/android/app).
    private val repo = File("../../..")

    private fun item(animIn: String = "none", animOut: String = "none", text: String = "HIMACHAL", animMs: Long = 400) = TextItem(
        "t", 0, 0, 60, text, 0.5, 0.5, "Arial", 400, false, 0.08, -1, 0.2, "center", 1.0, animIn, animOut, animMs, emptyList(),
    )

    @Test
    fun scrambleMatchesTheWebRenderer() { // values printed by engine/renderer lib/scramble.ts
        mapOf(0.0 to "AFECLAEW", 200.0 to "S7HSDQDP", 700.0 to "4XAMJ042", 1000.0 to "1VXAC0NP", 1300.0 to "HIMACHAL", 1400.0 to "HIMACHAL")
            .forEach { (t, want) -> assertEquals(want, scrambleText("HIMACHAL", t, 1400)) }
        assertEquals("HIMACHAL", scrambleText("HIMACHAL", 50.0, 0))
        assertEquals("VE JP 6Y", scrambleText("AB CD EF", 500.0, 1000)) // whitespace is kept
        // one glyph per code point, not per UTF-16 unit
        assertEquals("7oa I ZSi1", scrambleText("Goa 🌴 trip", 633.3333333333334, 1000))
    }

    @Test
    fun textLookMatchesTheWebRenderersAnimations() { // 400 ms at 30 fps = 12 frames, layer of 60
        val up = textLook(item("fade_up", "fade"), 3, 30, 1920)
        assertEquals(0.25, up.opacity, 1e-12); assertEquals(28.8, up.dy, 1e-9)
        assertEquals(0.5, textLook(item("fade_up", "fade"), 54, 30, 1920).opacity, 1e-12)
        assertEquals(-28.8, textLook(item("fade_down"), 3, 30, 1920).dy, 1e-9)
        assertEquals(19.2, textLook(item(animOut = "fade_down"), 54, 30, 1920).dy, 1e-9)
        assertEquals("HI", textLook(item("typewriter"), 3, 30, 1920).text)
        assertEquals("", textLook(item("typewriter"), 0, 30, 1920).text)
        assertEquals(0.125, textLook(item("letter_spread"), 6, 30, 1920).letterSpacing, 1e-12)
        assertEquals(0.925, textLook(item("scale_in"), 6, 30, 1920).scale, 1e-12)
        val out = textLook(item(animOut = "scale_out"), 57, 30, 1920)
        assertEquals(1.075, out.scale, 1e-12); assertEquals(0.25, out.opacity, 1e-12)
        assertEquals("S7HSDQDP", textLook(item("scramble", animMs = 1400), 6, 30, 1920).text)
        assertEquals(TextLook(1.0, 0.0, 1.0, 0.2, "HIMACHAL"), textLook(item(), 30, 30, 1920))
        // a 0 ms animation still takes one frame, as the web renderer's max(1, frames)
        assertEquals(0.0, textLook(item("fade", animMs = 0), 0, 30, 1920).opacity, 1e-12)
        assertEquals(1.0, textLook(item("fade", animMs = 0), 1, 30, 1920).opacity, 1e-12)
    }

    @Test
    fun textBoxPutsThePositionAtTheCentreOfTheInk() {
        // one line: the box is the line plus its trailing spacing again on the left
        val one = textBox(100.0, 20.0, "center", listOf(300.0), 90.5, 21.4)
        assertEquals(320.0, one.w, 1e-9); assertEquals(100.0, one.h, 1e-9)
        assertEquals(20.0, one.lines[0].x, 1e-9)
        // ascent 91 + descent 21 in a 100 px line: 6 px of them above the line's top
        assertEquals(85.0, one.lines[0].baseline, 1e-9)
        // negative spacing gets no padding (CSS max(0, spacing))
        assertEquals(0.0, textBox(100.0, -5.0, "center", listOf(300.0), 90.0, 20.0).lines[0].x, 1e-9)
        val two = textBox(100.0, 0.0, "right", listOf(300.0, 200.0), 80.0, 20.0)
        assertEquals(100.0, two.lines[1].x, 1e-9); assertEquals(180.0, two.lines[1].baseline, 1e-9)
        assertEquals(200.0, two.h, 1e-9)
        assertEquals(50.0, textBox(100.0, 0.0, "center", listOf(300.0, 200.0), 80.0, 20.0).lines[1].x, 1e-9)
        assertEquals(0.0, textBox(100.0, 0.0, "left", listOf(300.0, 200.0), 80.0, 20.0).lines[1].x, 1e-9)
    }

    @Test
    fun baselinesLandOnTheRowsChromeDrawsThemOn() { // measured on Remotion stills of "HHH" in Arial
        // (text centre y, baseline below the centre, the row the letters stand on)
        listOf(
            Triple(150.4, 33.0, 183.0), Triple(440.5, 33.0, 474.0), Triple(730.4, 39.4, 769.0), Triple(1020.5, 39.4, 1060.0),
            Triple(1310.4, 26.6, 1337.0), Triple(1600.5, 26.6, 1628.0),
            // scaleY 1.5, 1.3, 0.7
            Triple(200.0, 49.5, 250.0), Triple(200.8, 49.5, 251.0), Triple(600.5, 42.9, 644.0), Triple(1000.2, 23.1, 1023.0), Triple(1000.6, 23.1, 1024.0),
        ).forEach { (centre, below, row) -> assertEquals(row, baselineY(centre, below), 0.0) }
    }

    @Test
    fun facesAreChosenByWeightAsTheBrowserDoes() {
        assertEquals("Tinos-Regular.ttf", fontFace("Times New Roman", 500)!!.file)
        assertEquals("Tinos-Bold.ttf", fontFace("Times New Roman", 900)!!.file)
        assertEquals("PTSans-Bold.ttf", fontFace("Trebuchet MS", 600)!!.file)
        assertEquals(0.935, fontFace("Snell Roundhand", 600)!!.sizeAdjust, 1e-12)
        assertEquals(0.919, fontFace("Snell Roundhand", 400)!!.sizeAdjust, 1e-12)
        val arial = fontFace("Arial", 900)!!
        assertEquals(700, drawnWeight(arial, 900)); assertEquals(500, drawnWeight(arial, 500))
        assertEquals(300, drawnWeight(fontFace("Avenir Next", 300)!!, 300))
        assertFalse(fauxBold(arial, 900))
        assertTrue(fauxBold(fontFace("Courier New", 700)!!, 700))
        assertNull(fontFace("Papyrus", 400))
    }

    /** The numbers of `blocks.test.ts` "corner pin". */
    @Test
    fun aCornerPinIsTheWebRenderers() {
        val corners = listOf(1470.0, 613.0, 1890.0, 600.0, 1800.0, 900.0, 1440.0, 750.0)
        val m = pinMap(Rect(300.0, 400.0, 1300.0, 240.0), corners)
        fun at(x: Double, y: Double) = (m[6] * x + m[7] * y + 1).let { w -> listOf((m[0] * x + m[1] * y + m[2]) / w, (m[3] * x + m[4] * y + m[5]) / w) }
        listOf(300.0 to 400.0, 1600.0 to 400.0, 1600.0 to 640.0, 300.0 to 640.0).forEachIndexed { i, (x, y) ->
            assertEquals(corners[2 * i], at(x, y)[0], 1e-6); assertEquals(corners[2 * i + 1], at(x, y)[1], 1e-6)
        }
        assertTrue(at(950.0, 520.0)[0] < (1470 + 1890 + 1800 + 1440) / 4.0) // the far end is the short side
        val layer = JSONObject("""{"id": "t", "type": "text", "startMs": 0, "endMs": 400, "text": "A", "style": {"fontFamily": "Arial", "sizeRel": 0.1, "color": "#102030"},
            "pin": {"rect": {"x": 0, "y": 0, "w": 1, "h": 1}, "keyframes": [
              {"tMs": 0, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}, {"tMs": 100, "corners": [[0.2, 0], [1, 0.1], [1, 1], [0, 1]]},
              {"tMs": 200, "corners": [[0.2, 0], [1, 0.1], [1, 1], [0, 1]], "ease": "hold"}, {"tMs": 300, "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}]}}""")
        assertNull(textNotDrawn(layer))
        assertEquals("text with a pin", textNotDrawn(layer, asMatte = true))
        val pin = textItem(layer, 0, 30).pin!!
        assertEquals(Rect(0.0, 0.0, 1.0, 1.0), pin.rect)
        assertEquals(0.1, pinCorners(pin, 49.0)[0], 1e-9); assertEquals(0.05, pinCorners(pin, 49.0)[3], 1e-9)
        assertEquals(listOf(0.2, 0.0), pinCorners(pin, 250.0).take(2)) // held
        assertEquals(listOf(0.0, 0.0), pinCorners(pin, 299.0).take(2)) // the last key, a ms early
    }

    /** `fonts.ts BUNDLED_FONTS` read as text: the one list both renderers must agree on. */
    @Test
    fun theFontTableEqualsTheWebRenderers() {
        val source = File(repo, "engine/renderer/src/lib/fonts.ts").readText()
        val files = Regex("""import (\w+) from "\.\./fonts/([^"]+\.ttf)(?:\?inline)?";""").findAll(source).associate { it.groupValues[1] to it.groupValues[2] }
        val web = Regex("""\{ family: "([^"]+)", src: (\w+), descriptors: \{([^}]*)\} \}""").findAll(source).map { m ->
            val descriptors = m.groupValues[3]
            fun value(name: String) = Regex("""$name: "([^"]+)"""").find(descriptors)?.groupValues?.get(1)
            val weight = (value("weight") ?: "400").split(" ").map { it.toInt() }
            val stretch = (value("stretch") ?: "100%").split(" ").map { it.removeSuffix("%").toDouble() }
            FontFace(
                m.groupValues[1], files.getValue(m.groupValues[2]), weight.first()..weight.last(),
                width = if (100.0 in stretch.first()..stretch.last()) 100.0 else stretch.first(),
                sizeAdjust = (value("sizeAdjust") ?: "100%").removeSuffix("%").toDouble() / 100,
            )
        }.toList()
        assertEquals(23, web.size)
        assertEquals(web.map { it.copy(sizeAdjust = 0.0) }, BUNDLED_FONTS.map { it.copy(sizeAdjust = 0.0) })
        web.zip(BUNDLED_FONTS).forEach { (a, b) -> assertEquals(a.sizeAdjust, b.sizeAdjust, 1e-9) }
        // the files Gradle packs as assets, each with its licence beside it
        val fonts = File(repo, "engine/renderer/src/fonts")
        for (face in BUNDLED_FONTS) {
            assertTrue(face.file, File(fonts, face.file).isFile)
            assertTrue(face.file, File(fonts, "OFL-" + face.file.substringBefore("-") + ".txt").isFile)
        }
    }

    @Test
    fun everyFontATemplateNamesIsBundled() { // as engine/renderer fonts.test.ts
        val templates = File(repo, "templates").listFiles { f -> f.name.endsWith(".json") }!!
        assertTrue(templates.isNotEmpty())
        var texts = 0
        for (file in templates) {
            val layers = JSONObject(file.readText()).getJSONArray("layers")
            for (i in 0 until layers.length()) {
                val layer = layers.getJSONObject(i)
                if (layer.getString("type") != "text") continue
                val style = layer.getJSONObject("style")
                assertNotNull("${file.name} ${layer.getString("id")}", fontFace(style.getString("fontFamily"), style.optInt("weight", 400)))
                texts++
            }
        }
        assertTrue(texts > 0)
    }

    @Test
    fun aTextLayerBecomesAnItemOrIsListed() {
        val layer = JSONObject(
            """{"id": "t1", "type": "text", "startMs": 500, "endMs": 2500, "text": "GOA", "position": {"x": 0.3, "y": 0.8},
              "style": {"fontFamily": "Impact", "weight": 900, "sizeRel": 0.1, "color": "#FF000080", "letterSpacing": 0.2,
                        "align": "left", "scaleY": 1.5, "italic": true},
              "animation": {"in": "scramble", "durationMs": 1400},
              "tracks": {"opacity": [{"tMs": 0, "v": 0}, {"tMs": 100, "v": 1}]}}""",
        )
        assertNull(textNotDrawn(layer))
        val t = textItem(layer, 4, 30)
        assertEquals(
            TextItem("t1", 4, 15, 75, "GOA", 0.3, 0.8, "Impact", 900, true, 0.1, 0x80FF0000.toInt(), 0.2, "left", 1.5, "scramble", "none", 1400,
                listOf(OpacityKey(0, 0f, "linear"), OpacityKey(100, 1f, "linear"))),
            t,
        )
        val plain = JSONObject("""{"id": "t2", "type": "text", "startMs": 0, "endMs": 20, "text": "A",
            "style": {"fontFamily": "Arial", "sizeRel": 0.1, "color": "#102030"}}""")
        val p = textItem(plain, 0, 30)
        assertEquals(1L, p.endFrame) // at least one frame, as the web renderer's Sequence
        assertEquals(listOf(0.5, 0.5, 0.0, 1.0), listOf(p.x, p.y, p.letterSpacing, p.scaleY))
        assertEquals(0xFF102030.toInt(), p.color); assertEquals(400L, p.animMs); assertEquals("center", p.align)
        assertEquals(0.0, p.outlineRel, 0.0) // filled letters
        val lined = JSONObject(plain.toString()).apply { getJSONObject("style").put("outlineRel", 0.003) }
        assertNull(textNotDrawn(lined)); assertEquals(0.003, textItem(lined, 0, 30).outlineRel, 0.0)

        fun with(extra: String) = JSONObject(plain.toString()).apply { JSONObject(extra).let { e -> e.keys().forEach { put(it, e.get(it)) } } }
        assertEquals(null, textNotDrawn(plain)) // a matte source is decided by the plan (RenderPlanTest)
        assertEquals("text through a matte", textNotDrawn(with("""{"matte": {"layerId": "x"}}""")))
        // a straight wipe and transform tracks are drawn (v11's lyrics); not when the text is a matte
        assertNull(textNotDrawn(with("""{"clip": {"shape": "rect", "dir": "left"}, "tracks": {"clipProgress": [], "rotate": []}}""")))
        // a blurred text is drawn (v23's glow), not one that is also clipped
        assertNull(textNotDrawn(with("""{"tracks": {"blur": [], "rotate": []}}""")))
        assertEquals("text with a blur and a clip", textNotDrawn(with("""{"clip": {"shape": "rect", "dir": "left"}, "tracks": {"blur": []}}""")))
        // blurred, then turned 30 degrees and shrunk to 0.5: half the sigma in the frame
        assertEquals(3.0, textBlurSigma(6.0, listOf(0.433, -0.25, 10.0, 0.25, 0.433, 20.0)), 1e-3)
        assertEquals("text with a clip or block tracks", textNotDrawn(with("""{"clip": {"shape": "rect"}}"""), asMatte = true))
        assertEquals("text with a clip that is not a straight rect", textNotDrawn(with("""{"clip": {"shape": "rect", "dir": "topLeft"}}""")))
        assertEquals("text with a clip that is not a straight rect", textNotDrawn(with("""{"clip": {"shape": "ellipse"}}""")))
        assertEquals("text with slices", textNotDrawn(with("""{"slices": {"count": 4}}""")))
        assertEquals("text with a blend", textNotDrawn(with("""{"blend": "screen"}""")))
        // white letters in a difference blend are drawn (v6's and v27's words); another colour is not
        val base = with("""{"blend": "difference"}""")
        base.getJSONObject("style").put("color", "#ffffff")
        assertNull(textNotDrawn(base)); assertEquals(true, textItem(base, 0, 30).difference)
        base.getJSONObject("style").put("color", "#DF0909")
        assertEquals("text with a blend", textNotDrawn(base))
        assertEquals("text with block tracks", textNotDrawn(with("""{"tracks": {"opacity": [], "grayscale": []}}""")))
        val unknown = with("{}").apply { getJSONObject("style").put("fontFamily", "Papyrus") }
        assertEquals("text in a font that is not bundled", textNotDrawn(unknown))
    }
}
