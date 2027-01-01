package app.copycut.media

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.AtomicFile
import app.copycut.analysis.ClipLooksStore
import app.copycut.analysis.LOOKS_DIM
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive

/** Only local descriptors and references. No original or thumbnail is copied. */
internal class GalleryIndex(private val context: Context) {
    private val file = AtomicFile(File(context.filesDir, "gallery-index-v1"))
    data class Item(val media: GalleryVideo, val vector: FloatArray)
    data class Snapshot(val chosen: Boolean, val colour: Boolean, val items: List<Item>)

    // The home screen only needs the header, even for a large library.
    fun count(): Int = runCatching {
        DataInputStream(file.openRead()).use { data ->
            data.readBoolean()
            data.readBoolean()
            data.readInt()
        }
    }.getOrDefault(0)

    fun read(): Snapshot = runCatching {
        DataInputStream(file.openRead().buffered()).use { data ->
            val chosen = data.readBoolean()
            val colour = data.readBoolean()
            val items = List(data.readInt()) {
                val media = GalleryVideo(Uri.parse(data.readUTF()), data.readUTF())
                Item(media, FloatArray(if (colour) 64 else LOOKS_DIM) { data.readFloat() })
            }
            Snapshot(chosen, colour, items)
        }
    }.getOrElse { Snapshot(false, false, emptyList()) }

    fun clear() = file.delete()

    fun accessible(snapshot: Snapshot): List<GalleryVideo> {
        if (!snapshot.chosen) return galleryVideos(context, photos = true)
        return snapshot.items.mapNotNull { selected(it.media.uri) }
    }

    private fun selected(uri: Uri): GalleryVideo? = runCatching {
        context.contentResolver.query(uri, null, null, null, null)?.use {
            if (!it.moveToFirst()) return@use null
            fun field(name: String) = it.getColumnIndex(name).takeIf { i -> i >= 0 }?.let(it::getLong)
            GalleryVideo(uri, "$uri/${field("_size")}/${field("date_modified")}")
        }
    }.getOrNull()

    suspend fun build(store: ClipLooksStore, picked: List<Uri>?, refresh: Boolean, progress: (Int, Int) -> Unit): Int {
        val old = read()
        val colour = store.lightweight
        val chosen = picked != null || (refresh && old.chosen)
        val media = when {
            picked != null -> picked.distinct().mapNotNull { uri ->
                runCatching { context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
                selected(uri)
            }
            refresh -> accessible(old)
            else -> galleryVideos(context, photos = true)
        }
        check(media.isNotEmpty()) { "empty gallery" }
        val ready = old.items.filter { old.colour == colour }.associateBy { it.media.revision }
        val missing = media.filterNot { it.revision in ready }
        val reused = media.size - missing.size
        progress(reused, media.size)
        val entries = media.mapNotNull { ready[it.revision] }.toMutableList()
        val fresh = store.discover(missing, colour) { progress(reused + it, media.size) }
        fresh.forEachIndexed { i, vectors -> vectors.firstOrNull()?.let { entries.add(Item(missing[i], it)) } }
        check(entries.isNotEmpty()) { "empty gallery" }
        currentCoroutineContext().ensureActive()
        val stream = file.startWrite()
        try {
            val data = DataOutputStream(stream.buffered())
            data.writeBoolean(chosen)
            data.writeBoolean(colour)
            data.writeInt(entries.size)
            entries.forEach { item ->
                data.writeUTF(item.media.uri.toString())
                data.writeUTF(item.media.revision)
                item.vector.forEach(data::writeFloat)
            }
            data.flush()
            currentCoroutineContext().ensureActive()
            file.finishWrite(stream)
        } catch (e: Exception) {
            file.failWrite(stream)
            throw e
        }
        return entries.size
    }
}
