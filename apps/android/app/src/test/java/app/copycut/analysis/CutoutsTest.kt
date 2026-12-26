package app.copycut.analysis

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

class CutoutsTest {
    /** The loop's numbers are the desktop's, which its `check` holds to the original model. */
    @Test
    fun settingsAreTheDesktopLoops() {
        val source = File("../../../studio/analyzer/src/copycut_analyzer/phone_cutouts.py").readText()
        fun value(name: String) = Regex("(?m)^$name = (\\d+)").find(source)!!.groupValues[1].toLong()
        assertEquals(value("SIDE"), CUTOUT_SIDE.toLong())
        assertEquals(value("MEMORY_FRAMES"), CUTOUT_MEMORY_FRAMES.toLong())
        assertEquals(value("POINTER_FRAMES"), CUTOUT_POINTER_FRAMES.toLong())
        assertEquals(value("PROMPT_SLOT"), CUTOUT_PROMPT_SLOT)
    }

    /** The same cases as `test_phone_cutouts.py`. */
    @Test
    fun eachFrameIsGivenThePromptedFrameAndTheFramesBeforeIt() {
        assertEquals(Earlier(listOf(0), listOf(6L), listOf(0)), earlier(1))
        assertEquals(Earlier(listOf(0, 1, 2), listOf(6L, 1L, 0L), listOf(0, 2, 1)), earlier(3))
        val late = earlier(19)
        assertEquals(listOf(0, 13, 14, 15, 16, 17, 18), late.memories)
        assertEquals(listOf(6L, 5L, 4L, 3L, 2L, 1L, 0L), late.slots)
        assertEquals(listOf(0) + (18 downTo 4), late.pointers)
    }
}
