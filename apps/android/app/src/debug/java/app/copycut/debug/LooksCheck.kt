package app.copycut.debug

import android.content.Context
import app.copycut.analysis.LOOKS_DIM
import app.copycut.analysis.LOOKS_SIDE
import app.copycut.analysis.Looks
import app.copycut.analysis.clipLooks
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * The looks model alone: `looks.onnx` on `pixels.f32` (frames as the model takes them, written
 * by `copycut_analyzer.phone_looks fixture`) into `phone.f32`, for its `check` command.
 */
internal fun looksOfPixels(dir: File): String {
    val frame = 3 * LOOKS_SIDE * LOOKS_SIDE
    val pixels = File(dir, "pixels.f32")
    val count = (pixels.length() / (4L * frame)).toInt()
    val out = ByteBuffer.allocate(count * LOOKS_DIM * 4).order(ByteOrder.LITTLE_ENDIAN)
    val loadStarted = System.currentTimeMillis()
    var runMs = 0L
    val loadMs: Long
    Looks(File(dir, "looks.onnx")).use { looks ->
        loadMs = System.currentTimeMillis() - loadStarted
        pixels.inputStream().channel.use { channel ->
            val one = ByteBuffer.allocateDirect(4 * frame).order(ByteOrder.LITTLE_ENDIAN)
            repeat(count) {
                one.clear()
                while (one.hasRemaining() && channel.read(one) >= 0) Unit
                one.flip()
                val started = System.currentTimeMillis()
                val vector = looks.vector(one.asFloatBuffer())
                runMs += System.currentTimeMillis() - started
                vector.forEach(out::putFloat)
            }
        }
    }
    File(dir, "phone.f32").writeBytes(out.array())
    return "looks: $count frames, model loaded in $loadMs ms, ${runMs / maxOf(1, count)} ms a frame"
}

/**
 * The phone's whole path for every `clip_*.mp4` in [dir]: decode, pick and shrink the frames,
 * tile, resize, run the model. Writes `<clip>.looks.f32` (one vector a second) and
 * `<clip>.frames.rgb` (the shrunk frames, RGB) for `apps/android/tools/looks_clip.py check`.
 */
internal fun looksOfClips(context: Context, dir: File): String {
    val clips = dir.listFiles { f -> f.name.startsWith("clip_") && f.name.endsWith(".mp4") }!!.sortedBy { it.name }
    var frames = 0
    val started = System.currentTimeMillis()
    Looks(File(dir, "looks.onnx")).use { looks ->
        for (clip in clips) {
            val name = clip.name.removeSuffix(".mp4")
            File(dir, "$name.frames.rgb").outputStream().buffered().use { shrunk ->
                val vectors = clipLooks(context, android.net.Uri.fromFile(clip), looks) { rgb, _, _ -> shrunk.write(rgb) }
                val out = ByteBuffer.allocate(vectors.size * LOOKS_DIM * 4).order(ByteOrder.LITTLE_ENDIAN)
                vectors.forEach { it.forEach(out::putFloat) }
                File(dir, "$name.looks.f32").writeBytes(out.array())
                frames += vectors.size
            }
        }
    }
    return "looks: ${clips.size} clips, $frames frames in ${(System.currentTimeMillis() - started) / 1000} s"
}
