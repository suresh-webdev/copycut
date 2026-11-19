package app.copycut.render

import kotlin.random.Random
import org.json.JSONArray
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
    fun noColourEffectsMeansNoTable() {
        assertTrue(!Colour(JSONArray()).active)
    }
}
