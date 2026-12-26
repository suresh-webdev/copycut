package app.copycut.debug

import app.copycut.analysis.CUTOUT_SIDE
import app.copycut.analysis.Cutouts
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer

/**
 * The cut-out model alone: `cutouts/{enc,first,track}.onnx` on `pixels.f32` (frames as the model
 * takes them) and `box.f32`, written by `copycut_analyzer.phone_cutouts fixture`, into
 * `phone-masks.f32`, for its `compare` command.
 */
internal fun cutoutsOfPixels(dir: File): String {
    val frame = 3 * CUTOUT_SIDE * CUTOUT_SIDE
    val pixels = File(dir, "pixels.f32")
    val count = (pixels.length() / (4L * frame)).toInt()
    val box = FloatArray(4)
    ByteBuffer.wrap(File(dir, "box.f32").readBytes()).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer().get(box)
    val loadStarted = System.currentTimeMillis()
    val loadMs: Long
    val runMs: Long
    val masks = Cutouts(File(dir, "cutouts")).use { cutouts ->
        loadMs = System.currentTimeMillis() - loadStarted
        val started = System.currentTimeMillis()
        pixels.inputStream().channel.use { channel ->
            val one = ByteBuffer.allocateDirect(4 * frame).order(ByteOrder.LITTLE_ENDIAN)
            val frames = sequence<FloatBuffer> {
                repeat(count) {
                    one.clear()
                    while (one.hasRemaining() && channel.read(one) >= 0) Unit
                    one.flip()
                    yield(one.asFloatBuffer())
                }
            }
            cutouts.follow(frames, box)
        }.also { runMs = System.currentTimeMillis() - started }
    }
    val out = ByteBuffer.allocate(masks.sumOf { it.size } * 4).order(ByteOrder.LITTLE_ENDIAN)
    masks.forEach { mask -> mask.forEach(out::putFloat) }
    File(dir, "phone-masks.f32").writeBytes(out.array())
    val heapMb = Runtime.getRuntime().let { (it.totalMemory() - it.freeMemory()) shr 20 }
    return "cut-outs: $count frames, models loaded in $loadMs ms, ${runMs / maxOf(1, count)} ms a frame, heap $heapMb MB"
}
