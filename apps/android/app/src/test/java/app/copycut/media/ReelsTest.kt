package app.copycut.media

import java.nio.file.Files
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ReelsTest {
    @Test
    fun newestFirstAndRemovedWithItsProject() {
        val dir = Files.createTempDirectory("reels").toFile()
        val store = Reels(dir)
        assertTrue(store.load().isEmpty())
        store.add(Reel("a", "content://a", "travel_v10", 1, 26, 26), JSONObject().put("id", "a"))
        store.add(Reel("b", "content://b", "travel_v11", 2, 22, 20), JSONObject().put("id", "b"))
        assertEquals(listOf("b", "a"), Reels(dir).load().map { it.id })
        assertEquals(20, Reels(dir).load().first().filled)
        assertTrue(dir.resolve("reels/a.json").isFile)
        assertEquals(listOf("b"), store.delete("a").map { it.id })
        assertFalse(dir.resolve("reels/a.json").exists())
        dir.deleteRecursively()
    }
}
