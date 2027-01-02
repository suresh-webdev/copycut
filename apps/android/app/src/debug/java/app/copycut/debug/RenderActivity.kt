package app.copycut.debug

import android.app.Activity
import android.os.Bundle
import android.net.Uri
import android.util.Log
import android.widget.TextView
import app.copycut.media.cutPreviewPiece
import app.copycut.render.FrameRenderer
import app.copycut.render.planFor
import java.io.File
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
        if (intent.getBooleanExtra("excerptFixture", false)) {
            scope.launch {
                try {
                    val input = Uri.fromFile(File(dir, "excerpt.wav"))
                    val part = app.copycut.templates.Excerpt(input.toString(), 32000, 2000)
                    app.copycut.templates.withAudio(applicationContext, Uri.parse(part.reference()), 30000) {
                        File(it.path!!).copyTo(File(dir, "excerpt.m4a"), overwrite = true)
                    }
                    Log.i(TAG, "excerpt ready")
                } catch (e: Exception) {
                    Log.e(TAG, "excerpt failed", e)
                }
            }
            return
        }
        if (intent.getBooleanExtra("previewClipFixture", false)) {
            runPreviewClipFixture(dir, status)
            return
        }
        if (intent.getBooleanExtra("looksFixture", false) || intent.getBooleanExtra("looksClips", false)) {
            val clips = intent.getBooleanExtra("looksClips", false)
            runCheck(status, "looks") { if (clips) looksOfClips(applicationContext, dir) else looksOfPixels(dir) }
            return
        }
        if (intent.getBooleanExtra("cutoutsFixture", false)) {
            runCheck(status, "cut-outs") { cutoutsOfPixels(dir) }
            return
        }
        scope.launch {
            val started = System.currentTimeMillis()
            val message = try {
                val plan = planFor(JSONObject(File(dir, "project.json").readText()))
                FrameRenderer(applicationContext, compatible = intent.getBooleanExtra("compatible", false)).render(plan, dir, File(dir, "out.mp4"))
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

    private fun runCheck(status: TextView, name: String, check: () -> String) {
        scope.launch {
            val message = try {
                withContext(Dispatchers.Default) { check() }
            } catch (e: Exception) {
                Log.e(TAG, "$name check failed", e)
                "$name check failed: ${e.javaClass.simpleName}"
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
