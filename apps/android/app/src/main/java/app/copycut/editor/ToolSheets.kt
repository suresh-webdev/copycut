package app.copycut.editor

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.systemGestureExclusion
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import app.copycut.data.ClipItem
import app.copycut.data.FootageItem
import app.copycut.ui.Brand
import app.copycut.ui.GradientButton
import app.copycut.ui.Icons
import app.copycut.ui.Pill
import app.copycut.ui.SoftButton
import app.copycut.ui.VideoThumb
import androidx.compose.material3.Icon
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import app.copycut.data.Ops
import app.copycut.data.ProjectView
import app.copycut.data.TextItem
import app.copycut.data.maxTextSize
import app.copycut.data.snapToFrame
import app.copycut.data.snapToStep
import app.copycut.data.zoomCrop
import java.util.Locale
import kotlin.math.roundToInt
import kotlin.math.roundToLong
import org.json.JSONObject

private const val MAX_TEXT = 500
private val Swatches = listOf("#FFFFFF", "#F4E9D0", "#FFD27A", "#FF8A7A", "#8FD3FF", "#111111")

private fun seconds(ms: Long): String = String.format(Locale.US, "%.2f s", ms / 1000.0)

/**
 * One bottom sheet per tool. Each builds a single operation and hands it to `onApply`.
 * Sheets open at full height: opened half-way, a tall one left its last button under the gesture bar.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ToolSheet(
    tool: Tool,
    view: ProjectView,
    selection: Selection?,
    onApply: (JSONObject) -> Unit,
    onDismiss: () -> Unit,
) {
    val text = (selection as? Selection.Text)?.let { s -> view.texts.firstOrNull { it.id == s.id } }
    val clip = (selection as? Selection.Clip)?.let { s -> view.clips.firstOrNull { it.id == s.id } }
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = Brand.Surface, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 20.dp)) {
            when {
                tool == Tool.EditText && text != null -> EditTextTool(text, onApply)
                tool == Tool.TextStyle && text != null -> TextStyleTool(text, view, onApply)
                tool == Tool.Replace && clip != null -> ReplaceTool(clip, view, onApply)
                tool == Tool.Timing && clip != null -> TimingTool(clip, view, onApply)
                tool == Tool.Reframe && clip != null -> ReframeTool(clip, onApply)
                tool == Tool.Transition && clip != null -> TransitionTool(clip, view.fps, onApply)
                tool == Tool.Remove && clip != null -> RemoveTool(clip, onApply, onDismiss)
                tool == Tool.Beat && clip != null -> BeatTool(clip, onApply)
                tool == Tool.Swap && clip != null -> SwapTool(clip, view, onApply)
                tool == Tool.Colour && clip != null -> ColourTool(clip.id, clip.colorStrength, onApply)
                tool == Tool.ColourAll -> ColourTool(
                    Ops.ALL_CLIPS,
                    view.clips.maxOfOrNull { it.colorStrength } ?: 0.0,
                    onApply,
                )
                tool == Tool.Section -> SectionTool(view, onApply)
                tool == Tool.AddClip -> AddClipTool(view, onApply)
            }
        }
    }
}

/** The videos of this Reel as small pictures; the chosen one shows the moment the slider is at. */
@Composable
private fun FootagePicker(footage: List<FootageItem>, chosen: FootageItem, atMs: Long, onChoose: (FootageItem) -> Unit) {
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        footage.forEachIndexed { i, item ->
            val shape = RoundedCornerShape(12.dp)
            Box(
                Modifier.size(84.dp, 112.dp).clip(shape).background(Brand.SurfaceHigh)
                    .border(2.dp, if (item == chosen) Brand.Primary else Color.Transparent, shape).clickable { onChoose(item) },
                contentAlignment = Alignment.Center,
            ) {
                // half-second steps: dragging the slider must not queue a decode for every pixel moved
                if (item.uri != null) VideoThumb(item.uri, Modifier.fillMaxSize(), atMs = if (item == chosen) atMs / 500 * 500 else 1000, side = 240)
                else Text("Video ${i + 1}", fontSize = 12.sp)
                if (item.durationMs > 0) Pill(seconds(item.durationMs), Modifier.align(Alignment.BottomStart).padding(4.dp))
            }
        }
    }
}

/** Music of the whole Reel: the template's own, a file of the user's, or none. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MusicSheet(current: String, templateMusic: Boolean, onTemplate: () -> Unit, onPick: () -> Unit, onNone: () -> Unit, onDismiss: () -> Unit) {
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = Brand.Surface, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 20.dp)) {
            Heading("Music", "The sound under the whole Reel.")
            @Composable
            fun choice(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, hint: String, on: Boolean, onClick: () -> Unit) {
                val shape = RoundedCornerShape(14.dp)
                Row(
                    Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(shape).background(Brand.SurfaceHigh)
                        .border(2.dp, if (on) Brand.Primary else Color.Transparent, shape).clickable(onClick = onClick).padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(icon, null, Modifier.size(22.dp), tint = Brand.Primary)
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(title, fontWeight = FontWeight.Medium, fontSize = 15.sp)
                        Text(hint, color = Brand.Muted, fontSize = 12.sp)
                    }
                    if (on) Icon(Icons.Check, "Chosen", Modifier.size(20.dp), tint = Brand.Ok)
                }
            }
            if (templateMusic) choice(Icons.Sparkle, "The style's own music", "The sound this style was cut to", current == "template", onTemplate)
            choice(Icons.Music, "Your own music", "An M4A file, or a video that has the song", current == "yours", onPick)
            choice(Icons.Close, "No music", "A silent Reel", current == "none", onNone)
        }
    }
}

@Composable
private fun Heading(title: String, hint: String? = null) {
    Text(title, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
    if (hint != null) Text(hint, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)
    Spacer(Modifier.height(12.dp))
}

@Composable
private fun ApplyButton(label: String = "Apply", enabled: Boolean = true, onClick: () -> Unit) {
    Spacer(Modifier.height(16.dp))
    GradientButton(label, onClick, enabled = enabled)
}

@Composable
private fun LabeledSlider(
    label: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    onChange: (Float) -> Unit,
) {
    Text(label, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
    // sliders run edge to edge: without this, dragging a thumb at either end is taken by the
    // system back gesture and closes the sheet
    Slider(value = value, onValueChange = onChange, valueRange = range, modifier = Modifier.systemGestureExclusion())
}

@Composable
private fun EditTextTool(text: TextItem, onApply: (JSONObject) -> Unit) {
    var value by remember { mutableStateOf(text.text) }
    Heading("Edit text")
    OutlinedTextField(
        value = value,
        onValueChange = { if (it.length <= MAX_TEXT) value = it },
        singleLine = true,
        enabled = text.editable,
        modifier = Modifier.fillMaxWidth(),
    )
    if (!text.editable) Text("This text is locked by the template.", fontSize = 13.sp)
    ApplyButton(enabled = text.editable && value != text.text) { onApply(Ops.editText(text.id, value)) }
}

@Composable
private fun TextStyleTool(text: TextItem, view: ProjectView, onApply: (JSONObject) -> Unit) {
    var size by remember { mutableFloatStateOf(text.sizeRel.toFloat()) }
    var spacing by remember { mutableFloatStateOf(text.letterSpacing.toFloat()) }
    var color by remember { mutableStateOf(text.color.uppercase(Locale.US)) }
    Heading("Text style")
    // the largest size that keeps this text inside the frame at the chosen spacing (UI guard only)
    val largest = maxTextSize(text, spacing.toDouble(), view.width, view.height).toFloat()
        .coerceAtLeast(MIN_TEXT_SIZE + 0.001f)
    val shownSize = size.coerceAtMost(largest)
    var sized by remember { mutableStateOf(false) }
    LabeledSlider("Size", shownSize, MIN_TEXT_SIZE..largest) { size = it; sized = true }
    LabeledSlider("Letter spacing", spacing, 0f..0.6f) { spacing = it }
    Text("Colour", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
    Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        for (hex in Swatches) {
            val ring = if (hex == color) MaterialTheme.colorScheme.primary else Color(0xFF3A4050)
            Box(
                Modifier.size(36.dp).clip(CircleShape)
                    .background(Color(android.graphics.Color.parseColor(hex)))
                    .border(3.dp, ring, CircleShape).clickable { color = hex },
            )
        }
    }
    ApplyButton(enabled = text.editable) {
        // three decimals are plenty and keep the project JSON readable
        val round = { v: Float -> (v * 1000).roundToInt() / 1000.0 }
        // size rounds down so it never ends up past the limit
        // a size the user did not touch stays the template's own, even past the guard: a colour change must not shrink a title
        onApply(Ops.textStyle(text.id, if (sized) (shownSize * 1000).toInt() / 1000.0 else text.sizeRel, color, round(spacing)))
    }
}

@Composable
private fun ReplaceTool(clip: ClipItem, view: ProjectView, onApply: (JSONObject) -> Unit) {
    if (view.footage.isEmpty()) {
        Heading("Replace footage", "This project has no footage to choose from yet.")
        return
    }
    var chosen by remember { mutableStateOf(view.footage.firstOrNull { it.id == clip.assetId } ?: view.footage.first()) }
    val latest = (chosen.durationMs - clip.lengthMs).coerceAtLeast(0)
    var start by remember(chosen) { mutableFloatStateOf((clip.inMs ?: 0).coerceAtMost(latest).toFloat()) }
    Heading("Replace footage", "The shot keeps its length (${seconds(clip.lengthMs)}). Pick a video and where it starts.")
    FootagePicker(view.footage, chosen, start.roundToLong()) { chosen = it }
    Spacer(Modifier.height(12.dp))
    LabeledSlider("Starts at ${seconds(start.roundToLong())}", start, 0f..latest.toFloat().coerceAtLeast(1f)) { start = it }
    ApplyButton("Use this footage") {
        onApply(Ops.replace(clip.id, chosen.id, snapToFrame(start.toDouble(), view.fps).coerceAtMost(latest)))
    }
}

@Composable
private fun TimingTool(clip: ClipItem, view: ProjectView, onApply: (JSONObject) -> Unit) {
    Heading(
        "Timing",
        "Uses an earlier or later moment of the same footage. Now starts at ${seconds(clip.inMs ?: 0)}.",
    )
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((label, delta) in listOf("−1 s" to -1000L, "−0.2 s" to -200L, "+0.2 s" to 200L, "+1 s" to 1000L)) {
            SoftButton(label, { onApply(Ops.slide(clip.id, delta)) }, Modifier.weight(1f), enabled = view.canSlide(clip, delta))
        }
    }
}

@Composable
private fun ReframeTool(clip: ClipItem, onApply: (JSONObject) -> Unit) {
    var zoom by remember { mutableFloatStateOf(1f) }
    var x by remember { mutableFloatStateOf(0.5f) }
    var y by remember { mutableFloatStateOf(0.5f) }
    Heading("Reframe", "Zoom into the footage and choose what stays in view.")
    LabeledSlider(String.format(Locale.US, "Zoom %.1f×", zoom), zoom, 1f..3f) { zoom = it }
    LabeledSlider("Left ↔ right", x, 0f..1f) { x = it }
    LabeledSlider("Up ↔ down", y, 0f..1f) { y = it }
    ApplyButton(enabled = zoom > 1.01f) {
        onApply(Ops.crop(clip.id, zoomCrop(clip.crop, zoom.toDouble(), x.toDouble(), y.toDouble())))
    }
    Spacer(Modifier.height(8.dp))
    SoftButton("Show the whole frame", { onApply(Ops.crop(clip.id, null)) }, Modifier.fillMaxWidth())
}

@Composable
private fun TransitionTool(clip: ClipItem, fps: Int, onApply: (JSONObject) -> Unit) {
    var fade by remember { mutableStateOf(clip.fadeInMs > 0) }
    var duration by remember { mutableLongStateOf(if (clip.fadeInMs > 0) clip.fadeInMs.toLong() else 200L) }
    Heading("Transition", "How this clip comes in.")
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        FilterChip(selected = !fade, onClick = { fade = false }, label = { Text("Cut") })
        FilterChip(selected = fade, onClick = { fade = true }, label = { Text("Fade") })
    }
    if (fade) {
        Spacer(Modifier.height(8.dp))
        val longest = clip.lengthMs.coerceIn(FADE_STEP_MS.toLong(), snapToFrame(MAX_FADE_MS, fps))
        val shown = duration.coerceAtMost(longest)
        LabeledSlider("Fade length $shown ms", shown.toFloat(), FADE_STEP_MS.toFloat()..longest.toFloat().coerceAtLeast(101f)) {
            duration = snapToStep(it.toDouble(), FADE_STEP_MS, fps).coerceAtMost(longest)
        }
    }
    ApplyButton { onApply(Ops.transitionIn(clip.id, if (fade) duration.coerceAtMost(clip.lengthMs).toInt() else 0)) }
}

@Composable
private fun RemoveTool(clip: ClipItem, onApply: (JSONObject) -> Unit, onDismiss: () -> Unit) {
    Heading(
        "Remove this clip?",
        "It leaves a gap of ${seconds(clip.lengthMs)}. Any cut-out that belongs to it goes too. You can undo this.",
    )
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        SoftButton("Keep", onDismiss, Modifier.weight(1f))
        SoftButton("Remove", { onApply(Ops.remove(clip.id)) }, Modifier.weight(1f), icon = Icons.Delete)
    }
}

@Composable
private fun BeatTool(clip: ClipItem, onApply: (JSONObject) -> Unit) {
    Heading(
        "Cut on the beat",
        "Moves the cut at the end of this clip to the nearest beat of the music. The next clip " +
            "starts there; both keep the same footage.",
    )
    ApplyButton("Snap to beat") { onApply(Ops.snapToBeat(clip.id)) }
}

@Composable
private fun SwapTool(clip: ClipItem, view: ProjectView, onApply: (JSONObject) -> Unit) {
    // only clips with their own footage; cut-outs follow their clip
    val clips = view.clips.filter { !it.isCutout }
    val index = clips.indexOfFirst { it.id == clip.id }
    val previous = clips.getOrNull(index - 1)
    val next = clips.getOrNull(index + 1)
    Heading("Swap footage", "Exchange footage with a neighbouring clip. Timing and layout stay the same.")
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        // the list is the footage in its new order: the other clip's footage comes first
        SoftButton("◀ With previous", { previous?.let { onApply(Ops.reorder(listOf(clip.id, it.id))) } }, Modifier.weight(1f), enabled = previous != null)
        SoftButton("With next ▶", { next?.let { onApply(Ops.reorder(listOf(it.id, clip.id))) } }, Modifier.weight(1f), enabled = next != null)
    }
}

@Composable
private fun ColourTool(layerId: String, current: Double, onApply: (JSONObject) -> Unit) {
    var strength by remember { mutableFloatStateOf(current.toFloat()) }
    val all = layerId == Ops.ALL_CLIPS
    Heading(
        if (all) "Colour look (all clips)" else "Colour look",
        "A subtle cinematic grade: a little more contrast, softer colour, a touch of warmth. 0 turns it off.",
    )
    LabeledSlider("Strength ${(strength * 100).roundToInt()} %", strength, 0f..1f) { strength = it }
    ApplyButton { onApply(Ops.colorStrength(layerId, (strength * 100).roundToInt() / 100.0)) }
}

@Composable
private fun SectionTool(view: ProjectView, onApply: (JSONObject) -> Unit) {
    if (view.sections.isEmpty()) {
        Heading("Use one section", "This template has no named sections.")
        return
    }
    var chosen by remember { mutableStateOf(view.sections.first()) }
    Heading(
        "Use one section",
        "Keeps only this part of the template as a shorter video, with the music from the " +
            "same moment. You can undo this.",
    )
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (name in view.sections) {
            FilterChip(selected = name == chosen, onClick = { chosen = name }, label = { Text(name.replace('_', ' ')) })
        }
    }
    ApplyButton("Keep only this section") { onApply(Ops.useSection(chosen)) }
}

@Composable
private fun AddClipTool(view: ProjectView, onApply: (JSONObject) -> Unit) {
    if (view.footage.isEmpty()) {
        Heading("Add a clip", "This project has no footage to choose from yet.")
        return
    }
    var chosen by remember { mutableStateOf(view.footage.first()) }
    val longest = chosen.durationMs.coerceIn(1, MAX_ADD_MS).toFloat()
    var length by remember(chosen) { mutableFloatStateOf(longest.coerceAtMost(2000f)) }
    val latest = (chosen.durationMs - length.roundToLong()).coerceAtLeast(0)
    var start by remember(chosen) { mutableFloatStateOf(0f) }
    Heading("Add a clip", "Adds full-frame footage after the end of the video, which gets longer.")
    FootagePicker(view.footage, chosen, start.roundToLong()) { chosen = it }
    Spacer(Modifier.height(12.dp))
    LabeledSlider("Length ${seconds(length.roundToLong())}", length, FRAME_MS..longest.coerceAtLeast(FRAME_MS + 1)) {
        length = it
    }
    LabeledSlider(
        "Starts at ${seconds(start.roundToLong().coerceAtMost(latest))}",
        start.coerceAtMost(latest.toFloat()),
        0f..latest.toFloat().coerceAtLeast(1f),
    ) { start = it }
    ApplyButton("Add clip") {
        // both ends on whole frames keep the new cut frame-exact
        val inMs = snapToFrame(start.toDouble().coerceAtMost(latest.toDouble()), view.fps)
        val outMs = snapToFrame(inMs + length.toDouble(), view.fps)
        onApply(Ops.addClip(chosen.id, inMs, outMs))
    }
}

private const val MAX_ADD_MS = 10_000L // slider range only; the server checks the footage
private const val FRAME_MS = 1000f / 30f
private const val MIN_TEXT_SIZE = 0.01f
private const val FADE_STEP_MS = 100 // fade lengths people can tell apart
private const val MAX_FADE_MS = 600.0
