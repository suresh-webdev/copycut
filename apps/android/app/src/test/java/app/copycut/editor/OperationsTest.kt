package app.copycut.editor

import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/** The phone's operations against the Python's answers (`tools/operations_fixture.py` writes the cases). */
class OperationsTest {
    private val fixture = JSONObject(File("src/test/resources/operations.json").readText())
    private val project = fixture.getJSONObject("project")

    /** One spelling for equal JSON: keys sorted, every number a double. */
    private fun plain(v: Any?): Any? = when (v) {
        is JSONObject -> v.keys().asSequence().sorted().associateWith { plain(v.get(it)) }.toSortedMap()
        is JSONArray -> (0 until v.length()).map { plain(v.get(it)) }
        is Number -> v.toDouble()
        JSONObject.NULL -> null
        else -> v
    }

    private fun run(ops: JSONArray): JSONObject =
        (0 until ops.length()).map(ops::getJSONObject).fold(project) { doc, op -> applyOperation(doc, op) }

    @Test
    fun everyCaseEndsAsThePythonDoes() {
        val cases = fixture.getJSONArray("cases")
        val before = project.toString()
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            val ops = case.getJSONArray("ops")
            val name = "case $i: ${ops.getJSONObject(ops.length() - 1).optString("op")}"
            if (case.has("error")) {
                val code = assertThrows(name, OperationError::class.java) { run(ops) }.code
                // the Python's validator names its own codes for a video that is unknown or too short
                val expected = when (val e = case.getString("error")) {
                    "INVALID:CONTINUITY" -> "OUT_OF_RANGE"
                    "INVALID:UNKNOWN_ASSET" -> "UNKNOWN_ASSET"
                    else -> e
                }
                assertEquals(name, expected, code)
                continue
            }
            val expected = case.getJSONObject("result")
            // the "enlarged too far" note is worked out by the server only (not on the phone yet)
            val warnings = expected.getJSONArray("warnings")
            expected.put("warnings", JSONArray((0 until warnings.length()).map(warnings::getJSONObject).filter { it.getString("code") != "UPSCALE" }))
            assertEquals(name, plain(expected), plain(run(ops)))
        }
        assertEquals("the project given is never changed", before, project.toString())
    }

    private fun fade(layer: String) = JSONObject().put("op", "set_transition").put("layerId", layer)
        .put("transition", JSONObject().put("type", "fade").put("durationMs", 300))

    @Test
    fun aFadeNeverReplacesTheTemplatesOwnOpacity() {
        assertEquals("TEMPLATE_EDIT", assertThrows(OperationError::class.java) { applyOperation(project, fade("c")) }.code)
    }

    @Test
    fun toolsNotOnThePhoneSaySo() {
        val op = JSONObject().put("op", "snap_to_beat").put("layerId", "a")
        assertEquals("NOT_ON_PHONE", assertThrows(OperationError::class.java) { applyOperation(project, op) }.code)
    }

    @Test
    fun templatesAreNotEdited() {
        val template = JSONObject(project.toString()).put("kind", "template")
        assertEquals("NOT_A_PROJECT", assertThrows(OperationError::class.java) { applyOperation(template, fade("a")) }.code)
    }

    /** Sliding a shot whose cut-out was made on the phone: the cut-out cannot follow (its mattes are for one moment) and is left out. */
    @Test
    fun aPhoneMadeCutoutIsLeftOutWhenItsShotMoves() {
        val doc = JSONObject(project.toString())
        doc.getJSONArray("assets").put(
            JSONObject().put("id", "matte_x").put("kind", "video").put("alpha", true).put("uri", "mattes/p/x").put("durationMs", 500)
                .put("matteFrames", JSONObject().put("count", 15).put("fps", 30)).put("derivedFrom", JSONObject().put("assetId", "clip_1").put("offsetMs", 500)),
        )
        val shot = doc.getJSONArray("layers").getJSONObject(0)
        val cut = JSONObject(shot.toString()).put("id", "x").put("endMs", 500).put("cutout", JSONObject().put("subject", "person").put("continues", "a"))
        cut.put("slot", JSONObject().put("slotId", "x").put("source", JSONObject().put("assetId", "matte_x").put("inMs", 0).put("outMs", 500)))
        doc.getJSONArray("layers").put(cut)
        val out = applyOperation(doc, JSONObject().put("op", "slide_interval").put("layerId", "a").put("deltaMs", 400))
        val layers = out.getJSONArray("layers")
        assertEquals(900, layers.getJSONObject(0).getJSONObject("slot").getJSONObject("source").getLong("inMs"))
        assertEquals(true, layers.getJSONObject(layers.length() - 1).getJSONObject("slot").isNull("source"))
    }
}
