package app.copycut.media

import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.os.Build

/** Bound decoded frames on API 27+ and support the app's API 26 minimum. */
internal fun MediaMetadataRetriever.scaledFrame(timeUs: Long, option: Int, side: Int): Bitmap? {
    if (Build.VERSION.SDK_INT >= 27) return getScaledFrameAtTime(timeUs, option, side, side)
    val frame = getFrameAtTime(timeUs, option) ?: return null
    val scale = side.toFloat() / maxOf(frame.width, frame.height)
    if (scale >= 1f) return frame
    return Bitmap.createScaledBitmap(frame, maxOf(1, (frame.width * scale).toInt()),
        maxOf(1, (frame.height * scale).toInt()), true).also { if (it !== frame) frame.recycle() }
}
