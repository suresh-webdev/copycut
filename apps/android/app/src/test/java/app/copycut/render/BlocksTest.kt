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
          "sliceAmount": [{"tMs": 0, "v": 1}]}}""",
    )

    @Test
    fun smearAndBlurScaleWithTheOutputLikeBlockLook() {
        val blocks = blocksOf(JSONObject(
            """{"id": "a", "tracks": {
              "motionSmear": [{"tMs": 0, "v": 40}, {"tMs": 300, "v": 0}], "smearAngle": [{"tMs": 0, "v": -30}],
              "blur": [{"tMs": 0, "v": 14, "ease": "easeOut"}, {"tMs": 300, "v": 0}],
              "radialSmear": [{"tMs": 0, "v": 0.8}, {"tMs": 300, "v": 0}], "anchorX": [{"tMs": 0, "v": 0.25}]}}""",
        ))
        // blockLook(layer, t, 0, 540, 960, 1080, 1920): smear dx / dy, `blur(<px>px)`, radialSmear amount
        listOf(
            listOf(0.0, 61.37874861784822, -35.43703703703703, 24.64, 0.7973333333333333),
            listOf(66.6667, 47.693402061053895, -27.53579851851851, 11.56, 0.6195554666666667),
            listOf(200.0, 20.322729475474826, -11.73333333333333, 0.89, 0.264),
            listOf(298.9, 0.020528009571189904, -0.011851851851853702, 0.0, 0.0002666666666667483), // blur(0.00px)
        ).forEach { (t, dx, dy, blur, radial) ->
            val look = blockLook(blocks, t, 540.0, 960.0, 1080, 1920)
            assertEquals(dx, look.smear!!.first, 1e-9)
            assertEquals(dy, look.smear!!.second, 1e-9)
            assertEquals(blur, look.blurPx, 0.0)
            assertEquals(radial, look.radial!!.amount, 1e-12)
            assertEquals(0.25 to 0.5, look.radial!!.originX to look.radial!!.originY) // origin "25% 50%"
        }
        val over = blockLook(blocks, 299.0, 540.0, 960.0, 1080, 1920) // every track at 0: nothing to draw
        assertNull(over.smear)
        assertNull(over.radial)
        assertEquals(0.0, over.blurPx, 0.0)
        // output 1914 x 1080: a smear of 118 at 90 degrees is (7e-15, 118), `blur(28.00px)`
        val wide = blockLook(Blocks(mapOf("motionSmear" to listOf(TrackKey(0, 118.0, "linear")), "smearAngle" to listOf(TrackKey(0, 90.0, "linear")), "blur" to listOf(TrackKey(0, 28.0, "linear")))), 0.0, 1914.0, 1080.0, 1914, 1080)
        assertEquals(118.0, wide.smear!!.second, 1e-9)
        assertEquals(28.0, wide.blurPx, 0.0)
        assertEquals(true, wide.unclipped)
    }

    @Test
    fun motionSmearTapsAreTheWebRenderersCopiesMovedByWholePixels() {
        // MotionSmear.tsx for dx 37.3, dy -12: feOffset dx -18.65, -15.5417, ... 18.65 and dy 6, 5, ... -6,
        // mixed k2 = n/(n+1), k3 = 1/(n+1): equal weights. A tap reads where the moved copy came from.
        val taps = smearTaps(37.3, -12.0)
        assertEquals(listOf(19.0, 16.0, 12.0, 9.0, 6.0, 3.0, 0.0, -3.0, -6.0, -9.0, -12.0, -16.0, -19.0), taps.map { it.dx + 0.0 })
        assertEquals(listOf(-6.0, -5.0, -4.0, -3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0), taps.map { it.dy + 0.0 })
        taps.forEach { assertEquals(1.0 / 13, it.weight, 0.0) }
        // Chrome's steps on a still (a white rectangle's edge, scale 1): halves round up, on both sides
        assertEquals(listOf(-59, -49, -39, -29, -20, -10, 0, 10, 20, 30, 39, 49, 59), smearTaps(118.0, 0.0).map { -it.dx.toInt() })
        val slanted = smearTaps(37.3 * cos(Math.PI / 6), 37.3 * sin(Math.PI / 6)) // 37.3 px at 30 degrees
        assertEquals(listOf(-16, -13, -11, -8, -5, -3, 0, 3, 5, 8, 11, 13, 16), slanted.map { -it.dx.toInt() })
        assertEquals(listOf(-9, -8, -6, -5, -3, -2, 0, 2, 3, 5, 6, 8, 9), slanted.map { -it.dy.toInt() })
    }

    @Test
    fun radialSmearAveragesTheWebRenderersEightScales() {
        // VideoRegion.tsx: the picture, then scale(1 + 0.32 * amount * (i + 1) / 7) for i = 0..6
        assertArrayEquals(doubleArrayOf(1.0, 1.0 + 0.32 * 0.5 / 7, 1.0 + 0.32 * 0.5 * 2 / 7, 1.0 + 0.32 * 0.5 * 3 / 7, 1.0 + 0.32 * 0.5 * 4 / 7, 1.0 + 0.32 * 0.5 * 5 / 7, 1.0 + 0.32 * 0.5 * 6 / 7, 1.16), radialScales(0.5), 1e-12)
        // laid over at opacity 1 / (i + 2), every copy ends with the same share
        var shares = listOf(1.0)
        for (i in 0 until 7) shares = shares.map { it * (1 - 1.0 / (i + 2)) } + 1.0 / (i + 2)
        shares.forEach { assertEquals(1.0 / RADIAL_TAPS, it, 1e-12) }
    }

    /** [signal] through [taps] at pixel [x], a tap between two pixels read as the texture's linear filter does. */
    private fun through(taps: List<Pair<Double, Double>>, signal: (Int) -> Double, x: Int): Double = taps.sumOf { (offset, weight) ->
        val at = Math.floor(x + offset).toInt()
        val f = x + offset - at
        weight * (signal(at) * (1 - f) + signal(at + 1) * f)
    }

    @Test
    fun blurTapsAreAGaussianOutToThreeSigma() {
        for (sigma in listOf(0.89, 3.0, 11.56, 28.0, 49.78)) {
            val taps = blurTaps(sigma)
            val radius = Math.ceil(3 * sigma).toInt()
            assertEquals(1.0, taps.sumOf { it.second }, 1e-12)
            assertEquals(true, taps.size <= MAX_TAPS && taps.all { Math.abs(it.first) <= radius })
            val gauss = (-radius..radius).map { Math.exp(-it * it / (2 * sigma * sigma)) }
            val signal = { i: Int -> ((i * 37 % 11) + if (i > 3) 20 else 0).toDouble() }
            val direct = (-radius..radius).sumOf { gauss[it + radius] * signal(5 - it) } / gauss.sum()
            assertEquals(direct, through(taps, signal, 5), 1e-9)
        }
        // Chrome's `blur(10px)` of a white box on a still, from its edge inward: (pixel - background) / (white - background).
        // Nothing lies outside the box, so its edge is half there.
        val box = { i: Int -> if (i in 0 until 300) 1.0 else 0.0 }
        listOf(146, 155, 164, 173, 180, 188).forEachIndexed { x, pixel ->
            assertEquals((pixel - 32) / 221.0, through(blurTaps(10.0), box, x), 0.006)
        }
    }

    @Test
    fun aBlurTooWideForOnePassIsSeveralNarrowerOnes() {
        assertEquals(listOf(28.0), blurPasses(28.0))
        assertEquals(listOf(50.0), blurPasses(50.0))
        val passes = blurPasses(120.0)
        assertEquals(6, passes.size)
        assertEquals(120.0 * 120.0, passes.sumOf { it * it }, 1e-9) // variances add
        passes.forEach { assertEquals(true, blurTaps(it).size <= MAX_TAPS) }
    }

    @Test
    fun tracksAreReadOneMsLateLikeBlockLook() {
        val blocks = blocksOf(layer)
        assertEquals(setOf("opacity", "scale", "rotate", "x", "anchorX", "clipProgress", "sliceAmount"), blocks.tracks.keys)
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

    @Test
    fun otherClipShapesAreTheOutlinesTheWebRendererWrites() {
        // expected: the strings `blocks.ts clipAt` returned for the same input (2026-11-28)
        fun outline(clip: ClipShape, p: Double, w: Double, h: Double) = clipRegion(clip, p, w, h)!!.outline!!
        // circle(270.0px at 540px 405px); circle(826.1px at 324px 1344px)
        assertEquals(Triple(540.0, 405.0, 270.0), outline(ClipShape("ellipse"), 0.4, 1080.0, 810.0).circle)
        assertEquals(Triple(324.0, 1344.0, 826.1), outline(ClipShape("ellipse", cx = 0.3, cy = 0.7), 0.75, 1080.0, 1920.0).circle)
        assertEquals(
            listOf(540.0 to -270.0, 718.5 to 159.3, 1182.0 to 196.4, 828.9 to 498.9, 936.8 to 951.1,
                540.0 to 708.8, 143.2 to 951.1, 251.1 to 498.9, -102.0 to 196.4, 361.5 to 159.3),
            outline(ClipShape("star"), 0.5, 1080.0, 810.0).polygons.single(),
        )
        val triangle = ClipShape("polygon", cx = 0.4, cy = 0.5, points = listOf(0.0 to 0.0, 1.0 to 0.2, 0.6 to 1.0))
        assertEquals(listOf(172.8 to 162.0, 820.8 to 259.2, 561.6 to 648.0), outline(triangle, 0.6, 1080.0, 810.0).polygons.single())
        // inset(15.000% 15.000% round 162.0px)
        assertEquals(0.15 to 162.0, outline(ClipShape("roundRect", radius = 0.2), 0.7, 1080.0, 810.0).round)
        val tiles = ClipShape("tiles", cols = 3, rows = 2, order = listOf(4, 0, 5, 1, 3, 2))
        // path('M360.000 405.000H720.000V810.000H360.000z'): the first tile already at 0
        assertEquals(listOf(listOf(360.0 to 405.0, 720.0 to 405.0, 720.0 to 810.0, 360.0 to 810.0)), outline(tiles, 0.0, 1080.0, 810.0).polygons)
        // ... M360.333 405.500H720.667V811.000H360.333z M0.000 0.000H360.333V405.500H0.000z M720.667 405.500... M360.333 0.000...
        val half = outline(tiles, 0.5, 1081.0, 811.0).polygons
        assertEquals(4, half.size)
        assertEquals(listOf(0.0 to 0.0, 360.333 to 0.0, 360.333 to 405.5, 0.0 to 405.5), half[1])
        assertEquals(listOf(720.667 to 405.5, 1081.0 to 405.5, 1081.0 to 811.0, 720.667 to 811.0), half[2])
        assertEquals(Shown(0.0, 0.0, 1.0, 1.0), clipRegion(tiles, 1.0, 1080.0, 810.0)) // undefined: no clip
        assertNull(clipRegion(ClipShape("ellipse"), 0.0, 1080.0, 810.0)) // polygon(0 0, 0 0, 0 0)
    }

    @Test
    fun everyClipShapeButPathIsReadFromTheProject() {
        val layer = JSONObject("""{"clip": {"shape": "polygon", "cx": 0.2, "points": [[0, 0], [1, 0], [0.5, 1]]}}""")
        assertEquals(ClipShape("polygon", cx = 0.2, points = listOf(0.0 to 0.0, 1.0 to 0.0, 0.5 to 1.0)), blocksOf(layer).clip)
        assertNull(blocksOf(JSONObject("""{"clip": {"shape": "path", "path": "M0 0"}}""")).clip)
    }

    @Test
    fun slicesShiftTheirBandsAsTheWebRendererSeedsThem() {
        // expected: what `shapes.ts hash01` and `blocks.ts blockLook(...).slices` returned (2026-11-28)
        assertEquals(0.19976016788248227, hash01(1, 2, 3), 1e-15)
        assertEquals(0.5237333866293594, hash01(-5, 0, 13), 1e-15)
        assertEquals(0.46537423803337663, hash01(2147483647, 99, 0), 1e-15)
        val layer = JSONObject("""{"id": "cliffside_steps", "slices": {"count": 14, "seed": 124},
            "tracks": {"sliceAmount": [{"tMs": 0, "v": 0.8}]}}""")
        val look = { frame: Int -> blockLook(blocksOf(layer), 100.0, 1080.0, 810.0, 1080, 1920, frame, "cliffside_steps").slices!! }
        assertArrayEquals(doubleArrayOf(-10.4, 46.5, 14.0, -67.4, -59.3, -2.3, -34.8, 22.1, -51.0, 5.9, -26.6, 30.3, 38.4, -42.9), look(5), 1e-9)
        assertArrayEquals(doubleArrayOf(-39.0, 17.9, -14.6, 42.3, 9.8, 66.7, 34.2, -47.1, 1.6, 58.5, 26.0, -55.3, 50.4, -30.9), look(17), 1e-9)
        // no slices without the amount
        assertNull(blockLook(blocksOf(JSONObject("""{"slices": {"count": 4, "seed": 1}}""")), 0.0, 1080.0, 810.0, 1080, 1920).slices)
    }
}
