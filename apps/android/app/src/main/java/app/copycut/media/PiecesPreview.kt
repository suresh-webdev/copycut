package app.copycut.media

import android.content.Context
import android.net.Uri
import app.copycut.BuildConfig
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject

internal interface PiecePreviewJob {
    suspend fun create(): JSONObject
    suspend fun upload(target: String, bundle: File)
    suspend fun state(id: String): JSONObject
    suspend fun download(id: String, output: File)
    suspend fun delete(id: String)
}

/** Dispatch once after an explicit request. The caller owns the unused cache output path. */
internal suspend fun previewWithPieces(
    context: Context,
    api: ApiClient,
    projectId: String,
    version: Int,
    project: JSONObject,
    destination: File,
    resolve: (String) -> Uri?,
) {
    check(BuildConfig.DEBUG) { "piece previews are only available in debug builds" }
    require(destination.canonicalFile.parentFile == context.cacheDir.canonicalFile && !destination.exists())
    checkPieceRenderSupported(project)
    val pieces = piecesFor(project)
    if (pieces.isEmpty()) throw ApiException("No clips to preview.")
    val work = kotlin.io.path.createTempDirectory(context.cacheDir.toPath(), "preview-pieces-").toFile()
    try {
        val files = pieces.mapIndexed { index, piece ->
            val uri = resolve(piece.key) ?: throw ApiException("A video used in this Reel is no longer in My videos.")
            val file = File(work, "clip_%02d.mp4".format(java.util.Locale.ROOT, index + 1))
            cutPreviewPiece(context, uri, piece.startMs, piece.endMs, file)
            piece to file
        }
        val bundle = File(work, "pieces.zip")
        withContext(Dispatchers.IO) { zipPieces(files, bundle) }
        files.forEach { it.second.delete() }
        val output = File(work, "preview.mp4")
        fetchPiecePreview(object : PiecePreviewJob {
            override suspend fun create() = api.createPiecePreview(projectId, version)
            override suspend fun upload(target: String, bundle: File) =
                api.upload(target, bundle, "application/zip")
            override suspend fun state(id: String) = api.piecePreviewState(id)
            override suspend fun download(id: String, output: File) = api.downloadPiecePreview(id, output)
            override suspend fun delete(id: String) { api.deletePiecePreview(id) }
        }, version, bundle, output)
        currentCoroutineContext().ensureActive()
        if (!output.isFile || output.length() == 0L || !output.renameTo(destination)) {
            throw ApiException("Could not save the preview. Try again.")
        }
    } finally {
        work.deleteRecursively()
    }
}

/** Real clip creation is separate so protocol and cancellation are testable without Media3. */
internal suspend fun fetchPiecePreview(
    job: PiecePreviewJob,
    version: Int,
    bundle: File,
    output: File,
) {
    var jobId: String? = null
    try {
        val created = job.create()
        val id = created.getString("jobId")
        if (!id.matches(Regex("[0-9a-f]{32}"))) throw ApiException("Invalid preview job.")
        jobId = id
        checkPreviewVersion(created, version)
        val target = created.getJSONObject("upload").getString("url")
        if (target != "/dev/transfers/$id") throw ApiException("Invalid preview upload target.")
        job.upload(target, bundle)
        bundle.delete()
        val ready = withTimeoutOrNull(180_000) {
            do {
                val state = job.state(id)
                checkPreviewVersion(state, version)
                val status = state.getString("status")
                when (status) {
                    "ready" -> Unit
                    "failed" -> throw ApiException("The preview could not be rendered. Try again.")
                    "running", "awaiting_upload" -> delay(2_000)
                    else -> throw ApiException("Unknown preview status.")
                }
            } while (status != "ready")
            true
        }
        if (ready != true) throw ApiException("The preview took too long. Try again.")
        job.download(id, output)
    } finally {
        jobId?.let { id ->
            withContext(NonCancellable) { runCatching { job.delete(id) } }
        }
    }
}

private fun checkPreviewVersion(state: JSONObject, expected: Int) {
    if (state.optInt("projectVersion", -1) != expected) {
        throw ApiException("This preview is for a different edit. Try again.")
    }
}
