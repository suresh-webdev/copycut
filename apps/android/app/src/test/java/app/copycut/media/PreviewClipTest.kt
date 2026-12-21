package app.copycut.media

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Test

class PreviewClipTest {
    @Test
    fun previewKeepsTheAbsoluteSourceInterval() {
        val clip = previewClipping(133, 2_567)
        assertEquals(133L, clip.startPositionMs)
        assertEquals(2_567L, clip.endPositionMs)
        assertFalse(clip.relativeToDefaultPosition)
        assertFalse(clip.relativeToLiveWindow)
        assertFalse(clip.startsAtKeyFrame)
    }

    @Test
    fun previewRefusesInvalidRanges() {
        assertThrows(IllegalArgumentException::class.java) { previewClipping(-1, 100) }
        assertThrows(IllegalArgumentException::class.java) { previewClipping(100, 100) }
        assertThrows(IllegalArgumentException::class.java) { previewClipping(100, 99) }
    }
}
