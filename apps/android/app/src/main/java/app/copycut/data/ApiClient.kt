package app.copycut.data

import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** A request the server refused. The message is safe to show to the user. */
class ApiException(message: String) : Exception(message)

/**
 * Thin client for services/api. The app never edits the project itself: it sends the shared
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

    /** "Delete my account" (ADR 0005): the server deletes the account and everything it holds. */
    suspend fun deleteAccount(): JSONObject = request("DELETE", "/v1/me")

    private suspend fun request(method: String, path: String, body: JSONObject? = null): JSONObject {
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
                JSONObject(text.ifBlank { "{}" })
            } finally {
                conn.disconnect()
            }
        }
    }

    companion object {
        private const val TIMEOUT_MS = 15_000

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
