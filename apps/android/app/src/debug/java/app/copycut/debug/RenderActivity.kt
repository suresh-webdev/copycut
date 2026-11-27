package app.copycut.debug

import android.app.Activity
import android.os.Bundle
import android.util.Log
import android.widget.TextView
import app.copycut.render.FrameRenderer
import app.copycut.render.planFor
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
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
        scope.launch {
            val started = System.currentTimeMillis()
            val message = try {
                val plan = planFor(JSONObject(File(dir, "project.json").readText()))
                FrameRenderer(assets).render(plan, dir, File(dir, "out.mp4"))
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

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "CopyCutRender"
    }
}
