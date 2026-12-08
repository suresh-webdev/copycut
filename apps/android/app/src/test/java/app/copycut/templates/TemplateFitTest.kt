package app.copycut.templates

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test

class TemplateFitTest {
    @Test
    fun readsTheScoreAndTheShotsToFilm() {
        val fit = parseFit(
            "travel_v6",
            JSONObject(
                """{"ok": false, "percent": 73, "needPercent": 80, "suitable": 33, "shots": 45,
                    "missing": [{"atMs": 4867, "lengthMs": 400, "text": "a wide shot with a zoom"}]}""",
            ),
        )
        assertEquals(73, fit.percent)
        assertEquals(80, fit.needPercent)
        assertEquals(listOf(MissingShot(4867, 400, "a wide shot with a zoom")), fit.missing)
    }

    @Test
    fun aReportWithoutShotsHasAnEmptyList() {
        val fit = parseFit("t", JSONObject("""{"percent": 50, "needPercent": 80, "suitable": 1, "shots": 2}"""))
        assertEquals(emptyList<MissingShot>(), fit.missing)
    }
}
