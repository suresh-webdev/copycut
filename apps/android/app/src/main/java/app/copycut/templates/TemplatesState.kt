package app.copycut.templates

data class TemplateItem(
    val id: String, val durationMs: Long, val width: Int, val height: Int, val slots: Int,
    val style: String = "", // the template's style family, its name on screen
    val cutouts: Int = 0,
    val fps: Int = 30,
    val frames: List<FloatArray> = emptyList(), // x, y, w, h of the frames on screen at its busiest moment
)

/** A Reel made and saved on this phone: where it is, and how many of the template's shots got a clip. */
data class Made(val uri: String, val templateId: String, val shots: Int, val filled: Int, val judged: Int = 0, val suitable: Int = 0, val percent: Int? = null, val id: String = "")

/** The videos suit too few of the template's shots (under [START_SHARE]): the score, and the choice to make it anyway. */
data class LowMatch(val templateId: String, val percent: Int, val judged: Int, val suitable: Int)

data class TemplatesState(
    val mac: Boolean = false,
    val cinematic: Boolean = false,
    val selection: List<String> = emptyList(),
    val indexCount: Int = 0,
    val indexing: Boolean = false,
    val indexStatus: String? = null,
    val templates: List<TemplateItem> = emptyList(),
    val offerPack: Boolean = false,
    val loading: Boolean = true,
    val making: String? = null, // template id being made
    val work: WorkProgress? = null,
    val progress: String? = null, // what the phone is doing meanwhile
    val chosen: TemplateItem? = null, // the template a new Reel is being made from
    val selecting: Boolean = false, // auto-select is looking through the gallery
    val error: String? = null,
    val fit: TemplateFit? = null, // the last template the videos did not fit well enough
    val made: Made? = null, // the last Reel made on this phone
    val music: String? = null, // the user's own music file (or a video with the song) instead of the template's
    val low: LowMatch? = null, // the videos do not look like the template's: no Reel was made
    val note: String? = null, // said beside a made Reel (videos that were left out)
    val silent: Boolean = false, // the user took the music off
)

internal fun TemplatesState.forStyle(template: TemplateItem?) = copy(
    mac = false, cinematic = false, chosen = template, selection = emptyList(), music = null, silent = false,
    low = null, fit = null, made = null, error = null, note = null,
)
