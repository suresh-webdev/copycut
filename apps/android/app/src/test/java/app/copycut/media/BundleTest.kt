package app.copycut.media

import java.io.File
import java.nio.file.Files
import java.util.zip.ZipFile
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BundleTest {
    @Test
    fun theBundleHoldsOnlyTheManifestAndEachClipsProfile() {
        val dir = Files.createTempDirectory("bundle").toFile()
        val key = "c".repeat(64)
        File(dir, "profiles/$key").mkdirs()
        File(dir, "profiles/$key/profile.json").writeText("{}")
        File(dir, "profiles/$key/embeddings.f32").writeBytes(ByteArray(8))
        File(dir, "profiles/other").mkdirs() // a profile not in this match: must not be sent
        File(dir, "profiles/other/profile.json").writeText("{}")
        val out = File(dir, "match.zip")
        buildBundle(listOf(ClipFacts(key, 12_000, 1080, 1920, 29.97, "hlg")), File(dir, "profiles"), out)
        ZipFile(out).use { z ->
            val names = z.entries().toList().map { it.name }.sorted()
            assertEquals(listOf("$key/embeddings.f32", "$key/profile.json", "manifest.json"), names)
            // the names the server's match_job accepts (no paths, no other files)
            assertTrue(names.all { Regex("^(manifest\\.json|[0-9a-f]{64}/[A-Za-z0-9_.]+)$").matches(it) })
            val clip = JSONObject(z.getInputStream(z.getEntry("manifest.json")).reader().readText())
                .getJSONArray("clips").getJSONObject(0)
            assertEquals(key, clip.getString("key"))
            assertEquals(12_000L, clip.getLong("durationMs"))
            assertEquals(1080 to 1920, clip.getInt("width") to clip.getInt("height"))
            assertEquals("hlg", clip.getString("hdr"))
        }
    }
}
