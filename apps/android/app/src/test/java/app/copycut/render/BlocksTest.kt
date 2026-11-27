package app.copycut.render

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import kotlin.math.cos
import kotlin.math.sin

/** Expected numbers are what `engine/renderer` `lib/blocks.ts` returns for the same input. */
class BlocksTest {
    @Test
    fun trackValueMatchesTheWebRenderer() {
        val track = listOf(TrackKey(0, 1.0, "easeIn"), TrackKey(200, 3.0, "hold"), TrackKey(400, 0.5, "linear"))
        listOf(-1.0 to 1.0, 50.0 to 1.03125, 199.0 to 2.97014975, 200.0 to 3.0, 399.0 to 3.0, 400.0 to 0.5, 900.0 to 0.5)
            .forEach { (t, v) -> assertEquals(v, trackValue(track, t, 1.0), 1e-9) }
        assertEquals(0.5, trackValue(null, 10.0, 0.5), 0.0)
    }

    private val layer = JSONObject(
        """{"id": "a", "clip": {"shape": "rect", "dir": "left"}, "tracks": {
          "opacity": [{"tMs": 0, "v": 0}, {"tMs": 100, "v": 1}],
          "scale": [{"tMs": 0, "v": 1.25, "ease": "easeOut"}, {"tMs": 300, "v": 1}],
          "rotate": [{"tMs": 0, "v": 10}, {"tMs": 300, "v": 0}],
          "x": [{"tMs": 0, "v": 0.1}, {"tMs": 300, "v": 0}],
          "anchorX": [{"tMs": 0, "v": 0.25}],
          "clipProgress": [{"tMs": 0, "v": 0}, {"tMs": 300, "v": 1}],
          "motionSmear": [{"tMs": 0, "v": 40}]}}""",
    )

    @Test
    fun tracksAreReadOneMsLateLikeBlockLook() {
        val blocks = blocksOf(layer)
        assertEquals(setOf("opacity", "scale", "rotate", "x", "anchorX", "clipProgress"), blocks.tracks.keys) // motionSmear is not drawn
        // blockLook(layer, t, 0, 540, 960, 1080, 1920): opacity and `inset(0 <gone>% 0 0)`
        listOf(Triple(0.0, 0.01, 0.99667), Triple(66.6667, 0.676667, 0.77444), Triple(99.0, 1.0, 0.66667), Triple(200.0, 1.0, 0.33))
            .forEach { (t, opacity, gone) ->
                val look = blockLook(blocks, t, 540.0, 960.0, 1080, 1920)
                assertEquals(opacity, look.opacity, 1e-6)
                assertEquals(1 - gone, look.shown!!.x1, 1e-9)
            }
    }

    @Test
    fun transformIsTheInverseOfTheWebRenderersCss() {
        // t = 66.6667: translate(83.64px, 0.00px) rotate(7.744deg) scale(1.11612), origin 25% 50%
        val look = blockLook(blocksOf(layer), 66.6667, 540.0, 960.0, 1080, 1920)
        val (ox, oy) = 0.25 * 540 to 0.5 * 960
        val r = Math.toRadians(7.744)
        for ((lx, ly) in listOf(0.0 to 0.0, 540.0 to 0.0, 135.0 to 480.0, 400.0 to 900.0)) {
            val (dx, dy) = (lx - ox) * 1.11612 to (ly - oy) * 1.11612
            val px = ox + 83.64 + dx * cos(r) - dy * sin(r) // CSS: scale, rotate (clockwise, y down), translate
            val py = oy + dx * sin(r) + dy * cos(r)
            val (u, v) = look.toSource.at(px / 540, py / 960)
            assertEquals(lx / 540, u, 1e-9)
            assertEquals(ly / 960, v, 1e-9)
        }
        assertEquals(Affine(1.0, 0.0, 0.0, 0.0, 1.0, 0.0), blockLook(Blocks(), 0.0, 540.0, 960.0, 1080, 1920).toSource)
    }

    @Test
    fun aTurnedSourceKeepsItsCornersWhereCssRotatePutsThem() {
        // CSS rotate(90deg) about the centre: the media's top left lands on the box's top right
        assertEquals(0.0 to 0.0, turnToMedia(90).at(1.0, 0.0))
        assertEquals(1.0 to 0.0, turnToMedia(90).at(1.0, 1.0))
        assertEquals(0.0 to 0.0, turnToMedia(-90).at(0.0, 1.0))
        assertEquals(1.0 to 0.0, turnToMedia(-90).at(0.0, 0.0)) // anticlockwise: its top right at the top left
        assertEquals(0.0 to 0.0, turnToMedia(180).at(1.0, 1.0))
        assertEquals(0.25 to 0.75, turnToMedia(0).at(0.25, 0.75))
    }

    @Test
    fun rectClipsOpenLikeClipAt() {
        fun shown(dir: String, p: Double) = clipShown(ClipShape("rect", dir), p)
        for (dir in listOf("left", "up", "center", "topRight")) {
            assertNull(shown(dir, 0.0)) // polygon(0 0, 0 0, 0 0)
            assertEquals(Shown(0.0, 0.0, 1.0, 1.0), shown(dir, 1.0))
        }
        assertEquals(Shown(0.0, 0.0, 0.25, 1.0), shown("left", 0.25)) // inset(0 75.000% 0 0)
        assertEquals(Shown(0.75, 0.0, 1.0, 1.0), shown("right", 0.25)) // inset(0 0 0 75.000%)
        assertEquals(Shown(0.0, 0.75, 1.0, 1.0), shown("up", 0.25)) // inset(75.000% 0 0 0)
        assertEquals(Shown(0.0, 0.0, 1.0, 0.25), shown("down", 0.25)) // inset(0 0 75.000% 0)
        assertEquals(Shown(0.375, 0.375, 0.625, 0.625), shown("center", 0.25)) // inset(37.500% 37.500%)
        // the diagonals' polygon corners lie on the edge, the starting corner inside, its opposite outside
        fun onEdge(dir: String, p: Double, u: Double, v: Double) = shown(dir, p)!!.let { assertEquals(it.c, it.a * u + it.b * v, 1e-9) }
        fun inside(dir: String, p: Double, u: Double, v: Double) = shown(dir, p)!!.let { it.a * u + it.b * v <= it.c }
        onEdge("topLeft", 0.25, 0.5, 0.0); onEdge("topLeft", 0.7, 1.0, 0.4); onEdge("topLeft", 0.7, 0.4, 1.0)
        onEdge("topRight", 0.25, 0.5, 0.0); onEdge("topRight", 0.7, 0.0, 0.4); onEdge("topRight", 0.7, 0.6, 1.0)
        onEdge("bottomLeft", 0.25, 0.0, 0.5); onEdge("bottomLeft", 0.7, 1.0, 0.6); onEdge("bottomLeft", 0.7, 0.4, 0.0)
        onEdge("bottomRight", 0.25, 0.5, 1.0); onEdge("bottomRight", 0.7, 0.0, 0.6); onEdge("bottomRight", 0.7, 0.6, 0.0)
        for ((dir, corner) in listOf("topLeft" to (0.0 to 0.0), "topRight" to (1.0 to 0.0), "bottomLeft" to (0.0 to 1.0), "bottomRight" to (1.0 to 1.0))) {
            assertEquals(true, inside(dir, 0.7, corner.first, corner.second))
            assertEquals(false, inside(dir, 0.7, 1 - corner.first, 1 - corner.second))
        }
    }

    @Test
    fun colourFiltersAreTheCssFilterFunctionsInTheWebRenderersOrder() {
        fun run(rgb: DoubleArray, vararg values: Pair<String, Double>): DoubleArray {
            val neutral = mapOf("brightness" to 1.0, "contrast" to 1.0, "saturate" to 1.0, "hue" to 0.0, "invert" to 0.0, "sepia" to 0.0, "grayscale" to 0.0)
            return filtered(colourFilters { (neutral + values).getValue(it) }, rgb)
        }
        val px = doubleArrayOf(0.2, 0.5, 0.9)
        assertArrayEquals(px, run(px), 0.0) // nothing to do: no steps
        assertArrayEquals(doubleArrayOf(0.8, 0.5, 0.1), run(px, "invert" to 1.0), 1e-9)
        assertArrayEquals(doubleArrayOf(0.3, 0.75, 1.0), run(px, "brightness" to 1.5), 1e-9) // clamped
        assertArrayEquals(doubleArrayOf(0.05, 0.5, 1.0), run(px, "contrast" to 1.5), 1e-9)
        val luma = 0.2126 * 0.2 + 0.7152 * 0.5 + 0.0722 * 0.9
        assertArrayEquals(doubleArrayOf(luma, luma, luma), run(px, "grayscale" to 1.0), 1e-9)
        assertArrayEquals(doubleArrayOf(0.2 + (luma - 0.2) / 2, 0.5 + (luma - 0.5) / 2, 0.9 + (luma - 0.9) / 2), run(px, "grayscale" to 0.5), 1e-9)
        assertArrayEquals(doubleArrayOf(0.6332, 0.564, 0.4393), run(px, "sepia" to 1.0), 1e-9)
        val flat = 0.213 * 0.2 + 0.715 * 0.5 + 0.072 * 0.9
        assertArrayEquals(doubleArrayOf(flat, flat, flat), run(px, "saturate" to 0.0), 1e-9)
        assertArrayEquals(px, run(px, "hue" to 360.0), 1e-9)
        // hue-rotate(90deg): the Filter Effects matrix with cos 0, sin 1
        assertArrayEquals(doubleArrayOf(0.9, 0.356 * 0.2 + 0.855 * 0.5 - 0.211 * 0.9, -0.574 * 0.2 + 1.43 * 0.5 + 0.144 * 0.9), run(px, "hue" to 90.0), 1e-9)
        // order: brightness before invert (0.6 → 1 → 0); the other way round would give 0.8
        assertArrayEquals(doubleArrayOf(0.0, 0.0, 0.0), run(doubleArrayOf(0.6, 0.6, 0.6), "invert" to 1.0, "brightness" to 2.0), 1e-9)
        // a negative in black and white: invert, then grayscale
        val negative = 0.2126 * 0.8 + 0.7152 * 0.5 + 0.0722 * 0.1
        assertArrayEquals(doubleArrayOf(negative, negative, negative), run(px, "grayscale" to 1.0, "invert" to 1.0), 1e-9)
    }
}
