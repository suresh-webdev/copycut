package app.copycut.render

import android.content.Context
import app.copycut.media.scaledFrame
import app.copycut.media.readPhoto
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.opengl.GLES20
import android.opengl.GLUtils
import android.opengl.Matrix

internal interface FrameSource : AutoCloseable {
    val texture: Int
    val matrix: FloatArray
    fun show(targetUs: Long)
}

/** Compatibility path. Request only the visible frames, without external GL textures
 * or a persistent hardware decoder for every simultaneous layer of a collage. */
internal class BitmapDecoder(private val context: Context, private val uri: Uri, private val maxSide: Int, val still: Boolean = false) : FrameSource {
    private val reader = if (still) null else MediaMetadataRetriever().apply {
        try {
            setDataSource(context, uri)
        } catch (e: Exception) {
            release()
            throw e
        }
    }
    private val durationUs = reader?.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)
        ?.toLongOrNull()?.times(1000L) ?: Long.MAX_VALUE
    override val texture = IntArray(1).also { GLES20.glGenTextures(1, it, 0) }[0]
    // Bitmap rows run top to bottom. Reverse the shader's external-texture Y flip.
    override val matrix = FloatArray(16).apply {
        Matrix.setIdentityM(this, 0)
        this[5] = -1f
        this[13] = 1f
    }
    private var last = -1L

    init {
        GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texture)
        for (p in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER))
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_LINEAR)
        for (p in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T))
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_CLAMP_TO_EDGE)
    }

    override fun show(targetUs: Long) {
        val at = if (still) 0L else targetUs.coerceAtMost(durationUs - 1).coerceAtLeast(0)
        if (last == at) return
        val bitmap = if (reader == null) context.readPhoto(uri, maxSide) else reader.scaledFrame(at, MediaMetadataRetriever.OPTION_CLOSEST, maxSide)
            ?: reader.scaledFrame(at, MediaMetadataRetriever.OPTION_PREVIOUS_SYNC, maxSide)
            ?: error("no compatible frame")
        try {
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texture)
            GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, bitmap, 0)
            last = at
        } finally {
            bitmap.recycle()
        }
    }

    override fun close() {
        GLES20.glDeleteTextures(1, intArrayOf(texture), 0)
        reader?.release()
    }
}
