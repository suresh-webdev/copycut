package app.copycut.templates

import android.app.ActivityManager
import android.content.Context
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import app.copycut.analysis.analysisWorkers
import app.copycut.analysis.ClipLooksStore
import app.copycut.media.GalleryIndex
import app.copycut.media.galleryVideos
import app.copycut.media.isPhoto
import app.copycut.media.readPhoto
import app.copycut.media.scaledFrame
import kotlinx.coroutines.*
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.abs

internal data class Highlight(val at: Long, val quality: Double, val palette: FloatArray)

internal fun frameScore(pixels: IntArray, width: Int, at: Long): Highlight {
    val bins = FloatArray(64)
    val light = IntArray(pixels.size)
    var edges = 0L
    var clipped = 0
    pixels.forEachIndexed { i, c ->
        bins[((c shr 18) and 48) or ((c shr 12) and 12) or ((c shr 6) and 3)]++
        val y = (77 * ((c shr 16) and 255) + 150 * ((c shr 8) and 255) + 29 * (c and 255)) shr 8
        light[i] = y
        if (y < 15 || y > 242) clipped++
        if (i >= width && i % width != 0) edges += abs(y - light[i - 1]) + abs(y - light[i - width])
    }
    val n = pixels.size
    val detail = (edges / (n * 35.0)).coerceAtMost(1.0)
    return Highlight(at, (0.25 + 0.75 * detail) * (1.0 - clipped.toDouble() / n), FloatArray(64) { bins[it] / n })
}

private fun Bitmap.score(at: Long): Highlight = try {
    val pixels = IntArray(width * height)
    getPixels(pixels, 0, width, 0, 0, width, height)
    frameScore(pixels, width, at)
} finally {
    recycle()
}

private fun inspect(context: Context, uri: Uri, detailed: Boolean): Highlight? {
    if (context.isPhoto(uri)) return context.readPhoto(uri, 144).score(0)
    val reader = MediaMetadataRetriever()
    try {
        reader.setDataSource(context, uri)
        val duration = reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: return null
        if (android.os.Build.VERSION.SDK_INT >= 30 &&
            reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_COLOR_TRANSFER)?.toIntOrNull() in
            listOf(android.media.MediaFormat.COLOR_TRANSFER_HLG, android.media.MediaFormat.COLOR_TRANSFER_ST2084)) return null
        val count = if (detailed) (duration / 900).toInt().coerceIn(2, 9) else 1
        val option = if (detailed) MediaMetadataRetriever.OPTION_CLOSEST else MediaMetadataRetriever.OPTION_CLOSEST_SYNC
        val frames = (0 until count).mapNotNull { i ->
            val time = duration * (2 * i + 1) / (2 * count)
            reader.scaledFrame(time * 1000, option, 144)?.score(time)
        }
        return frames.indices.maxByOrNull { i ->
            // Prefer a consistently clear stretch over an isolated sharp frame.
            frames[i].quality + 0.25 * (frames.getOrNull(i - 1)?.quality ?: 0.0) +
                0.25 * (frames.getOrNull(i + 1)?.quality ?: 0.0)
        }?.let(frames::get)
    } finally {
        reader.release()
    }
}

internal suspend fun inspectMedia(context: Context, uris: List<Uri>, detailed: Boolean, progress: (Int) -> Unit) = coroutineScope {
    val memory = ActivityManager.MemoryInfo()
    context.getSystemService(ActivityManager::class.java)!!.getMemoryInfo(memory)
    val workers = analysisWorkers(uris.size, Runtime.getRuntime().availableProcessors(),
        (memory.availMem - memory.threshold) / 1048576, memory.lowMemory, !detailed)
    val next = AtomicInteger()
    var done = 0
    val result = arrayOfNulls<Highlight>(uris.size)
    repeat(workers) {
        launch(Dispatchers.IO) {
            while (isActive) {
                val i = next.getAndIncrement()
                if (i >= uris.size) break
                result[i] = runCatching { inspect(context, uris[i], detailed) }.getOrNull()
                synchronized(result) { progress(++done) }
            }
        }
    }
    coroutineContext.job.children.toList().joinAll()
    result.toList()
}

internal fun rankHighlights(frames: List<Highlight?>): List<Int> {
    val pool = frames.indices.filter { (frames[it]?.quality ?: 0.0) > 0.08 }.toMutableList()
    val chosen = mutableListOf<Int>()
    while (pool.isNotEmpty() && chosen.size < 8) {
        val next = pool.maxBy { i ->
            val frame = frames[i]!!
            val distance = chosen.minOfOrNull { j ->
                val other = frames[j]!!.palette
                frame.palette.indices.sumOf { abs(frame.palette[it] - other[it]).toDouble() } / 2
            } ?: 1.0
            frame.quality * 0.65 + distance * 0.35
        }
        pool.remove(next)
        chosen += next
    }
    return chosen.sorted()
}

internal suspend fun suggestMedia(
    context: Context, index: GalleryIndex?, selected: Set<String>, progress: (Int, Int) -> Unit,
): List<Uri> {
    val greetings = Greetings(context)
    val snapshot = index?.read()
    val candidates = if (index != null && snapshot != null) {
        val allowed = index.accessible(snapshot).mapTo(hashSetOf()) { it.revision }
        val items = snapshot.items.filter { it.media.revision in allowed && it.media.uri.toString() !in selected && !greetings.graphic(it.vector) }
        variedPicks(items.map { listOf(it.vector) }, 48).map { items[it].media }
    } else galleryVideos(context, photos = true).filterNot { it.uri.toString() in selected }
    val frames = inspectMedia(context, candidates.map { it.uri }, false) { progress(it, candidates.size) }
    val filtered = frames.toMutableList()
    val store = ClipLooksStore(context)
    if (!store.lightweight && (snapshot == null || snapshot.colour)) {
        // Classify just shortlisted images and backfill if the shortlist included cards.
        val checked = mutableSetOf<Int>()
        repeat(3) {
            val photos = rankHighlights(filtered).filter { checked.add(it) && context.isPhoto(candidates[it].uri) }
            if (photos.isEmpty()) return rankHighlights(filtered).map { candidates[it].uri }
            val vectors = try {
                store.discover(photos.map { candidates[it] }, false) {}
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                return rankHighlights(filtered).map { candidates[it].uri }
            }
            photos.forEachIndexed { j, i ->
                if (vectors[j].any(greetings::graphic)) filtered[i] = null
            }
        }
        return rankHighlights(filtered).filter { it in checked }.map { candidates[it].uri }
    }
    return rankHighlights(filtered).map { candidates[it].uri }
}
