package app.copycut.templates

import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CatalogueTest {
    private val files = File("../../../templates").listFiles { f -> f.extension == "json" }!!.sortedBy { it.name }

    @Test
    fun everyRepoTemplateIsListed() {
        val items = files.map { templateItem(it.nameWithoutExtension, JSONObject(it.readText())) }
        assertTrue(items.size >= 30)
        assertTrue(items.all { it != null && it.slots > 0 && it.durationMs > 0 })
    }

    /** The count the API gives: footage shots, not the cut-outs laid over them. */
    @Test
    fun slotsLeaveCutOutsOut() {
        val himachal = templateItem("himachal_v1", JSONObject(File("../../../templates/himachal_v1.json").readText()))!!
        assertEquals(76, himachal.slots)
        assertEquals(1080 to 1920, himachal.width to himachal.height)
    }

    @Test
    fun aFilledProjectIsNotATemplate() {
        val doc = JSONObject(files.first().readText()).put("kind", "project")
        assertNull(templateItem("x", doc))
    }
}
