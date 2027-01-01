package app.copycut.analysis

import android.content.Context
import android.graphics.Bitmap
import android.net.Uri
import android.util.Log
import app.copycut.render.Rect
import app.copycut.render.frameUs
import app.copycut.render.matteFrameName
import app.copycut.render.msToFrame
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.json.JSONObject

/**
 * The template's cut-outs, made on this phone from the user's own videos (ADR 0009): for each
 * cut-out whose shot has footage, the subject standing where the template's subject stood
 * (`cutout.subjectBox`) is followed through the same stretch of the same video and written as
 * matte frames in the app's private storage (`mattes/<project>/<layer>/`, grey pictures, no
 * copy of the video). A cut-out the phone cannot make is left out, as the renderer leaves an
 * empty one out: no box in the template, a turned source, a moment before the video starts, or
 * no clear subject there (the model's answer is faint, or the subject is lost on the way). It
 * does not look for the subject elsewhere in the picture: that needs a detector.
 */
class CutoutMaker(private val context: Context) {
    private val models = File(context.filesDir, "models/cutouts")

    /** False when this build carries no cut-out model. */
    val available: Boolean by lazy { PARTS.all { File(models, it).isFile } || context.assets.list("models/cutouts").orEmpty().toList().containsAll(PARTS) }

    /** Fills what it can in [project]; returns how many cut-outs it made, of how many the template has. */
    fun fill(project: JSONObject, onFrame: (Int, Int, Int, Int) -> Unit = { _, _, _, _ -> }, onProgress: (Int, Int) -> Unit): Pair<Int, Int> {
        val layers = project.getJSONArray("layers").let { l -> (0 until l.length()).map(l::getJSONObject) }
        val cuts = layers.filter { it.has("cutout") && it.getJSONObject("slot").optJSONObject("source") == null }
        if (cuts.isEmpty() || !available) return 0 to cuts.size
        models.mkdirs()
        for (part in PARTS) {
            val file = File(models, part)
            if (file.isFile) continue
            val tmp = File(file.path + ".tmp")
            context.assets.open("models/cutouts/$part").use { input -> tmp.outputStream().use(input::copyTo) }
            check(tmp.renameTo(file)) { "cannot keep the model" }
        }
        var made = 0
        Cutouts(models).use { model ->
            cuts.forEachIndexed { i, cut ->
                onProgress(i, cuts.size)
                val done = runCatching { one(project, layers, cut, model) { done, count -> onFrame(i, cuts.size, done, count) } }
                done.exceptionOrNull()?.let { Log.e("CopyCutMake", "cut-out failed: ${it.javaClass.simpleName}") }
                if (done.getOrDefault(false)) made++
            }
        }
        return made to cuts.size
    }

    private fun rect(o: JSONObject) = Rect(o.getDouble("x"), o.getDouble("y"), o.getDouble("w"), o.getDouble("h"))

    private fun one(project: JSONObject, layers: List<JSONObject>, cut: JSONObject, model: Cutouts, onFrame: (Int, Int) -> Unit): Boolean {
        val meta = project.getJSONObject("meta")
        val fps = meta.getInt("fps")
        val wanted = cut.getJSONObject("cutout")
        val onScreen = wanted.optJSONObject("subjectBox")?.let(::rect) ?: return false
        val geometry = cut.getJSONObject("geometry")
        if (geometry.optInt("sourceTurn", 0) != 0) return false
        val shot = layers.firstOrNull { !it.has("cutout") && it.optJSONObject("slot")?.optString("slotId") == wanted.optString("continues") } ?: return false
        val footage = shot.getJSONObject("slot").optJSONObject("source") ?: return false
        val assets = project.getJSONArray("assets")
        val asset = (0 until assets.length()).map(assets::getJSONObject).first { it.getString("id") == footage.getString("assetId") }
        // the same video at the same moment as its shot: the cut-out never comes from another clip
        val inMs = footage.getLong("inMs") + cut.getLong("startMs") - shot.getLong("startMs")
        val length = cut.getLong("endMs") - cut.getLong("startMs")
        if (inMs < 0 || inMs + length > asset.getLong("durationMs")) return false
        val crop = footage.optJSONObject("crop")?.let(::rect) ?: Rect(0.0, 0.0, 1.0, 1.0)
        val box = subjectBoxInSource(
            onScreen, rect(geometry.getJSONArray("keyframes").getJSONObject(0)), crop,
            meta.getInt("width"), meta.getInt("height"), asset.getInt("width"), asset.getInt("height"),
        ) ?: return false
        val first = msToFrame(inMs, fps)
        val count = maxOf(1, msToFrame(cut.getLong("endMs"), fps) - msToFrame(cut.getLong("startMs"), fps)).toInt()
        // a new folder for every making: an earlier project (the editor's Undo) keeps the mattes it names
        val made = System.currentTimeMillis()
        val uri = "mattes/${project.getString("id")}/${cut.getString("id")}-$made"
        val dir = File(context.filesDir, uri)
        val (w, h) = FrameReader(context, Uri.parse(asset.getString("uri")), frameUs(first, fps)).use { reader ->
            val (w, h) = cutoutFrameSize(reader.width, reader.height)
            val input = ByteBuffer.allocateDirect(4 * 3 * CUTOUT_SIDE * CUTOUT_SIDE).order(ByteOrder.nativeOrder()).asFloatBuffer()
            // the frame on screen at each of the cut-out's Reel frames: the last one started by then
            val began = System.currentTimeMillis()
            // is a clear subject where the template's stood? A look at other places was tried
            // (2026-12-27: the same box on a grid, then closer boxes) and taken out: the model's
            // sureness did not tell a real subject (0.64) from a place with none (0.79). That needs a detector.
            val opening = reader.before(frameUs(first, fps) + 1, w, h) ?: return false
            cutoutInput(opening, w, h, input)
            val there = model.answers(input, listOf(box))[0]
            if (maskSure(there) < MATTE_SURE || maskShare(there) !in MATTE_LEAST..MATTE_MOST) {
                Log.i("CopyCutMake", "cut-out: nothing clear at the template's place (%.3f)".format(maskSure(there)))
                return false
            }
            var held: ByteArray? = opening
            var reading = 0L
            val frames = sequence {
                for (i in 0 until count) {
                    val from = System.currentTimeMillis()
                    val rgb = held ?: reader.before(frameUs(first + i, fps) + 1, w, h) ?: break
                    held = null
                    cutoutInput(rgb, w, h, input)
                    reading += System.currentTimeMillis() - from
                    yield(input)
                    // the first frame is given twice: the model's answer to the box alone is faint at the
                    // edges; followed onto the same picture it is sure (0.81 → 0.96 of the subject on a test shot)
                    if (i == 0) yield(input.apply { rewind() })
                    onFrame(i + 1, count)
                }
            }
            val answers = model.follow(frames, box)
            // whether a clear subject stands in the box is read off the answer to the box itself:
            // followed onto the picture again the model is sure of whatever it first took (0.54 → 0.85 for a box with no person in it)
            val sure = answers.firstOrNull()?.let(::maskSure) ?: 0.0
            val masks = answers.drop(1)
            val shares = masks.map(::maskShare)
            // numbers only: how long, and how much of the picture the subject fills
            Log.i(
                "CopyCutMake",
                "cut-out: ${masks.size} of $count frames, ${System.currentTimeMillis() - began} ms ($reading reading), " +
                    "subject share first %.4f least %.4f most %.4f".format(shares.firstOrNull() ?: 0.0, shares.minOrNull() ?: 0.0, shares.maxOrNull() ?: 0.0),
            )
            Log.i("CopyCutMake", "cut-out: sure of the boxed subject %.3f".format(sure))
            if (masks.size < count || shares.isEmpty() || shares[0] !in MATTE_LEAST..MATTE_MOST || shares.any { it < MATTE_LEAST / 2 } || sure < MATTE_SURE) return false
            dir.deleteRecursively()
            dir.mkdirs()
            masks.forEachIndexed { i, mask -> writeGrey(matteOf(cleanMask(mask), w, h), w, h, File(dir, matteFrameName(i))) }
            w to h
        }
        val id = "matte_${cut.getString("id")}_$made"
        assets.put(
            JSONObject().put("id", id).put("kind", "video").put("alpha", true).put("uri", uri).put("durationMs", length)
                .put("width", w).put("height", h).put("fps", fps)
                .put("matteFrames", JSONObject().put("count", count).put("fps", fps))
                .put("derivedFrom", JSONObject().put("assetId", asset.getString("id")).put("offsetMs", inMs)),
        )
        val source = JSONObject().put("assetId", id).put("inMs", 0).put("outMs", length)
        footage.optJSONObject("crop")?.let { source.put("crop", JSONObject(it.toString())) }
        cut.getJSONObject("slot").put("source", source)
        return true
    }

    private fun writeGrey(grey: ByteArray, w: Int, h: Int, file: File) {
        val pixels = IntArray(w * h) { (grey[it].toInt() and 0xFF) * 0x010101 or (0xFF shl 24) }
        val bitmap = Bitmap.createBitmap(pixels, w, h, Bitmap.Config.ARGB_8888)
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        bitmap.recycle()
    }

    private companion object {
        val PARTS = listOf("enc.onnx", "first.onnx", "track.onnx")
    }
}
