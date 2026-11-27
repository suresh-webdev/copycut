package app.copycut.render

import kotlin.random.Random
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ColourTest {
    // a real clip's grade from a trip Reel (numbers only): correction + the clean_airy look
    private val effects = JSONArray(
        """[{"type": "color_correct", "params": {"gains": [1.0037, 1.0012, 0.99], "scale": 1.0309, "offset": -0.0079, "gamma": 1.046}}, {"type": "color_grade", "params": {"look": "clean_airy", "strength": 0.8, "curves": {"r": [0.02, 0.0751, 0.1323, 0.1912, 0.2516, 0.3132, 0.3758, 0.439, 0.5025, 0.5661, 0.6295, 0.6925, 0.7546, 0.8157, 0.8754, 0.9335, 0.9896], "g": [0.02, 0.0751, 0.1322, 0.191, 0.2513, 0.3128, 0.3751, 0.438, 0.5012, 0.5645, 0.6276, 0.6901, 0.7518, 0.8124, 0.8716, 0.9292, 0.9848], "b": [0.0296, 0.0836, 0.1396, 0.1972, 0.2563, 0.3165, 0.3776, 0.4393, 0.5012, 0.5633, 0.6251, 0.6863, 0.7468, 0.8062, 0.8643, 0.9207, 0.9752]}, "saturation": 0.92, "skinProtect": 0.5}}]""",
    )

    @Test
    fun matchesThePythonReferenceExactly() {
        // engine/footage grade.apply + look.apply_look on the same inputs
        val expected = mapOf(
            doubleArrayOf(0.2, 0.4, 0.6) to doubleArrayOf(0.198926, 0.386806, 0.576249),
            doubleArrayOf(0.9, 0.7, 0.6) to doubleArrayOf(0.913248, 0.705775, 0.59566),
            doubleArrayOf(0.1, 0.1, 0.1) to doubleArrayOf(0.0943, 0.094061, 0.099192),
            doubleArrayOf(0.8, 0.55, 0.45) to doubleArrayOf(0.806055, 0.54757, 0.441608), // skin tone
            doubleArrayOf(1.0, 1.0, 1.0) to doubleArrayOf(0.991451, 0.987857, 0.980668),
            doubleArrayOf(0.5, 0.5, 0.5) to doubleArrayOf(0.495673, 0.493488, 0.488168),
        )
        val c = Colour(effects)
        for ((input, want) in expected) assertArrayEquals(want, c.apply(input[0], input[1], input[2]), 1e-6)
    }

    @Test
    fun theTableStaysWithinAboutOneLevelOfTheExactFunction() {
        val c = Colour(effects)
        val n = 65
        val cube = c.cube(n)
        fun ch(argb: Int, i: Int) = ((argb shr (16 - 8 * i)) and 0xFF) / 255.0
        val rnd = Random(7)
        var worst = 0.0
        repeat(4000) {
            val p = DoubleArray(3) { rnd.nextDouble() }
            val f = DoubleArray(3) { p[it] * (n - 1) }
            val i0 = IntArray(3) { minOf(n - 2, f[it].toInt()) }
            val t = DoubleArray(3) { f[it] - i0[it] }
            for (channel in 0..2) { // trilinear, as the GPU samples the table
                var v = 0.0
                for (corner in 0..7) {
                    val d = IntArray(3) { (corner shr it) and 1 }
                    val w = (0..2).fold(1.0) { acc, k -> acc * if (d[k] == 1) t[k] else 1 - t[k] }
                    v += w * ch(cube[i0[0] + d[0]][i0[1] + d[1]][i0[2] + d[2]], channel)
                }
                worst = maxOf(worst, Math.abs(v - c.apply(p[0], p[1], p[2])[channel]))
            }
        }
        assertTrue("worst table error ${worst * 255} levels", worst <= 1.25 / 255) // 0.5 of it is the 8-bit table itself
    }

    @Test
    fun theEditorsCinematicLookIsTheWebRenderersCssFilter() {
        // colorGradeFilter at strength 0.5: contrast(1.0600) saturate(0.9500) sepia(0.0400) brightness(0.9900)
        fun css(px: DoubleArray): DoubleArray {
            val c = px.map { 1.06 * it + 0.5 - 0.5 * 1.06 } // Filter Effects 1, on sRGB values
            val s = 0.95
            val sat = listOf(
                (0.213 + 0.787 * s) * c[0] + (0.715 - 0.715 * s) * c[1] + (0.072 - 0.072 * s) * c[2],
                (0.213 - 0.213 * s) * c[0] + (0.715 + 0.285 * s) * c[1] + (0.072 - 0.072 * s) * c[2],
                (0.213 - 0.213 * s) * c[0] + (0.715 - 0.715 * s) * c[1] + (0.072 + 0.928 * s) * c[2],
            )
            val t = 1 - 0.04
            val sepia = listOf(
                (0.393 + 0.607 * t) * sat[0] + (0.769 - 0.769 * t) * sat[1] + (0.189 - 0.189 * t) * sat[2],
                (0.349 - 0.349 * t) * sat[0] + (0.686 + 0.314 * t) * sat[1] + (0.168 - 0.168 * t) * sat[2],
                (0.272 - 0.272 * t) * sat[0] + (0.534 - 0.534 * t) * sat[1] + (0.131 + 0.869 * t) * sat[2],
            )
            return sepia.map { 0.99 * it }.toDoubleArray()
        }
        fun grade(params: String) = Colour(JSONArray("""[{"type": "color_grade", "params": $params}]"""))
        val look = grade("""{"look": "cinematic", "strength": 0.5}""")
        assertTrue(look.active)
        for (px in listOf(doubleArrayOf(0.2, 0.4, 0.6), doubleArrayOf(0.8, 0.55, 0.45), doubleArrayOf(0.5, 0.5, 0.5))) {
            assertArrayEquals(css(px), look.apply(px[0], px[1], px[2]), 1e-12)
        }
        assertArrayEquals(doubleArrayOf(0.2, 0.4, 0.6), grade("""{"look": "cinematic", "strength": 0}""").apply(0.2, 0.4, 0.6), 1e-12)
        // not a look the web renderer reproduces: nothing is applied there either
        assertTrue(!grade("""{"look": "cinematic", "strength": 1.5}""").active)
        assertTrue(!grade("""{"look": "teal", "strength": 0.5}""").active)
        // after the clip's correction, in the listed order
        val both = Colour(JSONArray(effects.toString()).apply { remove(1); put(JSONObject("""{"type": "color_grade", "params": {"look": "cinematic", "strength": 0.5}}""")) })
        val corrected = Colour(JSONArray(effects.toString()).apply { remove(1) }).apply(0.2, 0.4, 0.6)
        assertArrayEquals(css(corrected), both.apply(0.2, 0.4, 0.6), 1e-12)
    }

    @Test
    fun noColourEffectsMeansNoTable() {
        assertTrue(!Colour(JSONArray()).active)
    }
}
