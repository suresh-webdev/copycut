package app.copycut.templates

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.copycut.media.LibraryViewModel
import app.copycut.ui.Brand
import app.copycut.ui.FlowBar
import app.copycut.ui.GradientButton
import app.copycut.ui.Icons
import app.copycut.ui.SoftButton
import app.copycut.ui.VideoThumb

private val Card = RoundedCornerShape(18.dp)

/** Step two: the videos for the chosen style (picked by the user or by the app), the music, and Make. */
@Composable
internal fun ColumnScope.VideosStep(
    vm: TemplatesViewModel, library: LibraryViewModel, state: TemplatesState, chosen: TemplateItem,
    onProject: (String) -> Unit, onClose: () -> Unit,
) {
    val context = LocalContext.current
    val busy = state.making != null || state.selecting
    // making a Reel takes minutes: the screen must not sleep under it
    val view = LocalView.current
    DisposableEffect(busy) {
        view.keepScreenOn = busy
        onDispose { view.keepScreenOn = false }
    }
    state.made?.let { made ->
        ResultStep(made, chosen, state.note, onEdit = { onProject(made.id) }, onDone = { vm.dismissMade(); onClose() })
        return
    }
    val savedEntries by library.entries.collectAsStateWithLifecycle()
    val entries = if (app.copycut.BuildConfig.ON_PHONE) state.selection else savedEntries.map { it.uri }
    val add: (List<android.net.Uri>) -> Unit = if (app.copycut.BuildConfig.ON_PHONE) vm::addMedia else library::add
    var exportWithoutAI by remember { mutableStateOf(false) }
    if (exportWithoutAI) ExportDialog(chosen.width, chosen.height, chosen.durationMs, chosen.fps,
        !state.silent && (state.music != null || vm.hasOwnMusic(chosen)), "Export without AI", { exportWithoutAI = false }) { side ->
        exportWithoutAI = false
        vm.make(chosen, onProject, draft = true, side = side)
    }
    val libraryError by library.error.collectAsStateWithLifecycle()
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia()) {
        if (it.isNotEmpty()) add(it)
    }
    val models = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) {
        if (it != null) vm.importModels(it)
    }
    val music = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) {
        if (it != null) {
            // the Reel is drawn again when it is edited: the app must still be allowed to read the music then
            runCatching { context.contentResolver.takePersistableUriPermission(it, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            vm.setMusic(it)
        }
    }
    val gallery = if (Build.VERSION.SDK_INT >= 33) Manifest.permission.READ_MEDIA_VIDEO else Manifest.permission.READ_EXTERNAL_STORAGE
    val askGallery = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
        // "selected videos only" (Android 14) also lets the app read what the user allowed
        if (granted.values.any { it }) vm.autoSelect(chosen, onPicked = add) else vm.galleryDenied()
    }
    FlowBar("Add videos & photos", 2, onBack = { vm.choose(null) }, backEnabled = !busy)
    LazyVerticalGrid(
        GridCells.Fixed(3),
        Modifier.weight(1f),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Row(Modifier.clip(Card).background(Brand.Surface).padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.width(if (chosen.height > chosen.width) 40.dp else 72.dp)) { TemplatePoster(chosen, compact = true) }
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(templateName(chosen.style, chosen.id), fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                    Text("${chosen.durationMs / 1000} s · ${chosen.slots} shots", color = Brand.Muted, fontSize = 12.sp)
                }
                TextButton({ vm.choose(null) }, enabled = !busy) { Text("Change") }
            }
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column(Modifier.padding(top = 8.dp)) {
                Text(if (entries.isEmpty()) "Your media" else "Your media (${entries.size})", fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
                Text("Tap Add to choose videos or photos for this style.", color = Brand.Muted, fontSize = 12.sp)
            }
        }
        if (state.offerPack) item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                Text("Optional AI matching and cut-outs. Select copycut-models.zip or your previous full APK once. Low-memory phones use basic editing.", color = Brand.Muted, fontSize = 12.sp)
                TextButton({ models.launch(arrayOf("*/*")) }, enabled = !busy) { Text("Import AI models") }
            }
        }
        item {
            Column(
                Modifier.aspectRatio(1f).clip(RoundedCornerShape(12.dp)).border(1.dp, Brand.Outline, RoundedCornerShape(12.dp))
                    .clickable(enabled = !busy) { pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo)) },
                verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Icon(Icons.Add, null, Modifier.size(26.dp), tint = Brand.Primary)
                Text("Add", color = Brand.Primary, fontSize = 13.sp, fontWeight = FontWeight.Medium)
            }
        }
        items(entries, key = { it }) { e ->
            Box(Modifier.aspectRatio(1f).clip(RoundedCornerShape(12.dp))) {
                VideoThumb(e, Modifier.fillMaxSize())
                Box(
                    Modifier.align(Alignment.TopEnd).padding(4.dp).size(24.dp).clip(CircleShape).background(Color.Black.copy(alpha = 0.6f))
                        .clickable(enabled = !busy) { if (app.copycut.BuildConfig.ON_PHONE) vm.removeMedia(e) else library.delete(savedEntries.first { it.uri == e }) }, // the video itself stays in the gallery
                    contentAlignment = Alignment.Center,
                ) { Icon(Icons.Close, "Remove this video", Modifier.size(14.dp), tint = Color.White) }
            }
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (state.indexCount > 0) SoftButton("Match from index · ${state.indexCount}", {
                    vm.autoSelect(chosen, indexed = true, onPicked = add)
                }, Modifier.fillMaxWidth(), enabled = !busy, icon = Icons.Sparkle)
                SoftButton("Pick for me from my gallery", {
                    if (ContextCompat.checkSelfPermission(context, gallery) == PackageManager.PERMISSION_GRANTED) vm.autoSelect(chosen, onPicked = add)
                    else askGallery.launch(if (Build.VERSION.SDK_INT >= 34) arrayOf(gallery, Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED) else arrayOf(gallery))
                }, Modifier.fillMaxWidth(), enabled = !busy, icon = Icons.Sparkle)
                Text("Adds up to 8 new videos of at least 1 second. Known editor exports are skipped.", color = Brand.Muted, fontSize = 12.sp)
            }
        }
        item(span = { GridItemSpan(maxLineSpan) }) { MusicCard(vm, state, chosen, busy) { music.launch(arrayOf("audio/*", "video/*")) } }
        (libraryError ?: state.error)?.let { message ->
            item(span = { GridItemSpan(maxLineSpan) }) {
                Text(message, Modifier.clip(Card).background(Brand.Danger.copy(alpha = 0.12f)).padding(12.dp), color = Brand.Danger, fontSize = 13.sp)
            }
        }
    }
    Column(Modifier.background(Brand.Surface).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        val low = state.low
        val fit = state.fit
        when {
            busy -> {
                Text(state.progress ?: "Working…", fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                WorkMeter(state.work)
            }
            low != null -> {
                MatchMeter(low.percent, low.suitable, low.judged)
                Text("A good Reel needs ${(START_SHARE * 100).toInt()}%. Not made yet.", color = Brand.Muted, fontSize = 12.sp)
                GradientButton("Add more videos", vm::dismissLow, icon = Icons.Add)
                TextButton({ vm.make(chosen, onProject, anyway = true) }, Modifier.align(Alignment.CenterHorizontally)) { Text("Make it anyway") }
            }
            fit != null -> {
                MatchMeter(fit.percent, fit.suitable, fit.shots)
                Text("This style needs ${fit.needPercent}%, so the Reel was not made. Add more suitable videos.", color = Brand.Muted, fontSize = 12.sp)
                GradientButton("Add more videos", vm::dismissFit, icon = Icons.Add)
            }
            else -> {
                if (entries.isEmpty()) Text("Add a video or photo to make your Reel.", color = Brand.Muted, fontSize = 12.sp)
                if (entries.isNotEmpty() && app.copycut.BuildConfig.ON_PHONE) {
                    TextButton({ exportWithoutAI = true }, Modifier.align(Alignment.CenterHorizontally)) {
                        Text("Make without AI · Choose resolution")
                    }
                }
                GradientButton("Make my Reel", { vm.make(chosen, onProject) }, enabled = entries.isNotEmpty(), icon = Icons.Sparkle)
            }
        }
    }
}

@Composable
private fun MusicCard(vm: TemplatesViewModel, state: TemplatesState, chosen: TemplateItem, busy: Boolean, onPick: () -> Unit) {
    val templates = vm.hasOwnMusic(chosen)
    val label = when {
        state.music != null -> "Your own file"
        templates && !state.silent -> "The style's own music"
        else -> "No music"
    }
    Row(Modifier.padding(top = 8.dp).clip(Card).background(Brand.Surface).padding(start = 12.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(36.dp).clip(CircleShape).background(Brand.SurfaceHigh), contentAlignment = Alignment.Center) {
            Icon(Icons.Music, null, Modifier.size(18.dp), tint = Brand.Primary)
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text("Music", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
            Text(label, color = Brand.Muted, fontSize = 12.sp)
        }
        TextButton(onPick, enabled = !busy) { Text("Change") }
        if (label != "No music") TextButton(vm::noMusic, enabled = !busy) { Text("Remove") }
        else if (templates) TextButton({ vm.setMusic(null) }, enabled = !busy) { Text("Restore") }
    }
}

/** How much the user's videos look like the style's footage, as a bar and a sentence. */
@Composable
internal fun MatchMeter(percent: Int, suitable: Int, judged: Int) {
    val colour = when {
        percent >= (START_SHARE * 100).toInt() -> Brand.Ok
        percent >= 50 -> Brand.Warn
        else -> Brand.Danger
    }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.Bottom) {
            Text("$percent%", color = colour, fontWeight = FontWeight.Bold, fontSize = 26.sp)
            Spacer(Modifier.width(8.dp))
            Text("match", Modifier.padding(bottom = 4.dp), color = Brand.Muted, fontSize = 13.sp)
        }
        LinearProgressIndicator({ percent / 100f }, Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(50)), color = colour, trackColor = Brand.SurfaceHigh)
        Text("Your media look like the style's footage in $suitable of $judged shots.", color = Brand.Muted, fontSize = 12.sp)
    }
}

@Composable
internal fun WorkMeter(work: WorkProgress?) {
    val bar = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(50))
    if (work == null) {
        LinearProgressIndicator(bar, color = Brand.Pink, trackColor = Brand.SurfaceHigh)
    } else {
        LinearProgressIndicator({ work.percent / 100f }, bar, color = Brand.Pink, trackColor = Brand.SurfaceHigh)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("${work.percent}%", fontWeight = FontWeight.Bold, color = Brand.Primary)
            if (work.percent < 100) Text(work.estimate, color = Brand.Muted, fontSize = 13.sp)
        }
    }
}
