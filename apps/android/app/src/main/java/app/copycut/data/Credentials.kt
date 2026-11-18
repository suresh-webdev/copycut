package app.copycut.data

/** Headers that identify the user on every API call (ADR 0005). Fetched per request: Firebase
 *  ID tokens expire after an hour. */
interface Credentials {
    suspend fun headers(): Map<String, String>
}

/** Debug builds without Firebase settings: the local API's dev token (accepted only there). */
class DevCredentials(private val token: String) : Credentials {
    override suspend fun headers(): Map<String, String> = mapOf("Authorization" to "Bearer $token")
}
