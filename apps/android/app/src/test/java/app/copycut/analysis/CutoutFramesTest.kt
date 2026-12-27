package app.copycut.analysis

import app.copycut.render.Rect
import java.nio.FloatBuffer
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CutoutFramesTest {
    @Test
    fun framesAreShrunkToTheModelsSideNeverEnlarged() {
        assertEquals(1024 to 576, cutoutFrameSize(3840, 2160))
        assertEquals(576 to 1024, cutoutFrameSize(1080, 1920))
        assertEquals(640 to 360, cutoutFrameSize(640, 360))
    }

    @Test
    fun aFlatFrameBecomesTheModelsValueForThatColour() {
        val rgb = ByteArray(8 * 6 * 3) { listOf(255, 0, 124)[it % 3].toByte() }
        val out = FloatBuffer.allocate(3 * CUTOUT_SIDE * CUTOUT_SIDE)
        cutoutInput(rgb, 8, 6, out)
        val plane = CUTOUT_SIDE * CUTOUT_SIDE
        assertEquals(3 * plane, out.remaining())
        assertEquals((1f - 0.485f) / 0.229f, out[0], 1e-4f)
        assertEquals((0f - 0.456f) / 0.224f, out[plane + 5000], 1e-4f)
        assertEquals((124f / 255f - 0.406f) / 0.225f, out[3 * plane - 1], 1e-4f)
    }

    @Test
    fun aSubjectBoxGoesBackThroughTheCoverFit() {
        val whole = Rect(0.0, 0.0, 1.0, 1.0)
        // a 16:9 video in a 9:16 frame shows its middle 31.6%: the screen's centre is the video's centre
        val box = subjectBoxInSource(Rect(0.25, 0.5, 0.5, 0.5), whole, whole, 1080, 1920, 1920, 1080)!!
        val shown = 1080.0 / 1920 * 1080 / 1920 // the share of the video's width on screen
        assertArrayEquals(
            floatArrayOf(((0.5 - shown / 4) * 1024).toFloat(), 512f, ((0.5 + shown / 4) * 1024).toFloat(), 1024f), box, 0.01f,
        )
        // the same shapes: the box is the same share of both
        assertArrayEquals(floatArrayOf(102.4f, 204.8f, 512f, 716.8f), subjectBoxInSource(Rect(0.1, 0.2, 0.4, 0.5), whole, whole, 1080, 1920, 1080, 1920), 0.01f)
        // a subject outside the shot's box is not in the video
        assertNull(subjectBoxInSource(Rect(0.0, 0.0, 0.2, 0.2), Rect(0.5, 0.5, 0.5, 0.5), whole, 1080, 1920, 1080, 1920))
    }

    @Test
    fun aMaskBecomesASoftEdgedMatte() {
        val mask = FloatArray(CUTOUT_MASK_SIDE * CUTOUT_MASK_SIDE) { if (it % CUTOUT_MASK_SIDE < CUTOUT_MASK_SIDE / 2) 12f else -12f }
        assertEquals(0.5, maskShare(mask), 1e-9)
        assertEquals(1.0, maskSure(mask), 1e-9)
        assertEquals(0.0, maskSure(FloatArray(16) { if (it < 8) 1f else -1f }), 1e-9) // a faint answer is not a subject
        val matte = matteOf(mask, 500, 288)
        assertEquals(500 * 288, matte.size)
        assertEquals(255, matte[100 * 500 + 10].toInt() and 0xFF)
        assertEquals(0, matte[100 * 500 + 490].toInt() and 0xFF)
        // the edge (at 249.5 of 500) is a ramp one matte pixel wide, however steep the model's answer
        val edge = (247..252).map { matte[100 * 500 + it].toInt() and 0xFF }
        assertEquals(edge.sortedDescending(), edge)
        assertEquals(listOf(255, 255), edge.take(2))
        assertEquals(listOf(0, 0), edge.takeLast(2))
        assertEquals(255.0, (edge[2] + edge[3]).toDouble(), 1.0)
        // a weak but positive answer inside the subject is wholly subject, not see-through
        val weak = FloatArray(CUTOUT_MASK_SIDE * CUTOUT_MASK_SIDE) { 1.6f }
        assertEquals(255, matteOf(weak, 64, 64)[2000].toInt() and 0xFF)
    }

    @Test
    fun aMaskIsTidied() {
        val side = 16
        val mask = FloatArray(side * side) { -5f }
        for (y in 2..11) for (x in 2..11) mask[y * side + x] = 4f // the subject: 100 pixels
        mask[6 * side + 6] = -3f // a one-pixel hole inside it
        mask[14 * side + 14] = 2f // a speck far away
        val out = cleanMask(mask, side)
        assertEquals(true, out[6 * side + 6] > 0)
        assertEquals(true, out[14 * side + 14] < 0)
        assertEquals(4f, out[5 * side + 5], 0f)
        assertEquals(-5f, out[0], 0f)
        // two subjects of like size are both kept
        for (y in 13..15) for (x in 0..9) mask[y * side + x] = 4f
        assertEquals(true, cleanMask(mask, side)[14 * side + 3] > 0)
    }

    /** The desktop processor's values for three made-up frames, at 400 places each (written once from `Sam2VideoProcessor`). */
    @Test
    fun framesArePreparedAsTheDesktopProcessorPreparesThem() {
        val fixture = org.json.JSONObject(java.io.File("src/test/resources/cutout_input.json").readText())
        val out = FloatBuffer.allocate(3 * CUTOUT_SIDE * CUTOUT_SIDE)
        for (name in fixture.keys()) {
            val case = fixture.getJSONObject(name)
            val (w, h) = case.getInt("w") to case.getInt("h")
            val rgb = ByteArray(w * h * 3)
            for (y in 0 until h) for (x in 0 until w) {
                rgb[(y * w + x) * 3] = (x * 255 / (w - 1)).toByte()
                rgb[(y * w + x) * 3 + 1] = (y * 255 / (h - 1)).toByte()
                rgb[(y * w + x) * 3 + 2] = ((x / 7 + y / 5) % 2 * 200 + 20).toByte()
            }
            cutoutInput(rgb, w, h, out)
            val at = case.getJSONArray("at")
            val worst = (0 until at.length()).maxOf { Math.abs(out[at.getInt(it)] - case.getJSONArray("values").getDouble(it).toFloat()) }
            assertEquals("$name: worst difference $worst", true, worst < 0.05f) // 0.05 is under 3 levels of 255
        }
    }
}
