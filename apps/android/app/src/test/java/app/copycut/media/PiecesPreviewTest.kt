package app.copycut.media

import app.copycut.data.ApiException
import java.io.File
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class PiecesPreviewTest {
    @get:Rule
    val tmp = TemporaryFolder()

    private class FakeJob(
        private val createdVersion: Int = 3,
        private val readyVersion: Int = 3,
        private val cancelWhileWaiting: Boolean = false,
        private val wrongTarget: Boolean = false,
    ) : PiecePreviewJob {
        private val jobId = "a".repeat(32)
        val calls = mutableListOf<String>()
        override suspend fun create(): JSONObject {
            calls += "create"
            val target = if (wrongTarget) "https://example.invalid/upload" else "/dev/transfers/$jobId"
            return JSONObject().put("jobId", jobId).put("projectVersion", createdVersion)
                .put("upload", JSONObject().put("url", target))
        }
        override suspend fun upload(target: String, bundle: File) {
            assertEquals("/dev/transfers/$jobId", target)
            assertEquals("prepared bundle", bundle.readText())
            calls += "upload"
        }
        override suspend fun state(id: String): JSONObject {
            assertEquals(jobId, id)
            calls += "state"
            if (cancelWhileWaiting) {
                currentCoroutineContext().cancel()
                yield()
            }
            return JSONObject().put("status", "ready").put("projectVersion", readyVersion)
        }
        override suspend fun download(id: String, output: File) {
            assertEquals(jobId, id)
            calls += "download"
            output.writeText("preview")
        }
        override suspend fun delete(id: String) {
            assertEquals(jobId, id)
            yield() // cleanup must be able to suspend after the parent was cancelled
            calls += "delete"
        }
    }

    @Test
    fun downloadsMatchingVersionAndDeletesTheJob() = runBlocking {
        val bundle = tmp.newFile().apply { writeText("prepared bundle") }
        val output = File(tmp.root, "preview.mp4")
        val job = FakeJob()
        fetchPiecePreview(job, 3, bundle, output)
        assertEquals(listOf("create", "upload", "state", "download", "delete"), job.calls)
        assertEquals("preview", output.readText())
        assertFalse(bundle.exists())
    }

    @Test
    fun refusesWrongVersionOrNonDevUploadTargetBeforeUploading() {
        for (job in listOf(FakeJob(createdVersion = 4), FakeJob(wrongTarget = true))) {
            val bundle = tmp.newFile()
            assertThrows(ApiException::class.java) {
                runBlocking { fetchPiecePreview(job, 3, bundle, File(tmp.root, "preview.mp4")) }
            }
            assertEquals(listOf("create", "delete"), job.calls)
        }
    }

    @Test
    fun refusesToDownloadAStaleResult() {
        val bundle = tmp.newFile().apply { writeText("prepared bundle") }
        val job = FakeJob(readyVersion = 4)
        assertThrows(ApiException::class.java) {
            runBlocking { fetchPiecePreview(job, 3, bundle, File(tmp.root, "preview.mp4")) }
        }
        assertEquals(listOf("create", "upload", "state", "delete"), job.calls)
    }

    @Test
    fun cancellationStillDeletesTheRemoteJob() = runBlocking {
        val bundle = tmp.newFile().apply { writeText("prepared bundle") }
        val job = FakeJob(cancelWhileWaiting = true)
        val running = launch { fetchPiecePreview(job, 3, bundle, File(tmp.root, "preview.mp4")) }
        running.join()
        assertTrue(running.isCancelled)
        assertEquals(listOf("create", "upload", "state", "delete"), job.calls)
    }
}
