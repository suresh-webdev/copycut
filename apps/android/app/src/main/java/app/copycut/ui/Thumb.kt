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
private val thumbs = LruCache<String, Bitmap>(48)
private val oneAtATime = Mutex() // a 4K frame is large: never decode several at once
private const val THUMB_SIDE = 360

private fun load(context: Context, uri: String): Bitmap? {
    val reader = MediaMetadataRetriever()
    try {
        reader.setDataSource(context, Uri.parse(uri))
        val frame = reader.getFrameAtTime(1_000_000, MediaMetadataRetriever.OPTION_CLOSEST_SYNC) ?: return null
        val scale = THUMB_SIDE.toFloat() / maxOf(frame.width, frame.height)
        if (scale >= 1f) return frame
        return Bitmap.createScaledBitmap(frame, (frame.width * scale).toInt().coerceAtLeast(1), (frame.height * scale).toInt().coerceAtLeast(1), true)
            .also { if (it !== frame) frame.recycle() }
    } finally {
        reader.release()
    }
}

/** A frame of the video at [uri], cropped to fill; a plain panel until it is read or when it cannot be. */
@Composable
fun VideoThumb(uri: String, modifier: Modifier = Modifier) {
    val context = LocalContext.current.applicationContext
    val bitmap by produceState(thumbs.get(uri), uri) {
        if (value == null) {
            value = withContext(Dispatchers.IO) {
                oneAtATime.withLock { thumbs.get(uri) ?: runCatching { load(context, uri) }.getOrNull()?.also { thumbs.put(uri, it) } }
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
