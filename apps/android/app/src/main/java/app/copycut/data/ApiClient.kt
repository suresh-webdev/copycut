package app.copycut.data

import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** A request the server refused. The message is safe to show to the user. */
class ApiException(message: String) : Exception(message)

/**
 * Thin client for server/api. The app never edits the project itself: it sends the shared
 * editor operations and shows whatever validated project the server returns.
 */
class ApiClient(private val baseUrl: String, private val credentials: Credentials) {
    /** For players and downloads, which take headers up front: fetch just before using them. */
    suspend fun headers(): Map<String, String> = signedIn()

    private suspend fun signedIn(): Map<String, String> = try {
        credentials.headers()
    } catch (e: Exception) {
        if (e is kotlinx.coroutines.CancellationException) throw e
        throw ApiException("Please sign in again.") // expired session, or Google unreachable
    }

    fun previewVideoUrl(projectId: String, version: Int): String =
        "$baseUrl/v1/projects/$projectId/preview/video?v=$version"

    fun exportVideoUrl(projectId: String): String = "$baseUrl/v1/projects/$projectId/export/video"

    suspend fun sampleProject(): JSONObject = request("GET", "/dev/sample-project")

    suspend fun createProject(doc: JSONObject): JSONObject = request("POST", "/v1/projects", doc)

    suspend fun applyOperation(projectId: String, op: JSONObject): JSONObject =
        request("POST", "/v1/projects/$projectId/operations", op)

    suspend fun undo(projectId: String): JSONObject =
        request("POST", "/v1/projects/$projectId/undo")

    suspend fun requestPreview(projectId: String): JSONObject =
        request("POST", "/v1/projects/$projectId/preview")

    suspend fun previewState(projectId: String): JSONObject =
        request("GET", "/v1/projects/$projectId/preview")

    suspend fun requestExport(projectId: String): JSONObject =
        request("POST", "/v1/projects/$projectId/export")

    suspend fun exportState(projectId: String): JSONObject =
        request("GET", "/v1/projects/$projectId/export")

    // --- analysis jobs that keep nothing (ADR 0005) -------------------------------------------

    suspend fun createAnalysis(): JSONObject = request("POST", "/v1/analysis")

    suspend fun analysisState(jobId: String): JSONObject = request("GET", "/v1/analysis/$jobId")

    /** The server deletes everything about the job: call once the profile is saved (or given up). */
    suspend fun deleteAnalysis(jobId: String): JSONObject = request("DELETE", "/v1/analysis/$jobId")

    /** PUT the proxy to the job's upload target: our API path (dev) or a signed URL (no headers). */
    suspend fun uploadProxy(target: String, file: File) = upload(target, file, "video/mp4")

    suspend fun upload(target: String, file: File, contentType: String) {
        val signed = target.startsWith("https://")
        val auth = if (signed) emptyMap() else signedIn()
        transfer("PUT", if (signed) target else baseUrl + target, auth) { conn ->
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", contentType)
            conn.setFixedLengthStreamingMode(file.length())
            file.inputStream().use { input -> conn.outputStream.use { input.copyTo(it) } }
        }
    }

    suspend fun downloadProfile(jobId: String, dest: File) {
        transfer("GET", "$baseUrl/v1/analysis/$jobId/profile", signedIn()) { conn ->
            if (conn.responseCode == 200) conn.inputStream.use { input -> dest.outputStream().use { input.copyTo(it) } }
        }
    }

    private suspend fun transfer(
        method: String, url: String, headers: Map<String, String>, body: (HttpURLConnection) -> Unit,
    ) = withContext(Dispatchers.IO) {
        val conn = URL(url).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = TIMEOUT_MS
            conn.readTimeout = TRANSFER_TIMEOUT_MS
            headers.forEach { (k, v) -> conn.setRequestProperty(k, v) }
            body(conn)
            if (conn.responseCode !in 200..299) {
                val text = conn.errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
                throw ApiException(errorMessage(conn.responseCode, text))
            }
        } finally {
            conn.disconnect()
        }
    }

    // --- templates and matching (ADR 0005: profiles go up, never videos) ----------------------

    suspend fun templates(): JSONArray = JSONArray(requestText("GET", "/v1/templates"))

    suspend fun createMatch(templateId: String): JSONObject =
        request("POST", "/v1/match", JSONObject().put("templateId", templateId))

    /** When the match is done the server returns `projectId` and has deleted the job's files. */
    suspend fun matchState(jobId: String): JSONObject = request("GET", "/v1/match/$jobId")

    suspend fun deleteMatch(jobId: String): JSONObject = request("DELETE", "/v1/match/$jobId")

    suspend fun project(projectId: String): JSONObject = request("GET", "/v1/projects/$projectId")

    // --- rendering from the phone's pieces (ADR 0005) -------------------------------------------

    suspend fun createRender(projectId: String): JSONObject =
        request("POST", "/v1/projects/$projectId/render")

    suspend fun renderState(jobId: String): JSONObject = request("GET", "/v1/render/$jobId")

    suspend fun deleteRender(jobId: String): JSONObject = request("DELETE", "/v1/render/$jobId")

    suspend fun downloadRender(jobId: String, dest: File) {
        transfer("GET", "$baseUrl/v1/render/$jobId/video", signedIn()) { conn ->
            if (conn.responseCode == 200) conn.inputStream.use { input -> dest.outputStream().use { input.copyTo(it) } }
        }
    }

    internal suspend fun createPiecePreview(projectId: String, version: Int): JSONObject =
        request("POST", "/dev/projects/$projectId/preview-render?version=$version")

    internal suspend fun piecePreviewState(jobId: String): JSONObject =
        request("GET", "/dev/preview-render/$jobId")

    internal suspend fun deletePiecePreview(jobId: String): JSONObject =
        request("DELETE", "/dev/preview-render/$jobId")

    internal suspend fun downloadPiecePreview(jobId: String, dest: File) {
        transfer("GET", "$baseUrl/dev/preview-render/$jobId/video", signedIn()) { conn ->
            if (conn.responseCode == 200) conn.inputStream.use { input ->
                dest.outputStream().use { input.copyTo(it) }
            }
        }
    }

    /** "Delete my account" (ADR 0005): the server deletes the account and everything it holds. */
    suspend fun deleteAccount(): JSONObject = request("DELETE", "/v1/me")

    private suspend fun request(method: String, path: String, body: JSONObject? = null): JSONObject =
        JSONObject(requestText(method, path, body).ifBlank { "{}" })

    private suspend fun requestText(method: String, path: String, body: JSONObject? = null): String {
        val auth = signedIn()
        return withContext(Dispatchers.IO) {
            val conn = URL(baseUrl + path).openConnection() as HttpURLConnection
            try {
                conn.requestMethod = method
                conn.connectTimeout = TIMEOUT_MS
                conn.readTimeout = TIMEOUT_MS
                auth.forEach { (k, v) -> conn.setRequestProperty(k, v) }
                if (body == null && method == "POST") {
                    conn.doOutput = true // a zero-length body still says so (the API needs a length)
                    conn.setFixedLengthStreamingMode(0)
                }
                if (body != null) {
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", "application/json")
                    conn.outputStream.use { it.write(body.toString().toByteArray()) }
                }
                val ok = conn.responseCode in 200..299
                val text = (if (ok) conn.inputStream else conn.errorStream)
                    ?.bufferedReader()?.use { it.readText() }.orEmpty()
                if (!ok) throw ApiException(errorMessage(conn.responseCode, text))
                text
            } finally {
                conn.disconnect()
            }
        }
    }

    companion object {
        private const val TIMEOUT_MS = 15_000
        private const val TRANSFER_TIMEOUT_MS = 120_000

        /** FastAPI errors are `{"detail": "..."}` or `{"detail": [{"message": "..."}]}`. */
        internal fun errorMessage(status: Int, body: String): String {
            val detail = runCatching { JSONObject(body).get("detail") }.getOrNull()
            return when (detail) {
                is String -> detail
                is JSONArray -> (0 until detail.length())
                    .mapNotNull { detail.optJSONObject(it)?.optString("message") }
                    .filter { it.isNotBlank() }
                    .joinToString("\n")
                    .ifBlank { "Request failed ($status)" }
                else -> "Request failed ($status)"
            }
        }
    }
}
