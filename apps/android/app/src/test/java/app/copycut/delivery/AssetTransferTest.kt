package app.copycut.delivery

import java.io.IOException
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class AssetTransferTest {
    @get:Rule val dir = TemporaryFolder()
    private val asset = Asset("test", 3, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    @Test fun resumesOnlyAtExpectedOffset() {
        val target = dir.newFile()
        val part = dir.newFile()
        assertThrows(IOException::class.java) {
            asset.receive(target, part, 200, null, "ab".byteInputStream()) {}
        }
        assertEquals(2, part.length())
        assertThrows(IOException::class.java) {
            asset.receive(target, part, 206, "bytes 1-2/3", "bc".byteInputStream()) {}
        }
        asset.receive(target, part, 206, "bytes 2-2/3", "c".byteInputStream()) {}
        assertEquals("abc", target.readText())
        assertFalse(part.exists())
    }

    @Test fun invalidDownloadLeavesPreviousFileIntact() {
        val target = dir.newFile().apply { writeText("old") }
        val part = dir.newFile()
        assertThrows(IOException::class.java) {
            asset.receive(target, part, 200, null, "bad".byteInputStream()) {}
        }
        assertEquals("old", target.readText())
        assertFalse(part.exists())
    }

    @Test fun fullResponseReplacesPartialDownload() {
        val target = dir.newFile()
        val part = dir.newFile().apply { writeText("xy") }
        asset.receive(target, part, 200, null, "abc".byteInputStream()) {}
        assertTrue(asset.verified(target))
    }
}
