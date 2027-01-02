package app.copycut.templates

import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import app.copycut.editor.PreviewPlayer
import app.copycut.ui.GradientButton
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.staggeredgrid.LazyVerticalStaggeredGrid
import androidx.compose.foundation.lazy.staggeredgrid.StaggeredGridCells
import androidx.compose.foundation.lazy.staggeredgrid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.copycut.media.LibraryViewModel
import app.copycut.ui.Brand
import app.copycut.ui.FlowBar
import app.copycut.ui.Pill

/** A new Reel in three steps (owner's flow, 2026-12-27): the style, the videos for it, the finished Reel. */
@Composable
fun TemplatesScreen(
    vm: TemplatesViewModel,
    library: LibraryViewModel,
    onProject: (String) -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val state by vm.state.collectAsStateWithLifecycle()
    val chosen = state.chosen
    val busy = state.making != null || state.selecting
    // back goes one step up; while a Reel is being made it leaves the flow and the work goes on
    BackHandler { if (chosen != null && !busy) vm.choose(null) else onClose() }
    Column(modifier.fillMaxSize()) {
        if (chosen == null) StylePicker(state, vm::choose, onClose) else VideosStep(vm, library, state, chosen, onProject, onClose)
    }
}

/** Step one: every style as a poster, in its own shape. */
@Composable
private fun ColumnScope.StylePicker(state: TemplatesState, onChoose: (TemplateItem) -> Unit, onClose: () -> Unit) {
    var shape by rememberSaveable { mutableIntStateOf(0) }
    val assets = LocalContext.current.assets
    val previews = remember { assets.list("").orEmpty().toSet() }
    val delivery: app.copycut.delivery.OfflineAssets = androidx.lifecycle.viewmodel.compose.viewModel()
    val setup by delivery.state.collectAsStateWithLifecycle()
    val files = LocalContext.current.filesDir
    var previewId by rememberSaveable { mutableStateOf<String?>(null) }
    state.templates.firstOrNull { it.id == previewId }?.let { t ->
        BackHandler { previewId = null }
        FlowBar(templateName(t.style, t.id), 1, { previewId = null })
        val url = if (t.id in setup.previews) android.net.Uri.fromFile(java.io.File(files, "previews/${t.id}.mp4")).toString()
            else "asset:///${t.id}.mp4"
        PreviewPlayer(url, emptyMap(), null, Modifier.fillMaxWidth().weight(1f), autoplay = true)
        GradientButton("Use this style", { onChoose(t) }, Modifier.padding(16.dp))
        return
    }
    FlowBar("Choose a style", 1, onClose)
    if (app.copycut.BuildConfig.ON_PHONE) app.copycut.ui.SoftButton(
        "Auto Edit · No template", { onChoose(autoEdit) }, Modifier.padding(horizontal = 16.dp, vertical = 8.dp),
        icon = app.copycut.ui.Icons.Sparkle,
    )
    Text(
        if (setup.enabled && !setup.ready) "Previews available · ${setup.previews.size} of ${state.templates.size}. Manage downloads on Home."
        else "Tap ▶ Preview to watch the reference reel. Auto Edit also works without a style.",
        Modifier.padding(horizontal = 16.dp), color = Brand.Muted, fontSize = 13.sp,
    )
    Row(Modifier.padding(horizontal = 16.dp, vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf("All", "Vertical", "Wide").forEachIndexed { i, label ->
            Pill(
                label,
                Modifier.clip(RoundedCornerShape(50)).clickable { shape = i },
                color = if (shape == i) Brand.Indigo else Brand.SurfaceHigh,
            )
        }
    }
    if (state.loading) CircularProgressIndicator(Modifier.align(Alignment.CenterHorizontally).padding(24.dp))
    val shown = state.templates.filter { shape == 0 || (it.height > it.width) == (shape == 1) }
    LazyVerticalStaggeredGrid(
        StaggeredGridCells.Fixed(2),
        Modifier.weight(1f),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 24.dp),
        verticalItemSpacing = 12.dp,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        items(shown, key = { it.id }) { t ->
            val playable = t.id in setup.previews || "${t.id}.mp4" in previews
            TemplatePoster(t, Modifier.clickable { if (playable) previewId = t.id else onChoose(t) }, playable = playable)
        }
    }
}

// A poster's two colours, the same every time for one template (the ids differ by a digit: mix them first).
private fun posterColours(id: String): List<Color> {
    val hue = ((id.hashCode() * -1640531527).ushr(8) % 360).toFloat()
    return listOf(Color.hsv(hue, 0.55f, 0.6f), Color.hsv((hue + 50) % 360, 0.7f, 0.24f))
}

@Composable
fun TemplatePoster(t: TemplateItem, modifier: Modifier = Modifier, compact: Boolean = false, playable: Boolean = true) {
    Box(
        modifier.fillMaxWidth().aspectRatio(t.width.toFloat() / t.height).clip(RoundedCornerShape(if (compact) 8.dp else 18.dp))
            .background(Brush.linearGradient(posterColours(t.id)))
            .drawBehind {
                val gap = size.minDimension * 0.012f
                fun frame(x: Float, y: Float, w: Float, h: Float, alpha: Float) = drawRoundRect(
                    Color.White.copy(alpha = alpha),
                    Offset(x * size.width + gap, y * size.height + gap),
                    Size(w * size.width - 2 * gap, h * size.height - 2 * gap),
                    CornerRadius(size.minDimension * 0.03f),
                )
                if (t.frames.size >= 2) {
                    // the template's own layout; a frame behind the others is only hinted at
                    t.frames.forEach { (x, y, w, h) -> frame(x, y, w, h, if (w * h > 0.9f) 0.05f else 0.16f) }
                } else {
                    // one clip at a time: a stack of frames
                    for (i in 2 downTo 0) frame(0.14f + 0.05f * i, 0.12f - 0.03f * i + 0.06f, 0.62f, 0.5f, 0.2f - 0.06f * i)
                }
            },
    ) {
        val assets = LocalContext.current.assets
        val poster = remember(t.id) {
            runCatching { assets.open("${t.id}.jpg").use { BitmapFactory.decodeStream(it)?.asImageBitmap() } }.getOrNull()
        }
        if (poster != null) {
            Image(poster, null, Modifier.matchParentSize(), contentScale = androidx.compose.ui.layout.ContentScale.Crop)
            if (!compact) Pill(if (playable) "▶ Preview" else "Use style", Modifier.align(Alignment.TopStart).padding(8.dp))
        }
        if (compact) return@Box
        Pill("${t.durationMs / 1000} s", Modifier.align(Alignment.TopEnd).padding(8.dp))
        Column(
            Modifier.align(Alignment.BottomStart).fillMaxWidth()
                .background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = 0.9f))))
                .padding(horizontal = 12.dp, vertical = 10.dp),
        ) {
            Text(
                templateName(t.style, t.id), color = Color.White, fontWeight = FontWeight.SemiBold, fontSize = 15.sp,
                maxLines = if (t.height > t.width) 2 else 1, overflow = TextOverflow.Ellipsis,
            )
            Text(
                "${t.slots} shots" + if (t.cutouts > 0) " · cut-outs" else "",
                color = Color.White.copy(alpha = 0.75f), fontSize = 11.sp,
            )
        }
    }
}
