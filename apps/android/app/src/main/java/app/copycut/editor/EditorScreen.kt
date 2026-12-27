package app.copycut.editor

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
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
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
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
import androidx.compose.material3.AlertDialog
import app.copycut.templates.TEMPLATE_MUSIC
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.copycut.data.ClipItem
import app.copycut.data.ProjectView
import app.copycut.data.TextItem

private val Accent = Color(0xFF7C9CFF)
private val Danger = Color(0xFFFF7A7A)
private val Ok = Color(0xFF6FD39B)
private val Muted = Color(0xFF98A1B3)
private val SectionColors =
    listOf(Color(0xFF3B4A6B), Color(0xFF4A3B6B), Color(0xFF2F5D5A), Color(0xFF6B4A3B))

@Composable
fun EditorTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Accent,
            onPrimary = Color(0xFF0B1020),
            background = Color(0xFF0F1115),
            surface = Color(0xFF171A21),
            surfaceVariant = Color(0xFF222733),
            onSurfaceVariant = Muted,
            error = Danger,
        ),
        content = content,
    )
}

enum class Tool(val wholeVideo: Boolean = false) {
    EditText, TextStyle, Replace, Timing, Reframe, Transition, Remove, Beat, Swap, Colour,
    ColourAll(wholeVideo = true), Section(wholeVideo = true), AddClip(wholeVideo = true),
}

@Composable
fun EditorScreen(vm: EditorViewModel, onAccount: (() -> Unit)? = null) {
    val state by vm.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var tool by remember { mutableStateOf<Tool?>(null) }
    var music by remember { mutableStateOf(false) }
    val pickMusic = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            // the Reel is drawn again at every edit: the app must stay allowed to read the file
            runCatching { context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            vm.setMusic(uri.toString())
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
                onUndo = vm::undo,
                onExport = {
                    val id = state.projectId
                    if (state.export == ExportStatus.Ready && id != null && !state.onPhone) {
                        downloadExport(context, vm, id, state.mediaHeaders)
                    } else {
                        vm.export()
                    }
                },
            )
            val missingCutouts = view?.missingCutouts ?: 0
            if (missingCutouts > 0) {
                val label = if (missingCutouts == 1) "1 subject cutout" else "$missingCutouts subject cutouts"
                Text(
                    "This edit is missing $label.",
                    color = Color(0xFFF0C674),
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
                    Text("Make a Reel, or tap Edit on one in My Reels, to edit it here.", color = Muted, fontSize = 14.sp)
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
        AlertDialog(
            onDismissRequest = { music = false },
            title = { Text("Music") },
            text = {
                Column {
                    Text(when (state.music) { "template" -> "Now: the template's music."; "yours" -> "Now: your own music."; else -> "Now: no music." }, fontSize = 13.sp, color = Muted)
                    if (state.templateMusic && state.music != "template") TextButton({ vm.setMusic(TEMPLATE_MUSIC); music = false }) { Text("Use the template's music") }
                    TextButton({ pickMusic.launch(arrayOf("audio/*", "video/*")); music = false }) { Text("Choose a file (M4A, or a video with the song)") }
                    if (state.music != "none") TextButton({ vm.setMusic(null); music = false }) { Text("No music") }
                }
            },
            confirmButton = { TextButton({ music = false }) { Text("Close") } },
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
    state: EditorUiState, onUndo: () -> Unit, onExport: () -> Unit, onAccount: (() -> Unit)?,
) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("CopyCut", fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
        if (onAccount != null) TextButton(onAccount) { Text("Account") }
        Spacer(Modifier.weight(1f))
        val (label, color) = when (state.preview) {
            PreviewStatus.Rendering -> "Updating preview…" to Accent
            PreviewStatus.Ready -> "Preview up to date" to Ok
            PreviewStatus.Failed -> "Preview failed" to Danger
            PreviewStatus.None -> "" to Muted
        }
        Text(label, color = color, fontSize = 12.sp)
        Spacer(Modifier.width(12.dp))
        Button(
            onClick = onExport,
            enabled = state.projectId != null && state.export != ExportStatus.Rendering,
        ) {
            Text(
                when (state.export) {
                    ExportStatus.Rendering -> "Exporting…"
                    ExportStatus.Ready -> "Save MP4"
                    ExportStatus.Saved -> "Saved to Movies"
                    ExportStatus.Failed, ExportStatus.None -> "Export"
                }
            )
        }
        Spacer(Modifier.width(8.dp))
        OutlinedButton(onClick = onUndo, enabled = state.canUndo && !state.busy) { Text("Undo") }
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

@Composable
private fun Timeline(view: ProjectView, selection: Selection?, onSelect: (Selection?) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        LazyRow(
            contentPadding = PaddingValues(horizontal = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            items(view.texts, key = { it.id }) { text ->
                TextChip(text, selection == Selection.Text(text.id)) { onSelect(Selection.Text(text.id)) }
            }
        }
        Spacer(Modifier.height(6.dp))
        LazyRow(
            contentPadding = PaddingValues(horizontal = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            items(view.clips, key = { it.id }) { clip ->
                val color = SectionColors[view.sections.indexOf(clip.section).coerceAtLeast(0) % SectionColors.size]
                ClipChip(clip, color, selection == Selection.Clip(clip.id)) { onSelect(Selection.Clip(clip.id)) }
            }
        }
    }
}

@Composable
private fun TextChip(text: TextItem, selected: Boolean, onClick: () -> Unit) {
    val border = if (selected) Accent else Color.Transparent
    Row(
        Modifier.clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surfaceVariant)
            .border(2.dp, border, RoundedCornerShape(8.dp)).clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("T", color = Accent, fontWeight = FontWeight.Bold, fontSize = 12.sp)
        Spacer(Modifier.width(6.dp))
        Text(text.text, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
private fun ClipChip(clip: ClipItem, color: Color, selected: Boolean, onClick: () -> Unit) {
    // width follows duration so the strip reads like a timeline; very short clips stay tappable
    val width = (clip.lengthMs * 0.09f).dp.coerceIn(30.dp, 150.dp)
    val shape = RoundedCornerShape(6.dp)
    Box(
        Modifier.width(width).height(if (clip.isCutout) 36.dp else 52.dp).clip(shape)
            .background(if (clip.assetId == null) Color(0xFF2A2F3A) else color)
            .border(2.dp, if (selected) Accent else Color.Transparent, shape)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        if (width >= 56.dp) {
            Text(
                clip.id.replace('_', ' '),
                fontSize = 11.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(horizontal = 4.dp),
            )
        }
    }
}

/** Nothing selected: tools that change the whole video. */
@Composable
private fun WholeVideoBar(busy: Boolean, sections: Int, onMusic: (() -> Unit)?, onTool: (Tool) -> Unit) {
    Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) {
        Text("Tap a clip or a text to edit it, or change the whole video:", color = Muted, fontSize = 12.sp)
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(top = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            for ((tool, label) in listOf(
                Tool.ColourAll to "Colour look",
                Tool.Section to "Section",
                Tool.AddClip to "Add clip",
            ).filter { it.first != Tool.Section || sections > 1 }) {
                OutlinedButton(onClick = { onTool(tool) }, enabled = !busy) { Text(label) }
            }
            if (onMusic != null) OutlinedButton(onClick = onMusic, enabled = !busy) { Text("Music") }
        }
    }
}

@Composable
private fun ToolBar(
    view: ProjectView,
    selection: Selection?,
    busy: Boolean,
    onMusic: (() -> Unit)?,
    onTool: (Tool) -> Unit,
    onDone: () -> Unit,
) {
    Surface(color = MaterialTheme.colorScheme.surface, modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) {
        val clip = (selection as? Selection.Clip)?.let { s -> view.clips.firstOrNull { it.id == s.id } }
        val tools: List<Pair<Tool, String>> = when {
            selection is Selection.Text -> listOf(Tool.EditText to "Edit text", Tool.TextStyle to "Style")
            clip == null -> emptyList()
            clip.isCutout -> listOf(Tool.Remove to "Remove")
            clip.assetId == null -> listOf(Tool.Replace to "Add footage", Tool.Remove to "Remove")
            else -> listOf(
                Tool.Replace to "Replace",
                Tool.Timing to "Timing",
                Tool.Reframe to "Reframe",
                Tool.Transition to "Transition",
                Tool.Beat to "Beat",
                Tool.Swap to "Swap",
                Tool.Colour to "Colour",
                Tool.Remove to "Remove",
            )
        }.filter { it.first != Tool.Beat || view.beats > 0 } // a tool is offered only where it can do something
        if (tools.isEmpty()) {
            WholeVideoBar(busy, view.sections.size, onMusic, onTool)
            return@Surface
        }
        Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) {
            val title = clip?.let { it.description.ifBlank { it.id.replace('_', ' ') } }
                ?: "Text · ${selection?.id?.replace('_', ' ')}"
            // Done sits beside the title, outside the scrolling tools, so it is always on screen
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    title,
                    color = Muted,
                    fontSize = 12.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                TextButton(onClick = onDone) { Text("Done") }
            }
            for (warning in clip?.warnings.orEmpty()) {
                Text("⚠ $warning", color = Color(0xFFF0C674), fontSize = 12.sp)
            }
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(top = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                for ((tool, label) in tools) {
                    if (tool == Tool.Remove) {
                        OutlinedButton(onClick = { onTool(tool) }, enabled = !busy) { Text(label, color = Danger) }
                    } else {
                        Button(onClick = { onTool(tool) }, enabled = !busy) { Text(label) }
                    }
                }
            }
        }
    }
}
