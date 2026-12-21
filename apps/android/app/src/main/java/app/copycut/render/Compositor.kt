package app.copycut.render

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.opengl.GLES11Ext
import android.opengl.GLES20
import android.opengl.GLES30
import android.opengl.GLUtils
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.ceil

/** A text layer's pixels as a texture; [look] is what they were drawn for. */
internal class DrawnText(val look: TextLook, val texture: Int, val place: android.graphics.Rect?)

/** ADR 0003 matte for a clip: [text]'s alpha (frame px), at [opacity]; [inverse] shows everything else. */
internal class Matte(val text: DrawnText, val opacity: Float, val inverse: Boolean)

private val WHOLE = Rect(0.0, 0.0, 1.0, 1.0)
private val IDENTITY = Affine(1.0, 0.0, 0.0, 0.0, 1.0, 0.0)

/**
 * Draws one layer at a time into the frame (GLES 3). A clip is one shader: the source window
 * (cover-fit) stretched over the box, pixels outside the mask discarded so lower tracks show, a
 * radial smear, the colour table, then the block transform, clip shape and colour filters. A clip
 * with a motion smear or blur at this frame takes the web renderer's route instead: its picture
 * (with the colour table) is drawn into a texture the size of its box, the kernels run over that
 * with nothing outside the box (so edges turn translucent, as CSS filters leave them), and the
 * result is laid into the frame with the rest of its blocks.
 */
internal class Compositor(private val outW: Int, private val outH: Int) {
    /** The clip shader for one kind of source: the decoder's frame, or a picture drawn earlier. */
    private class ClipProgram(video: Boolean) {
        val id = link(VERTEX, clipFragment(video))
        private val locations = HashMap<String, Int>()
        fun u(name: String) = locations.getOrPut(name) { GLES20.glGetUniformLocation(id, name) }
    }

    private val quad = ByteBuffer.allocateDirect(8 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer()
        .put(floatArrayOf(0f, 0f, 1f, 0f, 0f, 1f, 1f, 1f)).position(0)
    private val videoProgram = ClipProgram(video = true)
    private val pictureProgram by lazy { ClipProgram(video = false) }
    private val kernelProgram by lazy { link(VERTEX, KERNEL_FRAGMENT) }
    private val flashProgram by lazy { link(VERTEX, FLASH_FRAGMENT) }
    private val textProgram by lazy { link(VERTEX, TEXT_FRAGMENT) }

    // A clip shape that is not a rectangle: its coverage, drawn on the CPU (anti-aliased, as
    // Chrome draws a clip-path) one pixel per box pixel, redrawn only when it changes.
    private val outlineTexture = IntArray(1)
    private var drawnOutline: Triple<Outline, Int, Int>? = null

    private fun outlineCoverage(outline: Outline, boxW: Double, boxH: Double) {
        val w = maxOf(1, ceil(boxW).toInt())
        val h = maxOf(1, ceil(boxH).toInt())
        if (outlineTexture[0] == 0) {
            GLES20.glGenTextures(1, outlineTexture, 0)
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, outlineTexture[0])
            for (f in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, f, GLES20.GL_LINEAR)
            for (f in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, f, GLES20.GL_CLAMP_TO_EDGE)
        }
        GLES20.glActiveTexture(GLES20.GL_TEXTURE3)
        GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, outlineTexture[0])
        val key = Triple(outline, w, h)
        if (drawnOutline == key) return
        val bitmap = Bitmap.createBitmap(w, h, Bitmap.Config.ALPHA_8)
        val canvas = Canvas(bitmap)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        canvas.scale((w / boxW).toFloat(), (h / boxH).toFloat()) // the outline is in px of the box itself
        outline.circle?.let { (x, y, r) -> canvas.drawCircle(x.toFloat(), y.toFloat(), r.toFloat(), paint) }
        outline.round?.let { (cut, r) ->
            val rect = RectF((cut * boxW).toFloat(), (cut * boxH).toFloat(), ((1 - cut) * boxW).toFloat(), ((1 - cut) * boxH).toFloat())
            canvas.drawRoundRect(rect, r.toFloat(), r.toFloat(), paint)
        }
        if (outline.polygons.isNotEmpty()) {
            val path = Path().apply { fillType = Path.FillType.WINDING } // CSS fills non-zero
            for (polygon in outline.polygons) {
                polygon.forEachIndexed { i, (x, y) -> if (i == 0) path.moveTo(x.toFloat(), y.toFloat()) else path.lineTo(x.toFloat(), y.toFloat()) }
                path.close()
            }
            canvas.drawPath(path, paint)
        }
        GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, bitmap, 0)
        bitmap.recycle()
        drawnOutline = key
    }

    // Two textures a smeared or blurred clip's picture goes back and forth between.
    private val targets = IntArray(2)
    private val framebuffer = IntArray(1)
    private var targetW = 0
    private var targetH = 0

    private fun quad(program: Int, blend: Int?, screen: Boolean = false) {
        val position = GLES20.glGetAttribLocation(program, "aPos")
        GLES20.glEnableVertexAttribArray(position)
        GLES20.glVertexAttribPointer(position, 2, GLES20.GL_FLOAT, false, 0, quad)
        if (blend != null) {
            GLES20.glEnable(GLES20.GL_BLEND)
            // Premultiplied screen: src + dst * (1 - src), with normal alpha compositing.
            if (screen) GLES20.glBlendFuncSeparate(GLES20.GL_ONE, GLES20.GL_ONE_MINUS_SRC_COLOR, GLES20.GL_ONE, GLES20.GL_ONE_MINUS_SRC_ALPHA)
            else GLES20.glBlendFunc(blend, GLES20.GL_ONE_MINUS_SRC_ALPHA)
        }
        GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4)
        if (blend != null) GLES20.glDisable(GLES20.GL_BLEND)
        check(GLES20.glGetError() == GLES20.GL_NO_ERROR) { "GL draw failed" }
    }

    /** Premultiplied text pixels, one texel per output pixel at the text's place (frame px, y down). */
    fun drawText(text: DrawnText, opacity: Float) {
        val place = text.place ?: return
        drawPremultiplied(text.texture, place, opacity)
    }
    private fun drawPremultiplied(texture: Int, place: android.graphics.Rect, opacity: Float, screen: Boolean = false) {
        if (opacity <= 0f) return
        val program = textProgram
        GLES20.glUseProgram(program)
        GLES20.glUniform4f(GLES20.glGetUniformLocation(program, "uBox"), 2f * place.left / outW - 1, 1 - 2f * place.top / outH,
            2f * place.right / outW - 1, 1 - 2f * place.bottom / outH)
        GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
        GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texture)
        GLES20.glUniform1i(GLES20.glGetUniformLocation(program, "uText"), 0)
        GLES20.glUniform1f(GLES20.glGetUniformLocation(program, "uOpacity"), opacity)
        quad(program, GLES20.GL_ONE, screen)
    }
    private val polygonTexture = IntArray(1)
    fun drawPolygon(shape: PolygonFrame, color: Int, screen: Boolean) {
        val left = kotlin.math.floor(shape.points.minOf { it.first }).toInt().coerceIn(0, outW)
        val right = ceil(shape.points.maxOf { it.first }).toInt().coerceIn(0, outW)
        val top = kotlin.math.floor(shape.points.minOf { it.second }).toInt().coerceIn(0, outH)
        val bottom = ceil(shape.points.maxOf { it.second }).toInt().coerceIn(0, outH)
        if (right <= left || bottom <= top) return
        val path = Path().apply {
            moveTo((shape.points[0].first - left).toFloat(), (shape.points[0].second - top).toFloat())
            for ((x, y) in shape.points.drop(1)) lineTo((x - left).toFloat(), (y - top).toFloat())
            close()
        }
        val bitmap = Bitmap.createBitmap(right - left, bottom - top, Bitmap.Config.ARGB_8888)
        try {
            Canvas(bitmap).drawPath(path, Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = color })
            if (polygonTexture[0] == 0) GLES20.glGenTextures(1, polygonTexture, 0)
            GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, polygonTexture[0])
            for (p in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_NEAREST)
            for (p in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, p, GLES20.GL_CLAMP_TO_EDGE)
            GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, bitmap, 0)
            drawPremultiplied(polygonTexture[0], android.graphics.Rect(left, top, right, bottom), shape.opacity, screen)
        } finally {
            bitmap.recycle()
        }
    }

    fun drawFlash(flash: WarmFlash, opacity: Float) {
        if (opacity <= 0f) return
        val program = flashProgram
        fun location(name: String) = GLES20.glGetUniformLocation(program, name)
        GLES20.glUseProgram(program)
        GLES20.glUniform4f(location("uBox"), -1f, 1f, 1f, -1f)
        val radians = Math.toRadians(flash.angle)
        val dx = kotlin.math.sin(radians) * outW
        val dy = -kotlin.math.cos(radians) * outH
        val length = abs(dx) + abs(dy)
        GLES20.glUniform2f(location("uDirection"), (dx / length).toFloat(), (dy / length).toFloat())
        GLES20.glUniform1f(location("uOpacity"), opacity)
        for ((i, color) in flash.colors.withIndex()) {
            GLES20.glUniform3f(location("uColor$i"), (color shr 16 and 255) / 255f,
                (color shr 8 and 255) / 255f, (color and 255) / 255f)
        }
        quad(program, GLES20.GL_SRC_ALPHA)
    }

    /** What every clip draw sets: where the quad goes (NDC: left, top, right, bottom) and its blocks. */
    private fun use(p: ClipProgram, ndc: FloatArray, mask: Rect, toSource: Affine, shown: Shown, filters: List<DoubleArray>, opacity: Float, boxPx: Pair<Double, Double> = 1.0 to 1.0, slices: DoubleArray? = null, matte: Matte? = null) {
        GLES20.glUseProgram(p.id)
        // the matte is frame-sized, laid over the clip's outer box (CSS mask), as the web does
        val place = matte?.text?.place
        GLES20.glUniform1f(p.u("uMatteOn"), if (matte == null) 0f else if (matte.inverse) -1f else 1f)
        if (matte != null) {
            GLES20.glUniform4f(p.u("uBoxFrame"), (ndc[0] + 1) / 2, (1 - ndc[1]) / 2, (ndc[2] - ndc[0]) / 2, (ndc[1] - ndc[3]) / 2)
            GLES20.glUniform4f(p.u("uMatteRect"), (place?.left ?: 0).toFloat() / outW, (place?.top ?: 0).toFloat() / outH,
                (place?.width() ?: 0).toFloat() / outW, (place?.height() ?: 0).toFloat() / outH)
            GLES20.glUniform1f(p.u("uMatteOpacity"), if (place == null) 0f else matte.opacity)
            GLES20.glActiveTexture(GLES20.GL_TEXTURE4)
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, matte.text.texture)
            GLES20.glUniform1i(p.u("uMatte"), 4)
        }
        // slices: each band's sideways shift, in box units
        GLES20.glUniform1i(p.u("uSliceN"), slices?.size ?: 0)
        if (slices != null) GLES20.glUniform1fv(p.u("uSliceDx"), slices.size, FloatArray(slices.size) { (slices[it] / boxPx.first).toFloat() }, 0)
        val outline = shown.outline
        GLES20.glUniform1f(p.u("uOutlineOn"), if (outline != null) 1f else 0f)
        if (outline != null) {
            outlineCoverage(outline, boxPx.first, boxPx.second)
            GLES20.glUniform1i(p.u("uOutline"), 3)
            // the texture has whole pixels, the box may not: box units -> texture units
            GLES20.glUniform2f(p.u("uOutlineScale"), (boxPx.first / maxOf(1, ceil(boxPx.first).toInt())).toFloat(),
                (boxPx.second / maxOf(1, ceil(boxPx.second).toInt())).toFloat())
        }
        GLES20.glUniform4f(p.u("uBox"), ndc[0], ndc[1], ndc[2], ndc[3])
        GLES20.glUniform4f(p.u("uMask"), mask.x.toFloat(), mask.y.toFloat(), (mask.x + mask.w).toFloat(), (mask.y + mask.h).toFloat())
        GLES20.glUniform3f(p.u("uToSourceU"), toSource.a.toFloat(), toSource.b.toFloat(), toSource.c.toFloat())
        GLES20.glUniform3f(p.u("uToSourceV"), toSource.d.toFloat(), toSource.e.toFloat(), toSource.f.toFloat())
        GLES20.glUniform4f(p.u("uShown"), shown.x0.toFloat(), shown.y0.toFloat(), shown.x1.toFloat(), shown.y1.toFloat())
        GLES20.glUniform3f(p.u("uShownEdge"), shown.a.toFloat(), shown.b.toFloat(), shown.c.toFloat())
        val steps = FloatArray(4 * 3 * filters.size) { filters[it / 12][it % 12].toFloat() }
        GLES20.glUniform1i(p.u("uFilterN"), filters.size)
        if (steps.isNotEmpty()) GLES20.glUniform4fv(p.u("uFilter"), steps.size / 4, steps, 0)
        GLES20.glUniform1f(p.u("uOpacity"), opacity)
    }

    /** The decoder's frame, its cover-fit window, turn, colour table and radial smear. */
    private fun source(source: ClipDecoder, lut: Int, window: Rect, media: Affine, radial: Radial?, cut: Int) {
        val p = videoProgram
        // ADR 0009 cut-out: the matte frame lies over the whole source picture
        GLES20.glUniform1f(p.u("uCutOn"), if (cut != 0) 1f else 0f)
        GLES20.glActiveTexture(GLES20.GL_TEXTURE5)
        GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, cut)
        GLES20.glUniform1i(p.u("uCut"), 5)
        GLES20.glUniform3f(p.u("uMediaU"), media.a.toFloat(), media.b.toFloat(), media.c.toFloat())
        GLES20.glUniform3f(p.u("uMediaV"), media.d.toFloat(), media.e.toFloat(), media.f.toFloat())
        GLES20.glUniformMatrix4fv(p.u("uTex"), 1, false, source.matrix, 0)
        GLES20.glUniform4f(p.u("uWindow"), window.x.toFloat(), window.y.toFloat(), window.w.toFloat(), window.h.toFloat())
        val scales = radial?.let { r -> radialScales(r.amount).map { it.toFloat() }.toFloatArray() } ?: floatArrayOf(1f)
        GLES20.glUniform1i(p.u("uTaps"), scales.size)
        GLES20.glUniform1fv(p.u("uScales"), scales.size, scales, 0)
        GLES20.glUniform2f(p.u("uOrigin"), radial?.originX?.toFloat() ?: 0f, radial?.originY?.toFloat() ?: 0f)
        GLES20.glActiveTexture(GLES20.GL_TEXTURE0)
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, source.texture)
        GLES20.glUniform1i(p.u("uSrc"), 0)
        GLES20.glActiveTexture(GLES20.GL_TEXTURE1)
        GLES20.glBindTexture(GLES30.GL_TEXTURE_3D, lut)
        GLES20.glUniform1i(p.u("uLut"), 1)
        GLES20.glUniform1f(p.u("uLutOn"), if (lut != 0) 1f else 0f)
        GLES20.glUniform1f(p.u("uLutN"), LUT_POINTS.toFloat())
    }

    fun draw(source: ClipDecoder, lut: Int, b: Rect, mask: Rect, window: Rect, media: Affine, look: BlockLook, opacity: Float, matte: Matte? = null, cut: Int = 0) {
        val shown = look.shown
        if (opacity <= 0f || shown == null) return
        val ndc = floatArrayOf((2 * b.x - 1).toFloat(), (1 - 2 * b.y).toFloat(), (2 * (b.x + b.w) - 1).toFloat(), (1 - 2 * (b.y + b.h)).toFloat())
        val kernels = kernels(look)
        val boxPx = b.w * outW to b.h * outH
        if (kernels.isEmpty()) {
            use(videoProgram, ndc, mask, look.toSource, shown, look.filters, opacity, boxPx, look.slices, matte)
            source(source, lut, window, media, look.radial, cut)
            // a clip shape's or matte's anti-aliased edge is partly transparent: it blends like a fade
            quad(videoProgram.id, if (opacity < 1f || shown.outline != null || matte != null || cut != 0) GLES20.GL_ONE else null)
            return
        }
        // The picture in a texture, one texel per output pixel: the box, and around it room for what
        // the kernels spill, which shows only where a transform brings it into the box.
        val boxW = b.w * outW
        val boxH = b.h * outH
        val spill = kernels.sumOf { taps -> taps.maxOf { maxOf(abs(it.dx), abs(it.dy)) } }
        val pad = 1 + if (look.toSource == IDENTITY) 0 else ceil(spill).toInt()
        val w = ceil(boxW).toInt() + 2 * pad
        val h = ceil(boxH).toInt() + 2 * pad
        target(w, h)
        GLES20.glViewport(0, 0, w, h)
        attach(0)
        GLES20.glClearColor(0f, 0f, 0f, 0f)
        GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT)
        // row 0 of the texture is the top of the box
        val inner = floatArrayOf(2f * pad / w - 1, 2f * pad / h - 1, (2 * (pad + boxW) / w - 1).toFloat(), (2 * (pad + boxH) / h - 1).toFloat())
        // the slices are part of the picture the kernels run over: the web's filters sit on their parent
        use(videoProgram, inner, WHOLE, IDENTITY, Shown(0.0, 0.0, 1.0, 1.0), emptyList(), 1f, boxPx, look.slices)
        source(source, lut, window, media, look.radial, cut)
        quad(videoProgram.id, null)
        var from = 0
        for (taps in kernels) {
            attach(1 - from)
            GLES20.glUseProgram(kernelProgram)
            fun location(name: String) = GLES20.glGetUniformLocation(kernelProgram, name)
            GLES20.glUniform4f(location("uBox"), -1f, -1f, 1f, 1f)
            GLES20.glActiveTexture(GLES20.GL_TEXTURE2)
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, targets[from])
            GLES20.glUniform1i(location("uSrc"), 2)
            GLES20.glUniform2f(location("uTexel"), 1f / w, 1f / h)
            GLES20.glUniform1i(location("uN"), taps.size)
            GLES20.glUniform3fv(location("uTap"), taps.size, FloatArray(3 * taps.size) { i ->
                taps[i / 3].let { t -> if (i % 3 == 0) t.dx else if (i % 3 == 1) t.dy else t.weight }.toFloat()
            }, 0)
            quad(kernelProgram, null)
            from = 1 - from
        }
        GLES20.glBindFramebuffer(GLES20.GL_FRAMEBUFFER, 0)
        GLES20.glViewport(0, 0, outW, outH)
        val p = pictureProgram
        val all = if (look.unclipped) Shown(-1e9, -1e9, 1e9, 1e9) else shown
        use(p, ndc, mask, look.toSource, all, look.filters, opacity, boxPx, matte = matte)
        GLES20.glUniform4f(p.u("uInner"), pad.toFloat() / w, pad.toFloat() / h, (boxW / w).toFloat(), (boxH / h).toFloat())
        GLES20.glActiveTexture(GLES20.GL_TEXTURE2)
        GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, targets[from])
        GLES20.glUniform1i(p.u("uSrc"), 2)
        quad(p.id, GLES20.GL_ONE)
    }

    /** The kernel passes [look] asks for, in the web renderer's filter order: motion smear, then blur. */
    private fun kernels(look: BlockLook): List<List<Tap>> = buildList {
        look.smear?.let { (dx, dy) -> add(smearTaps(dx, dy)) }
        if (look.blurPx > 0) {
            for (sigma in blurPasses(look.blurPx)) {
                val taps = blurTaps(sigma)
                add(taps.map { Tap(it.first, 0.0, it.second) })
                add(taps.map { Tap(0.0, it.first, it.second) })
            }
        }
    }

    private fun target(w: Int, h: Int) {
        if (w == targetW && h == targetH) return
        val limit = IntArray(1)
        GLES20.glGetIntegerv(GLES20.GL_MAX_TEXTURE_SIZE, limit, 0)
        check(w <= limit[0] && h <= limit[0]) { "a smeared clip of $w x $h px is larger than this GPU's textures" }
        if (targetW == 0) {
            GLES20.glGenTextures(2, targets, 0)
            GLES20.glGenFramebuffers(1, framebuffer, 0)
        }
        for (texture in targets) {
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, texture)
            GLES20.glTexImage2D(GLES20.GL_TEXTURE_2D, 0, GLES30.GL_RGBA8, w, h, 0, GLES20.GL_RGBA, GLES20.GL_UNSIGNED_BYTE, null)
            for (f in listOf(GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_TEXTURE_MAG_FILTER)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, f, GLES20.GL_LINEAR)
            for (f in listOf(GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_TEXTURE_WRAP_T)) GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D, f, GLES20.GL_CLAMP_TO_EDGE)
        }
        targetW = w
        targetH = h
    }

    private fun attach(target: Int) {
        GLES20.glBindFramebuffer(GLES20.GL_FRAMEBUFFER, framebuffer[0])
        GLES20.glFramebufferTexture2D(GLES20.GL_FRAMEBUFFER, GLES20.GL_COLOR_ATTACHMENT0, GLES20.GL_TEXTURE_2D, targets[target], 0)
        check(GLES20.glCheckFramebufferStatus(GLES20.GL_FRAMEBUFFER) == GLES20.GL_FRAMEBUFFER_COMPLETE) { "GL framebuffer incomplete" }
    }

    private companion object {
        const val VERTEX = """#version 300 es
            in vec2 aPos; // box units, y down
            uniform vec4 uBox; // NDC: left, top, right, bottom
            out vec2 vBox;
            void main() {
              vBox = aPos;
              gl_Position = vec4(mix(uBox.x, uBox.z, aPos.x), mix(uBox.y, uBox.w, aPos.y), 0.0, 1.0);
            }"""

        const val FLASH_FRAGMENT = """#version 300 es
            precision highp float;
            uniform vec2 uDirection;
            uniform float uOpacity;
            uniform vec3 uColor0;
            uniform vec3 uColor1;
            uniform vec3 uColor2;
            in vec2 vBox;
            out vec4 outColor;
            void main() {
              float t = clamp(dot(vBox - vec2(0.5), uDirection) + 0.5, 0.0, 1.0);
              vec3 c = t < 0.5 ? mix(uColor0, uColor1, 2.0 * t) :
                mix(uColor1, uColor2, 2.0 * t - 1.0);
              outColor = vec4(c, uOpacity);
            }"""

        const val TEXT_FRAGMENT = """#version 300 es
            precision highp float;
            uniform sampler2D uText;
            uniform float uOpacity;
            in vec2 vBox;
            out vec4 outColor;
            void main() { outColor = texture(uText, vBox) * uOpacity; }"""

        // One pass of a smear or blur over the whole texture (premultiplied): the weighted taps of
        // Blocks.kt, offsets in texels. The texture's edge is transparent, so reads past it are too.
        const val KERNEL_FRAGMENT = """#version 300 es
            precision highp float;
            uniform sampler2D uSrc;
            uniform vec2 uTexel;
            uniform int uN;
            uniform vec3 uTap[$MAX_TAPS]; // dx, dy, weight
            in vec2 vBox;
            out vec4 outColor;
            void main() {
              vec4 c = vec4(0.0);
              for (int i = 0; i < uN; i++) c += texture(uSrc, vBox + uTap[i].xy * uTexel) * uTap[i].z;
              outColor = c;
            }"""

        // The picture at a point of the box before its transform, premultiplied. From the decoder:
        // the source window is source-relative with y down, SurfaceTexture coordinates have y up; the
        // radial smear lays the picture at its scales over one another as the web does (copy i at
        // opacity 1 / (i + 1): the plain average when nothing is transparent), then comes the colour
        // table. A cut-out's matte frame (grey = coverage) lies over the whole source, y down.
        private const val VIDEO_UNIFORMS = """
            uniform samplerExternalOES uSrc;
            uniform highp sampler3D uLut;
            uniform mat4 uTex;
            uniform vec4 uWindow; // x, y, w, h
            uniform float uLutOn;
            uniform float uLutN;
            uniform vec3 uMediaU;    // sourceTurn: box point -> the media's own point
            uniform vec3 uMediaV;
            uniform int uTaps;       // radial smear: the scales the picture is averaged at
            uniform float uScales[$RADIAL_TAPS];
            uniform vec2 uOrigin;
            uniform float uCutOn;
            uniform sampler2D uCut;
            vec4 picture(vec2 p) {
              vec4 sum = vec4(0.0);
              for (int i = 0; i < uTaps; i++) {
                vec2 q = uOrigin + (p - uOrigin) / uScales[i];
                vec2 s = uWindow.xy + vec2(dot(uMediaU, vec3(q, 1.0)), dot(uMediaV, vec3(q, 1.0))) * uWindow.zw;
                float a = uCutOn > 0.5 ? texture(uCut, s).r : 1.0;
                float o = 1.0 / float(i + 1);
                sum = sum * (1.0 - o * a) + vec4(texture(uSrc, (uTex * vec4(s.x, 1.0 - s.y, 0.0, 1.0)).xy).rgb * a, a) * o;
              }
              vec3 c = sum.a > 0.0 ? sum.rgb / sum.a : vec3(0.0);
              if (uLutOn > 0.5) c = texture(uLut, c * ((uLutN - 1.0) / uLutN) + 0.5 / uLutN).rgb;
              return vec4(c * sum.a, sum.a);
            }"""
        private const val DRAWN_UNIFORMS = """
            uniform sampler2D uSrc;
            uniform vec4 uInner; // where the box sits in the texture: x, y, w, h
            vec4 picture(vec2 p) {
              vec2 uv = uInner.xy + p * uInner.zw;
              if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
              return texture(uSrc, uv);
            }"""

        fun clipFragment(video: Boolean) = """#version 300 es
            ${if (video) "#extension GL_OES_EGL_image_external_essl3 : require" else ""}
            precision highp float;
            uniform vec4 uMask;   // x0, y0, x1, y1 in box units
            uniform float uOpacity;
            uniform vec3 uToSourceU; // Blocks.kt Affine: box point -> the point before the transform
            uniform vec3 uToSourceV;
            uniform vec4 uShown;     // clip shape: x0, y0, x1, y1 in box units
            uniform vec3 uShownEdge; // and a*u + b*v <= c
            uniform float uOutlineOn; // any other clip shape: its coverage, one texel per box px
            uniform sampler2D uOutline;
            uniform vec2 uOutlineScale;
            uniform float uMatteOn;   // 1: shown through the matte's alpha, -1: everywhere but, 0: none
            uniform sampler2D uMatte;
            uniform vec4 uBoxFrame;   // the outer box in frame units: x, y, w, h (y down)
            uniform vec4 uMatteRect;  // where the matte's pixels sit in the frame
            uniform float uMatteOpacity;
            uniform int uSliceN;      // slices: bands of the box, each shifted sideways (box units)
            uniform float uSliceDx[32];
            uniform int uFilterN;
            uniform vec4 uFilter[21]; // 7 CSS filter steps x 3 rows (r, g, b, offset)
            in vec2 vBox;
            out vec4 outColor;
            ${if (video) VIDEO_UNIFORMS else DRAWN_UNIFORMS}
            void main() {
              if (vBox.x < uMask.x || vBox.x > uMask.z || vBox.y < uMask.y || vBox.y > uMask.w) discard;
              vec2 p = vec2(dot(uToSourceU, vec3(vBox, 1.0)), dot(uToSourceV, vec3(vBox, 1.0)));
              ${if (video) "if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) discard;" else ""}
              if (p.x < uShown.x || p.x > uShown.z || p.y < uShown.y || p.y > uShown.w || dot(uShownEdge.xy, p) > uShownEdge.z) discard;
              float coverage = uOutlineOn > 0.5 ? texture(uOutline, p * uOutlineScale).a : 1.0;
              if (uMatteOn != 0.0) {
                vec2 t = (uBoxFrame.xy + vBox * uBoxFrame.zw - uMatteRect.xy) / uMatteRect.zw;
                float m = (t.x >= 0.0 && t.x <= 1.0 && t.y >= 0.0 && t.y <= 1.0) ? texture(uMatte, t).a * uMatteOpacity : 0.0;
                coverage *= uMatteOn > 0.0 ? m : 1.0 - m;
              }
              if (coverage <= 0.0) discard;
              if (uSliceN > 0) {
                p.x -= uSliceDx[min(int(floor(p.y * float(uSliceN))), uSliceN - 1)];
                if (p.x < 0.0 || p.x > 1.0) discard; // the box clips what a band moved out of it
              }
              vec4 premultiplied = picture(p);
              float a = premultiplied.a;
              vec3 c = a > 0.0 ? min(premultiplied.rgb / a, 1.0) : vec3(0.0); // CSS filters work on plain colour
              for (int i = 0; i < 7; i++) {
                if (i >= uFilterN) break;
                vec4 v = vec4(c, 1.0);
                c = clamp(vec3(dot(uFilter[3 * i], v), dot(uFilter[3 * i + 1], v), dot(uFilter[3 * i + 2], v)), 0.0, 1.0);
              }
              outColor = vec4(c * a, a) * (uOpacity * coverage);
            }"""

        fun link(vertex: String, fragment: String): Int {
            fun shader(type: Int, src: String) = GLES20.glCreateShader(type).also {
                GLES20.glShaderSource(it, src)
                GLES20.glCompileShader(it)
                val ok = IntArray(1)
                GLES20.glGetShaderiv(it, GLES20.GL_COMPILE_STATUS, ok, 0)
                check(ok[0] != 0) { "shader: " + GLES20.glGetShaderInfoLog(it) }
            }
            return GLES20.glCreateProgram().also {
                GLES20.glAttachShader(it, shader(GLES20.GL_VERTEX_SHADER, vertex))
                GLES20.glAttachShader(it, shader(GLES20.GL_FRAGMENT_SHADER, fragment))
                GLES20.glLinkProgram(it)
                val ok = IntArray(1)
                GLES20.glGetProgramiv(it, GLES20.GL_LINK_STATUS, ok, 0)
                check(ok[0] != 0) { "program: " + GLES20.glGetProgramInfoLog(it) }
            }
        }
    }
}
