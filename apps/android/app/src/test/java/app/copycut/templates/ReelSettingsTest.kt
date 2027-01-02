package app.copycut.templates

import app.copycut.media.editorExport
import org.junit.Assert.*
import org.junit.Test

class ReelSettingsTest {
    @Test fun greetingNamesIgnoreCaseAndPunctuation() {
        assertTrue(app.copycut.media.greetingFile("Happy_New-Year 2027.jpg"))
        assertTrue(app.copycut.media.greetingFile("HAPPY birthday.png"))
        assertFalse(app.copycut.media.greetingFile("Birthday party.jpg"))
    }

    @Test fun exportPreservesOrientationAndUsesEvenSides() {
        assertEquals(ExportSize(1920, 1080), exportSize(960, 540, 1080))
        assertEquals(ExportSize(720, 1280), exportSize(1080, 1920, 720))
        assertEquals(ExportSize(2160, 3840), exportSize(1080, 1920, 2160))
        assertEquals(0, exportSize(1276, 718, 720).width % 2)
    }

    @Test fun sizeFollowsBitrateDurationAndSound() {
        assertEquals("25.3 MB", ExportSize(1080, 1920).estimate(10000, true))
        assertEquals("10.0 MB", ExportSize(1280, 720).estimate(10000, false))
        assertEquals("5.0 MB", ExportSize(960, 540).estimate(10000, false))
    }

    @Test fun newStyleClearsOnlyCurrentChoices() {
        val prior = TemplatesState(selection = listOf("old"), indexCount = 42, music = "oldSong", silent = true)
        val next = prior.forStyle(TemplateItem("city", 5000, 1080, 1920, 3))
        assertTrue(next.selection.isEmpty())
        assertNull(next.music)
        assertFalse(next.silent)
        assertEquals(42, next.indexCount)
    }

    @Test fun editorExportsExcludedFromAutomaticGallery() {
        assertTrue(editorExport("Movies/DaVinci Resolve/", "test.mp4"))
        assertTrue(editorExport("Movies/", "CopyCut-123.mp4"))
        assertTrue(editorExport("Movies/CapCut/", "film.mp4"))
        assertFalse(editorExport("DCIM/Camera", "VID_123.mp4"))
    }
}
