package app.copycut.templates

import android.content.Context
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.util.Base64
import app.copycut.media.readPhoto
import app.copycut.media.scaledFrame
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.Proxy
import java.net.URL
import java.security.KeyStore
import java.security.cert.CertificateFactory
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import org.json.JSONArray
import org.json.JSONObject

private fun Bitmap.preview(): String = try {
    val stream = ByteArrayOutputStream()
    check(compress(Bitmap.CompressFormat.JPEG, 72, stream))
    Base64.encodeToString(stream.toByteArray(), Base64.NO_WRAP)
} finally {
    recycle()
}

private fun frames(context: Context, clip: OwnClip, photo: Boolean): List<Pair<Long, String>> {
    val uri = Uri.parse(clip.uri)
    if (photo) return listOf(0L to context.readPhoto(uri, 224).preview())
    val reader = MediaMetadataRetriever()
    try {
        reader.setDataSource(context, uri)
        val n = ((clip.durationMs + 1999) / 2000).coerceIn(2, 12).toInt()
        return (0 until n).mapNotNull { i ->
            val at = clip.durationMs * (2 * i + 1) / (2 * n)
            reader.scaledFrame(at * 1000, MediaMetadataRetriever.OPTION_CLOSEST, 224)?.let { at to it.preview() }
        }.also { require(it.isNotEmpty()) }
    } finally {
        reader.release()
    }
}

private fun request(context: Context, body: ByteArray): JSONObject {
    val assets = context.assets
    val catalog = JSONObject(assets.open("downloads.json").bufferedReader().use { it.readText() })
    val hosts = catalog.getJSONArray("hosts")
    val addresses = List(hosts.length()) { hosts.getString(it) }
    val cert = assets.open("local.crt").use { CertificateFactory.getInstance("X.509").generateCertificate(it) }
    val keys = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
        load(null)
        setCertificateEntry("director", cert)
    }
    val trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply { init(keys) }
    val tls = SSLContext.getInstance("TLS").apply { init(null, trust.trustManagers, null) }
    val token = assets.open("director.token").bufferedReader().use { it.readText().trim() }
    for (address in addresses) {
        val url = URL("https", address, catalog.getInt("port") + 1, "/direct")
        val connection = url.openConnection(Proxy.NO_PROXY) as HttpsURLConnection
        try {
            connection.sslSocketFactory = tls.socketFactory
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 5000
            connection.readTimeout = 150000
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setRequestProperty("Authorization", "Bearer $token")
            connection.setFixedLengthStreamingMode(body.size)
            try { connection.connect() } catch (_: IOException) { continue }
            connection.outputStream.use { it.write(body) }
            check(connection.responseCode == 200)
            return JSONObject(connection.inputStream.bufferedReader().use { it.readText() })
        } finally {
            connection.disconnect()
        }
    }
    throw IOException("Mac unreachable")
}

internal fun macProject(context: Context, clips: List<OwnClip>, photos: Set<String>, id: String,
    accents: List<Long>, rhythm: List<Int>, target: Long, progress: (String) -> Unit): JSONObject {
    val samples = clips.mapIndexed { i, clip ->
        progress("Sampling shot ${i+1} of ${clips.size}…")
        frames(context, clip, clip.uri in photos)
    }
    val payload = JSONObject().put("clips", JSONArray(samples.map { row -> row.map { it.second } }))
        .put("accents", accents.size)
    progress("Mac · QD-DETR highlights and Qwen direction…")
    val response = request(context, payload.toString().toByteArray())
    return directedProject(clips, photos, id, accents, rhythm, samples.map { row -> row.map { it.first } }, response, target)
}

internal fun directedProject(clips: List<OwnClip>, photos: Set<String>, id: String, accents: List<Long>,
    rhythm: List<Int>, times: List<List<Long>>, response: JSONObject, target: Long = autoEdit.durationMs): JSONObject {
    val order = clips.indices.map { response.getJSONArray("order").getInt(it) - 1 }
    require(order.sorted() == clips.indices.toList())
    val best = clips.indices.associate { i ->
        clips[i].uri to times[i][response.getJSONArray("picks").getInt(i)]
    }
    val pacing = clips.indices.map {
        val pace = response.getJSONArray("pace").getInt(it)
        require(pace in 1..3)
        rhythm[it] / 2 + 900 * pace
    }
    return autoProject(order.map(clips::get), photos, id, Direction(true, best, accents, pacing, target))
}
