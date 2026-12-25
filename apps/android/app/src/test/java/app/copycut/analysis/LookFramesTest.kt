package app.copycut.analysis

import java.io.File
import java.nio.FloatBuffer
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class LookFramesTest {
    private val repo = File("../../..")

    /** The phone must prepare frames with the matcher's own settings, or its vectors mean something else. */
    @Test
    fun settingsAreTheMatchers() {
        val config = File(repo, "engine/footage/src/copycut_footage/match_config.toml").readText()
        fun value(key: String) = Regex("(?m)^$key\\s*=\\s*([0-9.]+)").find(config)!!.groupValues[1].toDouble()
        assertEquals(value("embed_fps"), LOOKS_PER_SECOND, 0.0)
        assertEquals(value("embed_height"), LOOKS_SIDE.toDouble(), 0.0)
        assertEquals(value("tile_max_aspect"), LOOKS_TILE_MAX_ASPECT, 0.0)
        assertEquals(value("max_tiles"), LOOKS_MAX_TILES.toDouble(), 0.0)
    }

    @Test
    fun frameSizeIsThePythonOne() {
        assertEquals(398 to 224, looksFrameSize(3840, 2160))
        assertEquals(126 to 224, looksFrameSize(1080, 1920))
        assertEquals(298 to 224, looksFrameSize(1440, 1080)) // 298.67 / 2 = 149.33 -> 149
        assertEquals(224 to 224, looksFrameSize(1080, 1080))
        assertEquals(336 to 224, looksFrameSize(1620, 1080))
    }

    @Test
    fun aSampleShowsTheLastFrameBeforeItsHalfSecond() {
        assertEquals(500_000, looksLimitUs(0))
        assertEquals(4_500_000, looksLimitUs(4))
    }

    @Test
    fun tilesAreThePythonOnes() {
        assertEquals(listOf(Tile(0, 0, 199, 224), Tile(199, 0, 398, 224)), looksTiles(398, 224))
        assertEquals(listOf(Tile(0, 0, 126, 112), Tile(0, 112, 126, 224)), looksTiles(126, 224))
        assertEquals(listOf(Tile(0, 0, 298, 224)), looksTiles(298, 224))
        assertEquals(listOf(Tile(0, 0, 224, 224)), looksTiles(224, 224))
        assertEquals(3, looksTiles(224, 800).size)
    }

    private fun frame(w: Int, h: Int, value: (Int, Int, Int) -> Int) =
        ByteArray(w * h * 3) { i -> value(i / 3 % w, i / 3 / w, i % 3).toByte() }

    @Test
    fun aSquareTileIsOnlyRescaled() {
        val w = LOOKS_SIDE
        val rgba = frame(w, w) { x, y, c -> (x + 2 * y + 50 * c) % 256 }
        val out = FloatBuffer.allocate(3 * w * w)
        looksInput(rgba, w, Tile(0, 0, w, w), out)
        assertEquals(3 * w * w, out.remaining())
        assertEquals((0 / 255f - 0.5f) / 0.5f, out.get(0), 1e-6f)
        assertEquals(((7 + 2 * 3) / 255f - 0.5f) / 0.5f, out.get(3 * w + 7), 1e-6f) // red at x 7, y 3
        assertEquals(((7 + 2 * 3 + 100) / 255f - 0.5f) / 0.5f, out.get(2 * w * w + 3 * w + 7), 1e-6f) // blue
    }

    /** A flat tile stays flat and a ramp stays a ramp through the stretch (numbers from the desktop's processor). */
    @Test
    fun aTileIsStretchedAsTheProcessorDoes() {
        val rgba = frame(398, 224) { x, _, c -> if (c == 0) 200 else if (c == 1) (x * 255 / 397) else 0 }
        val out = FloatBuffer.allocate(3 * LOOKS_SIDE * LOOKS_SIDE)
        looksInput(rgba, 398, Tile(199, 0, 398, 224), out)
        val side = LOOKS_SIDE
        assertEquals((200 / 255f - 0.5f) / 0.5f, out.get(100 * side + 100), 1e-6f)
        // green across the right tile: source levels 127..255 over 199 px, stretched to 224
        val first = out.get(side * side) * 127.5f + 127.5f
        val last = out.get(side * side + side - 1) * 127.5f + 127.5f
        assertEquals(127f, first, 1.01f)
        assertEquals(255f, last, 1.01f)
        var previous = -1f
        for (x in 0 until side) {
            val v = out.get(side * side + x)
            assert(v >= previous) { "the ramp must not fall at $x" }
            previous = v
        }
    }

    @Test
    fun aFramesLookIsTheUnitMeanOfItsTiles() {
        val mean = looksMean(listOf(floatArrayOf(1f, 0f), floatArrayOf(0f, 1f)))
        assertEquals(0.70710677f, mean[0], 1e-6f)
        assertEquals(0.70710677f, mean[1], 1e-6f)
    }

    @Test
    fun shrinkingAveragesWhatLiesUnderEachPixel() {
        // 4 x 2 -> 2 x 1: each output pixel is the mean of a 2 x 2 block
        val src = byteArrayOf(10, 20, 100, 120, 30, 40, 80, 100)
        assertArrayEquals(floatArrayOf(25f, 100f), shrinkArea(src, 4, 2, 2, 1), 1e-4f)
        // 3 -> 2: the middle pixel is shared half and half
        assertArrayEquals(floatArrayOf((30 + 0.5f * 60) / 1.5f, (0.5f * 60 + 90) / 1.5f), shrinkArea(byteArrayOf(30, 60, 90), 3, 1, 2, 1), 1e-4f)
        // the same size: unchanged
        assertArrayEquals(floatArrayOf(1f, 2f, 3f, 4f), shrinkArea(byteArrayOf(1, 2, 3, 4), 2, 2, 2, 2), 1e-4f)
    }

    private fun rgb(y: Float, u: Float, v: Float, kind: YuvKind) =
        yuvToRgb(floatArrayOf(y), floatArrayOf(u), floatArrayOf(v), kind).map { it.toInt() and 0xFF }

    /** The standard matrices: studio-range white, black and grey, and the colour bars' red. */
    @Test
    fun storedValuesBecomeTheStandardsColours() {
        val hd = YuvKind(bt709 = true, fullRange = false)
        assertEquals(listOf(255, 255, 255), rgb(235f, 128f, 128f, hd))
        assertEquals(listOf(0, 0, 0), rgb(16f, 128f, 128f, hd))
        assertEquals(listOf(128, 128, 128), rgb(126f, 128f, 128f, hd)) // (126 - 16) x 255 / 219 = 128.08
        // pure red, whose stored values are whole numbers only to the nearest level
        fun nearRed(c: List<Int>) = assert(c[0] >= 254 && c[1] <= 1 && c[2] <= 1) { "red came out $c" }
        nearRed(rgb(63f, 102f, 240f, hd)) // BT.709
        nearRed(rgb(81f, 90f, 240f, YuvKind(bt709 = false, fullRange = false))) // BT.601
        // the same stored values read with the other standard are a duller red (233)
        assertEquals(233, rgb(63f, 102f, 240f, YuvKind(bt709 = false, fullRange = false))[0])
        assertEquals(listOf(200, 200, 200), rgb(200f, 128f, 128f, YuvKind(bt709 = true, fullRange = true)))
    }

    @Test
    fun aFrameIsStoodUpByItsRotationFlag() {
        // 2 x 1: A B. A quarter turn clockwise puts A on top; 270 puts B on top.
        val ab = byteArrayOf(1, 1, 1, 2, 2, 2)
        assertArrayEquals(ab, turnRgb(ab, 2, 1, 0))
        assertArrayEquals(byteArrayOf(1, 1, 1, 2, 2, 2), turnRgb(ab, 2, 1, 90))
        assertArrayEquals(byteArrayOf(2, 2, 2, 1, 1, 1), turnRgb(ab, 2, 1, 270))
        assertArrayEquals(byteArrayOf(2, 2, 2, 1, 1, 1), turnRgb(ab, 2, 1, 180))
        // 2 x 2: A B / C D turned 90 clockwise reads C A / D B
        val abcd = byteArrayOf(1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4)
        assertArrayEquals(byteArrayOf(3, 3, 3, 1, 1, 1, 4, 4, 4, 2, 2, 2), turnRgb(abcd, 2, 2, 90))
    }
}
