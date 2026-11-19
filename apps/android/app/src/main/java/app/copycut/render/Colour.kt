package app.copycut.render

import org.json.JSONArray
import org.json.JSONObject

/**
 * A clip's colour effects as one per-pixel function, sampled into a 3D table for Media3's
 * `SingleColorLut` (ADR 0006). Ported line by line from the reference maths, which the web
 * renderer also follows: `engine/footage grade.apply` (color_correct) and `look.apply_look` +
 * `skin_mask` (an auto look's tables, saturation and skin protection). Every step is a function
 * of the pixel's own colour, so a table reproduces it up to its resolution. Pure.
 */
class Colour(effects: JSONArray) {
    private val correct: Correct? = find(effects, "color_correct")?.let(::Correct)
    private val look: Look? = find(effects, "color_grade")?.takeIf { it.has("curves") }?.let(::Look)

    /** `color_correct` params, read once (a 65-point table evaluates [apply] 274,625 times). */
    private class Correct(p: JSONObject) {
        val gains = DoubleArray(3) { p.getJSONArray("gains").getDouble(it) }
        val scale = p.getDouble("scale")
        val offset = p.getDouble("offset")
        val gamma = p.getDouble("gamma")
    }

    /** True when there is something to apply (else no table is needed). */
    val active: Boolean get() = correct != null || look != null

    /** One sRGB pixel (0-1 per channel) through correction, then the look. */
    fun apply(r: Double, g: Double, b: Double): DoubleArray {
        var px = doubleArrayOf(r, g, b)
        correct?.let { c ->
            px = DoubleArray(3) { i -> Math.pow(clamp01(px[i] * c.gains[i] * c.scale + c.offset), c.gamma) }
        }
        look?.let { px = applyLook(px, it) }
        return px
    }

    /**
     * The table Media3 expects: [n][n][n] indexed [R][G][B], ARGB ints. 65 points per channel:
     * the skin-protection mask is steep, and 33 points left up to 1.8 colour levels of error;
     * 65 keeps it within 1.25 (0.5 of it is the 8-bit table itself), as the unit test checks.
     */
    fun cube(n: Int = 65): Array<Array<IntArray>> = Array(n) { ri ->
        Array(n) { gi ->
            IntArray(n) { bi ->
                val out = apply(ri / (n - 1.0), gi / (n - 1.0), bi / (n - 1.0))
                fun byte(v: Double) = Math.round(clamp01(v) * 255).toInt()
                (0xFF shl 24) or (byte(out[0]) shl 16) or (byte(out[1]) shl 8) or byte(out[2])
            }
        }
    }

    /** A look's params, read once: the strength-scaled tables and saturation. */
    private class Look(p: JSONObject) {
        private val st = p.getDouble("strength")
        val tables = Array(3) { c ->
            val t = p.getJSONObject("curves").getJSONArray("rgb"[c].toString())
            DoubleArray(t.length()) { i -> (1 - st) * (i / (t.length() - 1.0)) + st * t.getDouble(i) }
        }
        val saturation = 1 + st * (p.getDouble("saturation") - 1)
        val skinProtect = p.getDouble("skinProtect")
    }

    companion object {
        private fun find(effects: JSONArray, type: String): JSONObject? =
            (0 until effects.length()).map { effects.getJSONObject(it) }
                .firstOrNull { it.getString("type") == type }?.getJSONObject("params")

        fun clamp01(v: Double) = v.coerceIn(0.0, 1.0)

        /** `look.skin_mask`: 0-1, how skin-coloured a pixel is (colour only, no detection). */
        fun skinMask(r: Double, g: Double, b: Double): Double {
            val a1 = clamp01(20.0 * (r - g) - 0.2)
            val a2 = clamp01(15.0 * (g - b))
            val a3 = clamp01(2.4 - 4.0 * (r - b))
            return a1 * a2 * a3
        }

        /** `look._table`: SVG feFuncX type="table", linear between evenly spaced points. */
        fun table(v: Double, t: DoubleArray): Double {
            val n = t.size - 1
            val k = minOf(n - 1, (v * n).toInt())
            return t[k] + (v * n - k) * (t[k + 1] - t[k])
        }

        /** `look.apply_look`: strength-scaled tables → saturate matrix → skin-weighted blend. */
        fun applyLook(px: DoubleArray, p: JSONObject): DoubleArray = applyLook(px, Look(p))

        private fun applyLook(px: DoubleArray, p: Look): DoubleArray {
            val curved = DoubleArray(3) { c -> table(px[c], p.tables[c]) }
            val s = p.saturation
            val (cr, cg, cb) = Triple(curved[0], curved[1], curved[2])
            val sat = doubleArrayOf(
                clamp01((0.213 + 0.787 * s) * cr + (0.715 - 0.715 * s) * cg + (0.072 - 0.072 * s) * cb),
                clamp01((0.213 - 0.213 * s) * cr + (0.715 + 0.285 * s) * cg + (0.072 - 0.072 * s) * cb),
                clamp01((0.213 - 0.213 * s) * cr + (0.715 - 0.715 * s) * cg + (0.072 + 0.928 * s) * cb),
            )
            val keep = 1 - p.skinProtect * skinMask(px[0], px[1], px[2])
            return DoubleArray(3) { i -> keep * sat[i] + (1 - keep) * px[i] }
        }
    }
}
