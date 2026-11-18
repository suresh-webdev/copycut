package app.copycut.media

import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class LibraryTest {
    private val day = 86_400_000L
    private val key = "a".repeat(64)

    private fun zip(dir: File, vararg names: String): File {
        val f = File(dir, "p.zip")
        ZipOutputStream(f.outputStream()).use { z ->
            names.forEach { z.putNextEntry(ZipEntry(it)); z.write("{}".toByteArray()); z.closeEntry() }
        }
        return f
    }

    @Test
    fun proxyKeepsTheAspectWithAShortSideOf540AndNeverUpscales() {
        assertEquals(540 to 960, proxySize(1080, 1920))
        assertEquals(960 to 540, proxySize(3840, 2160))
        assertEquals(320 to 240, proxySize(320, 240))
    }

    @Test
    fun entriesUnusedForSixtyDaysExpire() {
        val now = 100 * day
        val old = Entry("content://a", 0, now - 61 * day)
        val recent = Entry("content://b", 0, now - 59 * day)
        assertEquals(listOf(old), expired(listOf(old, recent), now))
    }

    @Test
    fun libraryRoundTripsAndDeleteRemovesTheProfile() {
        val dir = Files.createTempDirectory("lib").toFile()
        val lib = Library(dir)
        val key2 = lib.unpack(zip(dir, "$key/profile.json"))
        assertEquals(key, key2)
        val a = Entry("content://a", 1, 2, Status.Ready, key)
        val b = Entry("content://b", 3, 4)
        lib.save(listOf(a, b))
        assertEquals(listOf(a, b), lib.load())
        assertEquals(listOf(b), lib.delete(listOf(a), listOf(a, b)))
        assertFalse(File(lib.profiles, key).exists())
        assertEquals(listOf(b), lib.load())
    }

    @Test
    fun aProfileZipCannotWriteOutsideItsFolder() {
        val dir = Files.createTempDirectory("lib").toFile()
        val lib = Library(dir)
        assertThrows(IllegalArgumentException::class.java) { lib.unpack(zip(dir, "../evil.json")) }
        assertThrows(IllegalArgumentException::class.java) { lib.unpack(zip(dir, "$key/../../x")) }
        assertTrue(!File(dir.parentFile, "evil.json").exists())
    }
}
