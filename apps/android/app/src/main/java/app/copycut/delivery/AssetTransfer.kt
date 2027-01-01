package app.copycut.delivery

import java.io.File
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.security.MessageDigest

internal data class Asset(val name: String, val size: Long, val hash: String) {
    fun verified(file: File): Boolean {
        if (!file.isFile || file.length() != size) return false
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { input ->
            val bytes = ByteArray(128 * 1024)
            while (true) {
                val n = input.read(bytes)
                if (n < 0) break
                digest.update(bytes, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) } == hash
    }

    // The APK supplies names, sizes and digests. A server response never specifies a path.
    fun receive(target: File, partial: File, code: Int, range: String?, input: InputStream, progress: (Long) -> Unit) {
        val resume = code == HttpURLConnection.HTTP_PARTIAL
        var done = if (resume) partial.length() else 0L
        if (resume && range != "bytes $done-${size - 1}/$size") throw IOException("Invalid download range")
        if (!resume && code != HttpURLConnection.HTTP_OK) throw IOException("Server unavailable")
        partial.outputStreamForTransfer(resume).use { out ->
            val block = ByteArray(128 * 1024)
            while (true) {
                val n = input.read(block)
                if (n < 0) break
                done += n
                if (done > size) throw IOException("Unexpected size")
                out.write(block, 0, n)
                progress(done)
            }
        }
        if (done != size) throw IOException("Incomplete transfer")
        if (!verified(partial)) {
            partial.delete()
            throw IOException("File verification failed")
        }
        if (!partial.renameTo(target)) throw IOException("Cannot install file")
    }

    private fun File.outputStreamForTransfer(append: Boolean) = java.io.FileOutputStream(this, append).buffered()
}
