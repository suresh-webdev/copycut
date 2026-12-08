package app.copycut.templates

import org.json.JSONObject

/** A shot the user's videos could not fill well: when it plays in the template and what it shows. */
data class MissingShot(val atMs: Long, val lengthMs: Long, val text: String)

/** How well the user's videos fit a template; the server makes no Reel below [needPercent]. */
data class TemplateFit(
    val templateId: String,
    val percent: Int,
    val needPercent: Int,
    val suitable: Int,
    val shots: Int,
    val missing: List<MissingShot>,
)

fun parseFit(templateId: String, o: JSONObject): TemplateFit {
    val list = o.optJSONArray("missing")
    val missing = (0 until (list?.length() ?: 0)).map { i ->
        val m = list!!.getJSONObject(i)
        MissingShot(m.getLong("atMs"), m.getLong("lengthMs"), m.getString("text"))
    }
    return TemplateFit(
        templateId, o.getInt("percent"), o.getInt("needPercent"), o.getInt("suitable"), o.getInt("shots"), missing,
    )
}
