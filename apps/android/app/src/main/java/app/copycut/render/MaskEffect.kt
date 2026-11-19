package app.copycut.render

import android.content.Context
import android.opengl.GLES20
import androidx.annotation.OptIn
import androidx.media3.common.util.GlProgram
import androidx.media3.common.util.GlUtil
import androidx.media3.common.util.Size
import androidx.media3.common.util.UnstableApi
import androidx.media3.effect.BaseGlShaderProgram
import androidx.media3.effect.GlEffect
import androidx.media3.effect.GlShaderProgram

/**
 * A clip's mask (`geometry.ts clipInset`): only the part of the clip's box inside the mask
 * window shows; the rest is transparent, so lower tracks show through. [windowAt] gives the
 * visible window in the box's own units (0-1, y down) for a composition time in µs.
 */
@OptIn(UnstableApi::class)
class MaskEffect(private val windowAt: (Long) -> Rect) : GlEffect {
    override fun toGlShaderProgram(context: Context, useHdr: Boolean): GlShaderProgram =
        MaskShaderProgram(useHdr, windowAt)
}

@OptIn(UnstableApi::class)
private class MaskShaderProgram(useHdr: Boolean, private val windowAt: (Long) -> Rect) :
    BaseGlShaderProgram(useHdr, 1) {
    private val program = GlProgram(VERTEX, FRAGMENT).apply {
        setBufferAttribute("aFramePosition", GlUtil.getNormalizedCoordinateBounds(), GlUtil.HOMOGENEOUS_COORDINATE_VECTOR_SIZE)
    }

    override fun configure(inputWidth: Int, inputHeight: Int): Size = Size(inputWidth, inputHeight)

    override fun drawFrame(inputTexId: Int, presentationTimeUs: Long) {
        val w = windowAt(presentationTimeUs)
        program.use()
        program.setSamplerTexIdUniform("uTexSampler", inputTexId, 0)
        program.setFloatsUniform("uWindow", floatArrayOf(w.x.toFloat(), w.y.toFloat(), (w.x + w.w).toFloat(), (w.y + w.h).toFloat()))
        program.bindAttributesAndUniforms()
        GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
        GlUtil.checkGlError()
    }

    override fun release() {
        super.release()
        program.delete()
    }

    companion object {
        private const val VERTEX = """
            attribute vec4 aFramePosition;
            varying vec2 vUv;
            void main() {
              gl_Position = aFramePosition;
              vUv = aFramePosition.xy * 0.5 + 0.5;
            }"""

        // uWindow = (x0, y0, x1, y1) in the box's units with y down; GL texture y is up.
        private const val FRAGMENT = """
            precision mediump float;
            uniform sampler2D uTexSampler;
            uniform vec4 uWindow;
            varying vec2 vUv;
            void main() {
              vec2 p = vec2(vUv.x, 1.0 - vUv.y);
              float inside = step(uWindow.x, p.x) * step(p.x, uWindow.z)
                           * step(uWindow.y, p.y) * step(p.y, uWindow.w);
              gl_FragColor = texture2D(uTexSampler, vUv) * inside;
            }"""
    }
}
