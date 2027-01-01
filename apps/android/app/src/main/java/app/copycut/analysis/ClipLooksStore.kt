package app.copycut.analysis

import android.content.Context
import app.copycut.media.scaledFrame
import app.copycut.media.isPhoto
import app.copycut.media.readPhoto
import android.app.ActivityManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.media.MediaMetadataRetriever
import android.util.Log
import app.copycut.media.GalleryVideo
import kotlinx.coroutines.*
import java.util.concurrent.atomic.AtomicInteger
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
    private val bundled by lazy { context.assets.list("models").orEmpty().contains("looks.onnx") }
    val available: Boolean get() = model.isFile || bundled

    private fun fileOf(uri: String): File {
        val hash = MessageDigest.getInstance("SHA-256").digest(uri.toByteArray()).joinToString("") { "%02x".format(it) }
        return File(dir, "$hash.f32")
    }

    private fun valid(file: File) = file.length() > 0 && file.length() % (4 * LOOKS_DIM) == 0L

    private fun read(file: File): List<FloatArray> {
        val numbers = ByteBuffer.wrap(file.readBytes()).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
        return List(numbers.remaining() / LOOKS_DIM) { FloatArray(LOOKS_DIM).also(numbers::get) }
    }

    // A single scaled keyframe for discovery. Never save this as a full per-second profile.
    private fun palette(frame: Bitmap): FloatArray {
        val bins = FloatArray(64)
        for (y in 0 until frame.height step 4) for (x in 0 until frame.width step 4) {
            val c = frame.getPixel(x, y)
            bins[((c shr 18) and 48) or ((c shr 12) and 12) or ((c shr 6) and 3)]++
        }
        val count = bins.sum()
        return FloatArray(64) { bins[it] / count }
    }

    private val limitedMemory by lazy {
        val manager = requireNotNull(context.getSystemService(ActivityManager::class.java))
        val info = ActivityManager.MemoryInfo()
        manager.getMemoryInfo(info)
        manager.isLowRamDevice || info.totalMem <= 2304L * 1024 * 1024
    }
    val lightweight: Boolean get() = limitedMemory || !available

    // Session-only, bounded, no thumbnails. Use MediaStore revisions to invalidate edits.
    private val discovery = android.util.LruCache<String, List<FloatArray>>(2048)

    suspend fun discover(gallery: List<GalleryVideo>, colour: Boolean, onProgress: (Int) -> Unit): List<List<FloatArray>> {
        val keys = gallery.map { "$colour/${it.revision}" }
        val results = keys.map { discovery.get(it) ?: emptyList() }.toMutableList()
        val missing = results.indices.filter { results[it].isEmpty() }
        val reused = results.size - missing.size
        if (reused > 0) onProgress(reused)
        if (missing.isEmpty()) return results
        val uris = missing.map { gallery[it].uri.toString() }
        val report: (Int) -> Unit = { onProgress(reused + it) }
        val fresh = if (colour) analyse(uris, true, null, report) else looksOf(uris, quick = true, onProgress = report)
        missing.forEachIndexed { i, index ->
            results[index] = fresh[i]
            if (fresh[i].isNotEmpty()) discovery.put(keys[index], fresh[i])
        }
        return results
    }

    fun byColour(id: String, samples: List<List<FloatArray>>): List<Int> {
        val target = if ("$id.jpg" in context.assets.list("").orEmpty()) context.assets.open("$id.jpg").use {
            val bitmap = requireNotNull(BitmapFactory.decodeStream(it))
            try { palette(bitmap) } finally { bitmap.recycle() }
        } else FloatArray(64)
        return samples.indices.filter { samples[it].isNotEmpty() }.sortedBy { i ->
            val bins = samples[i].first()
            target.indices.sumOf { kotlin.math.abs(target[it] - bins[it]).toDouble() }
        }.take(8)
    }

    private fun describe(frame: Bitmap, looks: Looks?): List<FloatArray> {
        try {
            if (looks == null) return listOf(palette(frame))
            val pixels = IntArray(frame.width * frame.height)
            frame.getPixels(pixels, 0, frame.width, 0, 0, frame.width, frame.height)
            val rgb = ByteArray(pixels.size * 3)
            pixels.forEachIndexed { i, pixel ->
                rgb[3 * i] = (pixel shr 16).toByte()
                rgb[3 * i + 1] = (pixel shr 8).toByte()
                rgb[3 * i + 2] = pixel.toByte()
            }
            val input = ByteBuffer.allocateDirect(12 * LOOKS_SIDE * LOOKS_SIDE).order(ByteOrder.nativeOrder()).asFloatBuffer()
            looksInput(rgb, frame.width, Tile(0, 0, frame.width, frame.height), input)
            return listOf(looks.vector(input))
        } finally {
            frame.recycle()
        }
    }

    private fun sample(uri: Uri, looks: Looks?): List<FloatArray> {
        if (context.isPhoto(uri)) return describe(context.readPhoto(uri, LOOKS_SIDE), looks)
        val reader = MediaMetadataRetriever()
        try {
            reader.setDataSource(context, uri)
            if (android.os.Build.VERSION.SDK_INT >= 30 &&
                reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_COLOR_TRANSFER)?.toIntOrNull() in
                listOf(android.media.MediaFormat.COLOR_TRANSFER_HLG, android.media.MediaFormat.COLOR_TRANSFER_ST2084)
            ) return emptyList()
            val midpoint = reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull()?.times(500) ?: -1L
            val frame = reader.scaledFrame(midpoint, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, LOOKS_SIDE)
                ?: return emptyList()
            return describe(frame, looks)
        } finally {
            reader.release()
        }
    }

    // Decoders share one ONNX session. Indexed results preserve the clip-to-vector mapping.
    suspend fun looksOf(uris: List<String>, quick: Boolean = false, onSample: (Int, Int) -> Unit = { _, _ -> }, onProgress: (Int) -> Unit): List<List<FloatArray>> {
        if (uris.isEmpty()) return emptyList()
        if (!quick && uris.all { valid(fileOf(it)) }) return uris.map { read(fileOf(it)) }
        if (!model.isFile) {
            model.parentFile!!.mkdirs()
            val tmp = File(model.path + ".tmp")
            context.assets.open(MODEL_ASSET).use { input -> tmp.outputStream().use(input::copyTo) }
            check(tmp.renameTo(model)) { "cannot keep the model" }
        }
        dir.mkdirs()
        return Looks(model).use { analyse(uris, quick, it, onProgress, onSample) }
    }

    private suspend fun analyse(uris: List<String>, quick: Boolean, looks: Looks?, onProgress: (Int) -> Unit, onSample: (Int, Int) -> Unit = { _, _ -> }): List<List<FloatArray>> {
        val results = MutableList<List<FloatArray>>(uris.size) { emptyList() }
        val manager = requireNotNull(context.getSystemService(ActivityManager::class.java))
        val info = ActivityManager.MemoryInfo()
        manager.getMemoryInfo(info)
        val workers = analysisWorkers(
            uris.size, Runtime.getRuntime().availableProcessors(),
            (info.availMem - info.threshold) / (1024L * 1024),
            manager.isLowRamDevice || info.lowMemory, quick,
        )
        Log.i("CopyCutMake", "Analysis workers: $workers, quick: $quick")
        fun process(i: Int) {
            val uri = uris[i]
            val file = fileOf(uri)
            results[i] = when {
                quick || context.isPhoto(Uri.parse(uri)) -> sample(Uri.parse(uri), looks)
                valid(file) -> read(file).also { onSample(i, it.size) }
                else -> {
                    var samples = 0
                    val vectors = clipLooks(context, Uri.parse(uri), requireNotNull(looks)) { _, _, _ ->
                        onSample(i, ++samples)
                    }
                    check(vectors.isNotEmpty())
                    val out = ByteBuffer.allocate(vectors.size * LOOKS_DIM * 4).order(ByteOrder.LITTLE_ENDIAN)
                    vectors.forEach { it.forEach(out::putFloat) }
                    val temp = File.createTempFile("profile", ".tmp", dir)
                    try {
                        temp.writeBytes(out.array())
                        check(temp.renameTo(file))
                    } finally {
                        temp.delete()
                    }
                    vectors
                }
            }
        }

        val next = AtomicInteger()
        val retry = mutableListOf<Int>()
        var done = 0
        fun attempt(i: Int, canRetry: Boolean) {
            try {
                process(i)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (canRetry) {
                    synchronized(retry) { retry.add(i) }
                    return
                }
                Log.w("CopyCutMake", "Analysis skipped #$i: ${e.javaClass.simpleName}")
            }
            synchronized(results) { onProgress(++done) }
        }

        coroutineScope {
            repeat(workers) {
                launch(Dispatchers.IO) {
                    while (isActive) {
                        val i = next.getAndIncrement()
                        if (i >= uris.size) break
                        attempt(i, workers > 1)
                    }
                }
            }
        }
        // Some devices have fewer hardware decoders than CPU and RAM would suggest.
        for (i in retry) {
            currentCoroutineContext().ensureActive()
            attempt(i, false)
        }
        return results
    }

    fun clearDiscovery() = discovery.evictAll()

    fun forget(uri: String) {
        fileOf(uri).delete()
    }
}
