package app.copycut.debug

import android.app.Activity
import android.os.Bundle
import android.net.Uri
import android.util.Log
import android.widget.TextView
import app.copycut.analysis.LOOKS_DIM
import app.copycut.analysis.LOOKS_SIDE
import app.copycut.analysis.Looks
import app.copycut.media.cutPreviewPiece
import app.copycut.render.FrameRenderer
import app.copycut.render.planFor
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Debug builds only: render `project.json` + its media from the app's external files folder
 * `render/` with the phone renderer into `render/out.mp4`, to compare with the web renderer
 * (ADR 0006 gate 6). Started by `adb shell am start -n app.copycut/.debug.RenderActivity`.
 * Logs counts and timings only.
 */
class RenderActivity : Activity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val status = TextView(this).apply { text = "Rendering…" }
        setContentView(status)
        val root = if (intent.getBooleanExtra("internalFixture", false)) filesDir else getExternalFilesDir(null)
        val dir = File(root, "render")
        if (intent.getBooleanExtra("previewClipFixture", false)) {
            runPreviewClipFixture(dir, status)
            return
        }
        if (intent.getBooleanExtra("looksFixture", false)) {
            runLooksFixture(dir, status)
            return
        }
        scope.launch {
            val started = System.currentTimeMillis()
            val message = try {
                val plan = planFor(JSONObject(File(dir, "project.json").readText()))
                FrameRenderer(applicationContext).render(plan, dir, File(dir, "out.mp4"))
                "done in ${(System.currentTimeMillis() - started) / 1000} s; tracks ${plan.tracks.size}, " +
                    "clips ${plan.tracks.sumOf { it.size }}, texts ${plan.texts.size}, not drawn ${plan.notDrawn.size}"
            } catch (e: Exception) {
                Log.e(TAG, "render failed", e)
                "failed: ${e.javaClass.simpleName}: ${e.message}"
            }
            Log.i(TAG, message)
            status.text = message
        }
    }

    /** Fixed local input and output only. No gallery access, network, or server calls. */
    private fun runPreviewClipFixture(dir: File, status: TextView) {
        val source = File(dir, "preview-source.mp4")
        val output = File(dir, "preview-piece.mp4")
        scope.launch {
            var success = false
            try {
                check(source.isFile) { "missing preview-source.mp4" }
                output.delete()
                cutPreviewPiece(this@RenderActivity, Uri.fromFile(source), 733, 1733, output)
                check(output.isFile && output.length() > 0) { "no preview piece" }
                success = true
                status.text = "Preview fixture ready"
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "preview fixture failed", e)
                status.text = "Preview fixture failed: ${e.javaClass.simpleName}"
            } finally {
                if (!success) output.delete()
            }
        }
    }

    /**
     * The looks model on `looks.onnx` and `pixels.f32` (frames as the model takes them, written
     * by `copycut_analyzer.phone_looks fixture`) into `phone.f32`, for its `check` command.
     */
    private fun runLooksFixture(dir: File, status: TextView) {
        scope.launch {
            val message = try {
                withContext(Dispatchers.Default) {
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
                    "looks: $count frames, model loaded in $loadMs ms, ${runMs / maxOf(1, count)} ms a frame"
                }
            } catch (e: Exception) {
                Log.e(TAG, "looks fixture failed", e)
                "looks fixture failed: ${e.javaClass.simpleName}"
            }
            Log.i(TAG, message)
            status.text = message
        }
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "CopyCutRender"
    }
}
