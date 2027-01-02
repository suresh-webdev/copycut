package app.copycut.editor

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.foundation.layout.size
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import android.content.Intent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import app.copycut.templates.TEMPLATE_MUSIC
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.copycut.ui.Brand
import app.copycut.ui.Icons
import app.copycut.ui.RoundIcon
import app.copycut.data.ProjectView

private val Accent = Brand.Primary
private val Danger = Brand.Danger
private val Ok = Brand.Ok
private val Muted = Brand.Muted

enum class Tool(val wholeVideo: Boolean = false) {
    EditText, TextStyle, Replace, Timing, Reframe, Transition, Remove, Beat, Swap, Colour,
    ColourAll(wholeVideo = true), Section(wholeVideo = true), AddClip(wholeVideo = true),
}

@Composable
fun EditorScreen(vm: EditorViewModel, onAccount: (() -> Unit)? = null, onBack: (() -> Unit)? = null) {
    val state by vm.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var tool by remember { mutableStateOf<Tool?>(null) }
    var sizes by remember { mutableStateOf(false) }
    if (sizes) vm.exportMeta()?.let { meta ->
        app.copycut.templates.ExportDialog(meta.getInt("width"), meta.getInt("height"), meta.getLong("durationMs"),
            meta.getInt("fps"), vm.hasAudio(), "Export Reel", { sizes = false }) { side ->
            sizes = false
            vm.export(side)
        }
    }
    var music by remember { mutableStateOf(false) }
    var pending by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf<String?>(null) }
    pending?.let { source ->
        app.copycut.templates.MusicSelection(source, vm.exportMeta()?.getLong("durationMs"), { pending = null }) {
            vm.setMusic(it)
            pending = null
        }
    }
    val pickMusic = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            // the Reel is drawn again at every edit: the app must stay allowed to read the file
            runCatching { context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            pending = uri.toString()
        }
    }
    val view = state.view
    DisposableEffect(vm) { onDispose { vm.discardPiecePreview() } }
    // drawing a preview or an export on the phone takes a while: the screen must not sleep under it
    val drawing = state.onPhone && (state.preview == PreviewStatus.Rendering || state.export == ExportStatus.Rendering)
    val screen = LocalView.current
    DisposableEffect(drawing) {
        screen.keepScreenOn = drawing
        onDispose { screen.keepScreenOn = false }
    }

    Surface(color = MaterialTheme.colorScheme.background, modifier = Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
            TopBar(
                state,
                onAccount = onAccount,
                onBack = onBack,
                onUndo = vm::undo,
                onExport = {
                    val id = state.projectId
                    if (state.export == ExportStatus.Ready && id != null && !state.onPhone) {
                        downloadExport(context, vm, id, state.mediaHeaders)
                    } else {
                        if (state.onPhone) sizes = true else vm.export()
                    }
                },
            )
            if (state.export == ExportStatus.Rendering || state.export == ExportStatus.Saved) {
                state.exportInfo?.let { Text(it, Modifier.padding(horizontal = 16.dp), fontSize = 13.sp) }
            }
            val missingCutouts = view?.missingCutouts ?: 0
            if (missingCutouts > 0) {
                val label = if (missingCutouts == 1) "1 subject cutout" else "$missingCutouts subject cutouts"
                Text(
                    "This edit is missing $label.",
                    color = Brand.Warn,
                    fontSize = 12.sp,
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
                )
            }
            Box(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 12.dp), Alignment.Center) {
                val id = state.projectId
                val shown = state.shownVersion
                PreviewPlayer(
                    url = state.localPreview?.let { Uri.fromFile(it).toString() }
                        ?: if (state.onPhone) state.savedVideo // until the first edit's preview is drawn
                        else if (id != null && shown != null) vm.api.previewVideoUrl(id, shown) else null,
                    headers = if (state.localPreview != null) emptyMap() else state.mediaHeaders,
                    seek = state.seek,
                    modifier = Modifier.fillMaxHeight()
                        .aspectRatio(view?.let { it.width.toFloat() / it.height } ?: 9f / 16f)
                        .clip(RoundedCornerShape(12.dp)).background(Color.Black),
                )
                if (state.loading || (shown == null && state.preview == PreviewStatus.Rendering)) {
                    CircularProgressIndicator()
                }
                if (state.onPhone && id == null) {
                    Text("Open a Reel from Home to edit it here.", color = Muted, fontSize = 14.sp)
                }
            }
            if (state.canRequestPiecePreview) {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedButton(
                        onClick = vm::requestPiecePreview,
                        enabled = !state.busy && state.preview != PreviewStatus.Rendering,
                    ) { Text("Preview (debug)") }
                    if (state.preview == PreviewStatus.Rendering) {
                        TextButton(vm::discardPiecePreview) { Text("Cancel") }
                    }
                    Text("Sends smaller clips to the dev server.", color = Muted, fontSize = 11.sp)
                }
            }
            if (state.error != null) ErrorBanner(state.error!!, vm::dismissError, vm::start, view == null)
            if (view != null) {
                Timeline(view, state.selection, vm::select)
                ToolBar(view, state.selection, state.busy, onMusic = if (state.onPhone) ({ music = true }) else null, onTool = { tool = it }, onDone = { vm.select(null) })
            }
        }
    }

    if (music) {
        MusicSheet(
            current = state.music,
            templateMusic = state.templateMusic,
            onTemplate = { vm.setMusic(TEMPLATE_MUSIC); music = false },
            onPick = { pickMusic.launch(arrayOf("audio/*", "video/*")); music = false },
            onNone = { vm.setMusic(null); music = false },
            onDismiss = { music = false },
        )
    }

    val open = tool
    val selection = state.selection
    if (open != null && view != null && (selection != null || open.wholeVideo)) {
        ToolSheet(
            tool = open,
            view = view,
            selection = selection,
            onApply = { op -> vm.send(op); tool = null },
            onDismiss = { tool = null },
        )
    }
}

@Composable
private fun TopBar(
    state: EditorUiState, onUndo: () -> Unit, onExport: () -> Unit, onAccount: (() -> Unit)?, onBack: (() -> Unit)?,
) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (onBack != null) {
            RoundIcon(Icons.Back, "Back", onBack)
            Spacer(Modifier.width(10.dp))
        }
        Column(Modifier.weight(1f)) {
            Text("Edit", fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
            val (label, color) = when (state.preview) {
                PreviewStatus.Rendering -> "Updating preview…" to Accent
                PreviewStatus.Ready -> "Preview up to date" to Ok
                PreviewStatus.Failed -> "Preview failed" to Danger
                PreviewStatus.None -> "" to Muted
            }
            if (label.isNotEmpty()) Text(label, color = color, fontSize = 11.sp, maxLines = 1)
        }
        if (onAccount != null) TextButton(onAccount) { Text("Account") }
        RoundIcon(Icons.Undo, "Undo", onUndo, enabled = state.canUndo && !state.busy)
        Spacer(Modifier.width(8.dp))
        val canExport = state.projectId != null && state.export != ExportStatus.Rendering
        Row(
            Modifier.height(40.dp).clip(RoundedCornerShape(50))
                .then(if (canExport) Modifier.background(Brand.Gradient) else Modifier.background(Brand.SurfaceHigh))
                .clickable(enabled = canExport, onClick = onExport).padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (state.export == ExportStatus.Rendering) {
                CircularProgressIndicator(Modifier.size(16.dp), color = Muted, strokeWidth = 2.dp)
            } else {
                Icon(if (state.export == ExportStatus.Saved) Icons.Check else Icons.Save, null, Modifier.size(18.dp), tint = Color.White)
            }
            Spacer(Modifier.width(8.dp))
            Text(
                when (state.export) {
                    ExportStatus.Rendering -> "Saving…"
                    ExportStatus.Ready -> "Save MP4"
                    ExportStatus.Saved -> "Saved"
                    ExportStatus.Failed, ExportStatus.None -> "Export"
                },
                color = if (canExport) Color.White else Muted, fontWeight = FontWeight.SemiBold, fontSize = 14.sp,
            )
        }
    }
    // a thin moving line under the bar while the phone draws: the picture below is still the earlier one
    if (state.preview == PreviewStatus.Rendering || state.export == ExportStatus.Rendering) {
        LinearProgressIndicator(Modifier.fillMaxWidth().height(2.dp), color = Accent, trackColor = Brand.Outline)
    } else {
        Spacer(Modifier.height(2.dp))
    }
}

private fun downloadExport(
    context: Context, vm: EditorViewModel, projectId: String, headers: Map<String, String>,
) {
    val request = DownloadManager.Request(Uri.parse(vm.api.exportVideoUrl(projectId)))
        .apply { headers.forEach { (k, v) -> addRequestHeader(k, v) } }
        .setMimeType("video/mp4")
        .setTitle("CopyCut export")
        .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
        .setDestinationInExternalPublicDir(Environment.DIRECTORY_MOVIES, "copycut-$projectId.mp4")
    (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
}

@Composable
private fun ErrorBanner(message: String, onDismiss: () -> Unit, onRetry: () -> Unit, canRetry: Boolean) {
    Surface(
        color = Color(0xFF2A1518),
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, Color(0xFF5A2A30)),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Row(Modifier.padding(start = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(message, color = Color(0xFFFFB3B3), fontSize = 13.sp, modifier = Modifier.weight(1f))
            if (canRetry) TextButton(onClick = onRetry) { Text("Try again") }
            TextButton(onClick = onDismiss) { Text("Dismiss") }
        }
    }
}

/** One tool: a picture over a word, as phone video editors show them. */
@Composable
private fun ToolTile(icon: ImageVector, label: String, enabled: Boolean, tint: Color = Color.White, onClick: () -> Unit) {
    Column(
        Modifier.width(68.dp).clip(RoundedCornerShape(12.dp)).clickable(enabled = enabled, onClick = onClick).padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Box(Modifier.size(44.dp).clip(RoundedCornerShape(14.dp)).background(Brand.SurfaceHigh), Alignment.Center) {
            Icon(icon, null, Modifier.size(22.dp), tint = if (enabled) tint else Muted)
        }
        Spacer(Modifier.height(4.dp))
        Text(label, fontSize = 11.sp, color = if (enabled) Color.White else Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

private val ToolLooks: Map<Tool, Pair<ImageVector, String>> = mapOf(
    Tool.EditText to (Icons.Edit to "Edit text"),
    Tool.TextStyle to (Icons.TextStyle to "Style"),
    Tool.Replace to (Icons.Replace to "Replace"),
    Tool.Timing to (Icons.Clock to "Timing"),
    Tool.Reframe to (Icons.Crop to "Reframe"),
    Tool.Transition to (Icons.Transition to "Transition"),
    Tool.Beat to (Icons.Beat to "Beat"),
    Tool.Swap to (Icons.Swap to "Swap"),
    Tool.Colour to (Icons.Colour to "Colour"),
    Tool.Remove to (Icons.Delete to "Remove"),
    Tool.ColourAll to (Icons.Colour to "Colour look"),
    Tool.Section to (Icons.Section to "Section"),
    Tool.AddClip to (Icons.Add to "Add clip"),
)

@Composable
private fun ToolBar(
    view: ProjectView,
    selection: Selection?,
    busy: Boolean,
    onMusic: (() -> Unit)?,
    onTool: (Tool) -> Unit,
    onDone: () -> Unit,
) {
    val clip = (selection as? Selection.Clip)?.let { s -> view.clips.firstOrNull { it.id == s.id } }
    val tools: List<Tool> = when {
        selection is Selection.Text -> listOf(Tool.EditText, Tool.TextStyle)
        clip == null -> listOf(Tool.ColourAll, Tool.Section, Tool.AddClip).filter { it != Tool.Section || view.sections.size > 1 }
        clip.isCutout -> listOf(Tool.Remove)
        clip.assetId == null -> listOf(Tool.Replace, Tool.Remove)
        else -> listOf(Tool.Replace, Tool.Timing, Tool.Reframe, Tool.Transition, Tool.Beat, Tool.Swap, Tool.Colour, Tool.Remove)
    }.filter { it != Tool.Beat || view.beats > 0 } // a tool is offered only where it can do something
    val whole = selection == null || (clip == null && selection !is Selection.Text)
    Column(Modifier.fillMaxWidth().background(Brand.Bg).padding(horizontal = 12.dp).padding(top = 6.dp, bottom = 8.dp)) {
        // Done sits beside the title, outside the scrolling tools, so it is always on screen
        Row(Modifier.height(36.dp), verticalAlignment = Alignment.CenterVertically) {
            val title = when {
                whole -> "Tap a shot or a text to edit it"
                clip == null -> "Text"
                clip.isCutout -> "Cut-out"
                else -> clip.description.ifBlank { "Shot ${view.clips.filter { !it.isCutout }.indexOf(clip) + 1}" } + " · " + secs(clip.lengthMs)
            }
            Text(
                title,
                color = if (whole) Muted else Color.White,
                fontSize = 13.sp,
                fontWeight = if (whole) FontWeight.Normal else FontWeight.Medium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (!whole) TextButton(onClick = onDone) { Text("Done") }
        }
        for (warning in clip?.warnings.orEmpty()) {
            Text("⚠ $warning", color = Brand.Warn, fontSize = 12.sp)
        }
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
            if (whole && onMusic != null) ToolTile(Icons.Music, "Music", !busy, onClick = onMusic)
            for (tool in tools) {
                val (icon, label) = ToolLooks.getValue(tool)
                val name = if (tool == Tool.Replace && clip?.assetId == null) "Add video" else label
                ToolTile(icon, name, !busy, if (tool == Tool.Remove) Danger else Color.White) { onTool(tool) }
            }
        }
    }
}
