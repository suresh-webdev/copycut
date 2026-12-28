package app.copycut.ui

import android.content.Context
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.util.LruCache
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

// Small pictures of the user's own videos, kept in memory only while the app runs: nothing is written.
private val thumbs = object : LruCache<String, Bitmap>(40 * 1024 * 1024) {
    override fun sizeOf(key: String, value: Bitmap) = value.byteCount
}
private val oneAtATime = Mutex() // a 4K frame is large: never decode several at once
private const val THUMB_SIDE = 360

private fun load(context: Context, uri: String, atMs: Long?, side: Int): Bitmap? {
    val reader = MediaMetadataRetriever()
    try {
        reader.setDataSource(context, Uri.parse(uri))
        // a named moment is read exactly: two short shots of one video must not show the same picture
        val frame = (if (atMs == null) reader.getFrameAtTime(1_000_000, MediaMetadataRetriever.OPTION_CLOSEST_SYNC)
        else if (android.os.Build.VERSION.SDK_INT >= 27) reader.getScaledFrameAtTime(atMs * 1000, MediaMetadataRetriever.OPTION_CLOSEST, side, side)
        else reader.getFrameAtTime(atMs * 1000, MediaMetadataRetriever.OPTION_CLOSEST)) ?: return null
        val scale = side.toFloat() / maxOf(frame.width, frame.height)
        if (scale >= 1f) return frame
        return Bitmap.createScaledBitmap(frame, (frame.width * scale).toInt().coerceAtLeast(1), (frame.height * scale).toInt().coerceAtLeast(1), true)
            .also { if (it !== frame) frame.recycle() }
    } finally {
        reader.release()
    }
}

/**
 * A frame of the video at [uri], cropped to fill; a plain panel until it is read or when it cannot be.
 * With [atMs] it is the frame at that moment (the editor's clip strip), at most [side] px.
 */
@Composable
fun VideoThumb(uri: String, modifier: Modifier = Modifier, atMs: Long? = null, side: Int = THUMB_SIDE) {
    val context = LocalContext.current.applicationContext
    val key = if (atMs == null) uri else "$uri@$atMs/$side"
    val bitmap by produceState(thumbs.get(key), key) {
        value = thumbs.get(key)
        if (value == null) {
            value = withContext(Dispatchers.IO) {
                oneAtATime.withLock { thumbs.get(key) ?: runCatching { load(context, uri, atMs, side) }.getOrNull()?.also { thumbs.put(key, it) } }
            }
        }
    }
    Box(modifier.background(Brand.SurfaceHigh)) {
        bitmap?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
    }
}

/** Plays a video of the user's in whatever player the phone has. */
fun openVideo(context: Context, uri: String) {
    val view = android.content.Intent(android.content.Intent.ACTION_VIEW).setDataAndType(Uri.parse(uri), "video/mp4")
        .addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION or android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
    runCatching { context.startActivity(view) }
}
