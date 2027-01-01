package app.copycut.media

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build

internal fun Context.isPhoto(uri: Uri) =
    uri.scheme == "content" && contentResolver.getType(uri)?.startsWith("image/") == true

// Decode to a bounded software bitmap, preserving orientation on API 28+.
internal fun Context.readPhoto(uri: Uri, side: Int): Bitmap {
    if (Build.VERSION.SDK_INT >= 28) {
        return ImageDecoder.decodeBitmap(ImageDecoder.createSource(contentResolver, uri)) { decoder, info, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            val size = info.size
            val ratio = minOf(1.0, side.toDouble() / maxOf(size.width, size.height))
            decoder.setTargetSize(maxOf(1, (size.width * ratio).toInt()), maxOf(1, (size.height * ratio).toInt()))
        }
    }
    val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    contentResolver.openInputStream(uri).use { BitmapFactory.decodeStream(it, null, opts) }
    opts.inJustDecodeBounds = false
    while (maxOf(opts.outWidth, opts.outHeight) / opts.inSampleSize > side) opts.inSampleSize *= 2
    return checkNotNull(contentResolver.openInputStream(uri).use { BitmapFactory.decodeStream(it, null, opts) })
}
