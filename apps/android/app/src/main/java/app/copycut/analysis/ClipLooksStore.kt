package app.copycut.analysis

import android.content.Context
import android.net.Uri
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest

/** Where the build puts the looks model inside the app; absent when the app was built without it. */
private const val MODEL_ASSET = "models/looks.onnx"

/**
 * Each picked video's looks (one vector a second), worked out once on this phone and kept in the
 * app's private storage as `looks/<hash of the uri>.f32`: numbers only, no names, no pictures.
 */
class ClipLooksStore(private val context: Context) {
    private val dir = File(context.filesDir, "looks")
    private val model = File(context.filesDir, "models/looks.onnx")

    /** False when this build carries no looks model. */
    val available: Boolean by lazy { context.assets.list("models").orEmpty().contains("looks.onnx") }

    private fun fileOf(uri: String): File {
        val hash = MessageDigest.getInstance("SHA-256").digest(uri.toByteArray()).joinToString("") { "%02x".format(it) }
        return File(dir, "$hash.f32")
    }

    private fun read(file: File): List<FloatArray> {
        val numbers = ByteBuffer.wrap(file.readBytes()).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
        return List(numbers.remaining() / LOOKS_DIM) { FloatArray(LOOKS_DIM).also(numbers::get) }
    }

    /** The looks of every video in [uris], in their order; [onProgress] is told which one is being worked out. */
    fun looksOf(uris: List<String>, onProgress: (Int) -> Unit): List<List<FloatArray>> {
        val missing = uris.filter { !fileOf(it).isFile }
        if (missing.isNotEmpty()) {
            if (!model.isFile) {
                model.parentFile!!.mkdirs()
                val tmp = File(model.path + ".tmp")
                context.assets.open(MODEL_ASSET).use { input -> tmp.outputStream().use(input::copyTo) }
                check(tmp.renameTo(model)) { "cannot keep the model" }
            }
            dir.mkdirs()
            Looks(model).use { looks ->
                for (uri in missing) {
                    onProgress(uris.indexOf(uri))
                    val vectors = clipLooks(context, Uri.parse(uri), looks)
                    check(vectors.isNotEmpty()) { "no frame was read" } // never keep an empty answer
                    val out = ByteBuffer.allocate(vectors.size * LOOKS_DIM * 4).order(ByteOrder.LITTLE_ENDIAN)
                    vectors.forEach { it.forEach(out::putFloat) }
                    fileOf(uri).writeBytes(out.array())
                }
            }
        }
        return uris.map { read(fileOf(it)) }
    }

    fun forget(uri: String) {
        fileOf(uri).delete()
    }
}
