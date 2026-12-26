package app.copycut.render

import android.content.res.AssetManager
import android.graphics.Bitmap
import android.graphics.BlurMaskFilter
import android.graphics.Canvas
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Rect as PixelRect
import android.graphics.Typeface

/**
 * Draws a text layer as the web renderer's browser does (`TextLayer.tsx`), with the same font
 * files: the pixels (premultiplied) and the whole-pixel place in the frame they belong to, so
 * [FrameRenderer] copies them 1:1. The text is rasterised at its final scale, not resampled.
 */
internal class TextPainter(private val assets: AssetManager, private val width: Int, private val height: Int) {
    private val typefaces = HashMap<Pair<FontFace, Int>, Typeface>()

    // Letters at fractions of a pixel, unhinted, as Chrome sets them. LINEAR_TEXT matters: without
    // it Android rounds each letter's advance and a title came out up to 1% narrower (measured).
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.SUBPIXEL_TEXT_FLAG or Paint.LINEAR_TEXT_FLAG).apply { hinting = Paint.HINTING_OFF }

    private fun typeface(face: FontFace, weight: Int): Typeface = typefaces.getOrPut(face to weight) {
        // The file's name lists its variable axes (`-wght`, `-wdth`); a fixed face has none to set.
        val axes = listOfNotNull(
            "'wght' $weight".takeIf { "wght" in face.file },
            "'wdth' ${face.width}".takeIf { "wdth" in face.file },
        )
        Typeface.Builder(assets, face.file).apply { if (axes.isNotEmpty()) setFontVariationSettings(axes.joinToString(", ")) }.build()
    }

    /**
     * Null when nothing of the text is inside the frame. With [blocks] (the whole frame as the
     * box, as `TextLayer.tsx` gives `Blocks`) the letters are drawn through its transform, inside
     * the part its clip shows. With [pin] (its corners now, frame fractions) they are first drawn
     * in perspective, the item's pin rectangle onto those corners.
     */
    fun draw(item: TextItem, look: TextLook, blocks: ShapeFrame? = null, pin: List<Double>? = null): Pair<Bitmap, PixelRect>? {
        if (look.text.isEmpty()) return null
        val face = checkNotNull(fontFace(item.family, item.weight)) { "font not bundled" }
        val fontSize = item.sizeRel * height
        paint.typeface = typeface(face, drawnWeight(face, item.weight))
        paint.textSize = (fontSize * face.sizeAdjust).toFloat()
        paint.letterSpacing = (look.letterSpacing / face.sizeAdjust).toFloat() // em of the drawn size
        paint.isFakeBoldText = fauxBold(face, item.weight)
        paint.textSkewX = if (item.italic) -0.25f else 0f // no italic faces are bundled: the browser's slant
        paint.color = item.color
        // `style.outlineRel`: the web's -webkit-text-stroke, centred on the letters' edge, mitred
        paint.style = if (item.outlineRel > 0) Paint.Style.STROKE else Paint.Style.FILL
        paint.strokeWidth = (item.outlineRel * height).toFloat()
        val lines = look.text.split("\n")
        val metrics = paint.fontMetrics
        val spacing = look.letterSpacing * fontSize
        val widths = lines.map { paint.measureText(it).toDouble() }
        val box = textBox(fontSize, spacing, item.align, widths, -metrics.ascent.toDouble(), metrics.descent.toDouble())
        val sx = look.scale
        val sy = look.scale * item.scaleY
        val cx = item.x * width
        val cy = item.y * height + look.dy
        // ink reaches outside the box (line-height 1, slants, script swashes): a font size of room
        val room = fontSize * maxOf(sx, sy)
        val place = PixelRect(
            Math.floor(cx - box.w * sx / 2 - room).toInt(), Math.floor(cy - box.h * sy / 2 - room).toInt(),
            Math.ceil(cx + box.w * sx / 2 + room).toInt(), Math.ceil(cy + box.h * sy / 2 + room).toInt(),
        )
        val pinned = if (pin == null || item.pin == null) null else Matrix().apply {
            val r = item.pin.rect
            val m = pinMap(Rect(r.x * width, r.y * height, r.w * width, r.h * height), pin.mapIndexed { i, v -> v * if (i % 2 == 0) width else height })
            setValues(floatArrayOf(m[0].toFloat(), m[1].toFloat(), m[2].toFloat(), m[3].toFloat(), m[4].toFloat(), m[5].toFloat(), m[6].toFloat(), m[7].toFloat(), 1f))
        }
        if (pinned != null) {
            val moved = android.graphics.RectF(place).also { pinned.mapRect(it) }
            place.set(Math.floor(moved.left.toDouble()).toInt(), Math.floor(moved.top.toDouble()).toInt(), Math.ceil(moved.right.toDouble()).toInt(), Math.ceil(moved.bottom.toDouble()).toInt())
        }
        // a blur track (v23's glow): the letters are painted with room for what it spreads, also
        // past the frame's edge, and softened afterwards
        val sigma = blocks?.let { textBlurSigma(it.blurPx, it.toFrame) } ?: 0.0
        val spread = Math.ceil(3 * sigma).toInt()
        if (blocks != null) {
            // where the transform puts the text's room, inside what the clip shows
            val moved = android.graphics.RectF(place).also { blocks.matrix().mapRect(it) }
            val shown = blocks.points
            place.set(
                Math.floor(maxOf(moved.left.toDouble(), shown.minOf { it.first })).toInt(), Math.floor(maxOf(moved.top.toDouble(), shown.minOf { it.second })).toInt(),
                Math.ceil(minOf(moved.right.toDouble(), shown.maxOf { it.first })).toInt(), Math.ceil(minOf(moved.bottom.toDouble(), shown.maxOf { it.second })).toInt(),
            )
            if (place.isEmpty) return null
        }
        if (!place.intersect(-spread, -spread, width + spread, height + spread)) return null
        val bitmap = Bitmap.createBitmap(place.width(), place.height(), Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.translate(-place.left.toFloat(), -place.top.toFloat())
        if (blocks != null) {
            canvas.concat(blocks.matrix())
            canvas.clipPath(blocks.path())
        }
        if (pinned != null) canvas.concat(pinned)
        for ((line, at) in lines.zip(box.lines)) {
            canvas.save()
            canvas.translate(cx.toFloat(), baselineY(cy, (at.baseline - box.h / 2) * sy).toFloat())
            canvas.scale(sx.toFloat(), sy.toFloat())
            // Android puts half the letter spacing before each letter, CSS all of it after
            canvas.drawText(line, (at.x - box.w / 2 - spacing / 2).toFloat(), 0f, paint)
            canvas.restore()
        }
        // Skia's radius for a Gaussian of that sigma; under half a pixel there is nothing to soften
        val radius = (sigma - 0.5) / 0.57735
        return if (radius > 0) soften(bitmap, place, radius.toFloat(), item.color) else bitmap to place
    }

    /**
     * [bitmap] (one colour, at [place]) blurred: its coverage through Skia's Gaussian, painted in
     * the colour again (the same as blurring the premultiplied pixels), cut to the frame.
     */
    private fun soften(bitmap: Bitmap, place: PixelRect, radius: Float, color: Int): Pair<Bitmap, PixelRect>? {
        val offset = IntArray(2)
        val coverage = bitmap.extractAlpha(Paint().apply { maskFilter = BlurMaskFilter(radius, BlurMaskFilter.Blur.NORMAL) }, offset)
        bitmap.recycle()
        val grown = PixelRect(place.left + offset[0], place.top + offset[1], place.left + offset[0] + coverage.width, place.top + offset[1] + coverage.height)
        val shown = PixelRect(grown)
        if (!shown.intersect(0, 0, width, height)) return null.also { coverage.recycle() }
        val out = Bitmap.createBitmap(shown.width(), shown.height(), Bitmap.Config.ARGB_8888)
        // the coverage already carries the colour's own alpha
        Canvas(out).drawBitmap(coverage, (grown.left - shown.left).toFloat(), (grown.top - shown.top).toFloat(), Paint().apply { this.color = color or (0xFF shl 24) })
        coverage.recycle()
        return out to shown
    }
}
