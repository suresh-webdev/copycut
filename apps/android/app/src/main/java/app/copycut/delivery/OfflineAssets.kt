package app.copycut.delivery

import android.app.Application
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.io.File
import java.io.IOException
import java.net.Proxy
import java.net.URL
import java.security.KeyStore
import java.security.cert.CertificateFactory
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONObject

data class SetupState(
    val enabled: Boolean = false,
    val active: Boolean = false,
    val ready: Boolean = false,
    val bytes: Long = 0,
    val total: Long = 0,
    val status: String = "",
    val previews: Set<String> = emptySet(),
)

class OfflineAssets(private val app: Application) : AndroidViewModel(app) {
    private val _state = MutableStateFlow(SetupState())
    val state = _state.asStateFlow()
    private var job: Job? = null
    private val config by lazy { JSONObject(app.assets.open("downloads.json").bufferedReader().use { it.readText() }) }
    private val preferences = app.getSharedPreferences("verified-downloads", 0)
    private val tls by lazy {
        val cert = app.assets.open("local.crt").use { CertificateFactory.getInstance("X.509").generateCertificate(it) }
        val keys = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
            load(null)
            setCertificateEntry("copycut-lan", cert)
        }
        val trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply { init(keys) }
        SSLContext.getInstance("TLS").apply { init(null, trust.trustManagers, null) }.socketFactory
    }

    init {
        if ("downloads.json" in app.assets.list("").orEmpty()) {
            _state.value = SetupState(enabled = true)
            start()
        }
    }

    private fun wifi(): Boolean {
        val cm = app.getSystemService(ConnectivityManager::class.java) ?: return false
        return cm.getNetworkCapabilities(cm.activeNetwork)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true ||
            Build.FINGERPRINT.contains("generic") || Build.MODEL.contains("sdk_gphone")
    }

    fun pause() { job?.cancel() }

    fun start() {
        if (job?.isActive == true || !_state.value.enabled) return
        _state.update { it.copy(active = true, status = "Checking saved files…") }
        job = viewModelScope.launch(Dispatchers.IO) {
            try {
                setup()
            } catch (e: CancellationException) {
                _state.update { it.copy(status = "Paused · progress saved") }
            } catch (e: Exception) {
                android.util.Log.w("CopyCutSetup", "Setup stopped: ${e.javaClass.simpleName}")
                _state.update { it.copy(status = if (e is SpaceRequired) "Free up space and resume the download."
                    else "Connect to the same Wi-Fi as your Mac and start the CopyCut server.") }
            } finally {
                _state.update { it.copy(active = false) }
            }
        }
    }

    private class SpaceRequired : IOException()

    private fun installed(asset: Asset) {
        preferences.edit().putString(asset.name, asset.hash).apply()
        if (asset.name.startsWith("previews/")) {
            val id = asset.name.substringAfter('/').removeSuffix(".mp4")
            _state.update { it.copy(previews = it.previews + id) }
        }
    }

    private suspend fun setup() {
        val files = config.getJSONArray("files")
        val assets = List(files.length()) { i ->
            val item = files.getJSONObject(i)
            Asset(item.getString("name"), item.getLong("size"), item.getString("hash"))
        }
        val total = assets.sumOf { it.size }
        var complete = 0L
        val missing = assets.filter { asset ->
            val target = File(app.filesDir, asset.name)
            val ok = target.isFile && target.length() == asset.size &&
                (preferences.getString(asset.name, null) == asset.hash || asset.verified(target))
            if (ok) {
                installed(asset)
                complete += asset.size
            }
            !ok
        }
        _state.update { it.copy(bytes = complete, total = total) }
        var host: String? = null
        for (asset in missing) {
            currentCoroutineContext().ensureActive()
            if (!wifi()) throw IOException("Wi-Fi required")
            val target = File(app.filesDir, asset.name)
            target.parentFile!!.mkdirs()
            val partial = File(target.parentFile, ".${asset.hash}.part")
            if (partial.length() >= asset.size) partial.delete()
            val offset = partial.length()
            if (app.filesDir.usableSpace < asset.size - offset + 16_000_000) throw SpaceRequired()
            val label = if (asset.name.startsWith("models/")) "Downloading AI models" else "Downloading style previews"
            _state.update { it.copy(status = label, bytes = complete + offset) }
            val connection = connect(asset, offset, host)
            host = connection.url.host
            val ctx = currentCoroutineContext()
            try {
                connection.inputStream.use { input ->
                    asset.receive(target, partial, connection.responseCode, connection.getHeaderField("Content-Range"), input) { n ->
                        ctx.ensureActive()
                        if (complete + n - _state.value.bytes >= 512_000) _state.update { it.copy(bytes = complete + n) }
                    }
                }
            } finally {
                connection.disconnect()
            }
            installed(asset)
            complete += asset.size
        }
        _state.update { it.copy(ready = true, status = "Available offline", bytes = total) }
    }

    private fun connect(asset: Asset, offset: Long, last: String?): HttpsURLConnection {
        val hosts = config.getJSONArray("hosts")
        val addresses = if (Build.MODEL.contains("sdk_gphone") || Build.FINGERPRINT.contains("generic"))
            listOf("10.0.2.2") else List(hosts.length()) { hosts.getString(it) }
        for (host in (listOfNotNull(last) + addresses).distinct()) {
            val url = URL("https", host, config.getInt("port"), "/${asset.hash}")
            val conn = url.openConnection(Proxy.NO_PROXY) as HttpsURLConnection
            try {
                conn.sslSocketFactory = tls
                conn.instanceFollowRedirects = false
                conn.connectTimeout = 4000
                conn.readTimeout = 12000
                conn.setRequestProperty("Accept-Encoding", "identity")
                if (offset > 0) conn.setRequestProperty("Range", "bytes=$offset-")
                if (conn.responseCode == 200 || conn.responseCode == 206) return conn
            } catch (_: IOException) {
                // Try the Mac's local hostname if the Wi-Fi address changed.
            }
            conn.disconnect()
        }
        throw IOException("Cannot reach asset server")
    }
}
