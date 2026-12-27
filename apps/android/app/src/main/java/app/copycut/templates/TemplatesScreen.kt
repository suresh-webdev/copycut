package app.copycut.templates

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.compose.foundation.layout.ColumnScope
import androidx.core.content.ContextCompat
import app.copycut.media.LibraryScreen
import app.copycut.media.LibraryViewModel
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.runtime.DisposableEffect
import app.copycut.BuildConfig
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

/** A new Reel: the template first, then the videos for it (owner's flow, 2026-12-27), then make it. */
@Composable
fun TemplatesScreen(
    vm: TemplatesViewModel,
    library: LibraryViewModel,
    onProject: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val state by vm.state.collectAsStateWithLifecycle()
    val chosen = state.chosen
    Column(modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (chosen == null) {
            Text("New Reel: choose a template", style = MaterialTheme.typography.titleLarge)
            Text("Everything is made on this phone. Nothing is uploaded.", style = MaterialTheme.typography.bodySmall)
            if (state.loading) CircularProgressIndicator()
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(state.templates, key = { it.id }) { t ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(t.id.replace('_', ' '))
                            Text(
                                "${t.durationMs / 1000} s · ${t.slots} shots · ${if (t.height > t.width) "vertical" else "landscape"}",
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        Button({ vm.choose(t) }) { Text("Choose") }
                    }
                }
            }
        } else {
            VideosStep(vm, library, state, chosen, onProject)
        }
    }
}

/** Step two: the videos for the chosen template (picked by the user or auto-selected), music, and Make. */
@Composable
private fun ColumnScope.VideosStep(vm: TemplatesViewModel, library: LibraryViewModel, state: TemplatesState, chosen: TemplateItem, onProject: (String) -> Unit) {
    val context = LocalContext.current
    val busy = state.making != null || state.selecting
    // making a Reel takes minutes: the screen must not sleep under it
    val view = LocalView.current
    DisposableEffect(busy) {
        view.keepScreenOn = busy
        onDispose { view.keepScreenOn = false }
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
        if (granted.values.any { it }) vm.autoSelect(chosen, library::add)
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(chosen.id.replace('_', ' '), Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
        TextButton({ vm.choose(null) }, enabled = !busy) { Text("Change template") }
    }
    Text("${chosen.durationMs / 1000} s · ${chosen.slots} shots. Add your videos, or let the app pick from your gallery.", style = MaterialTheme.typography.bodySmall)
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button({
            if (ContextCompat.checkSelfPermission(context, gallery) == PackageManager.PERMISSION_GRANTED) vm.autoSelect(chosen, library::add)
            else askGallery.launch(if (Build.VERSION.SDK_INT >= 34) arrayOf(gallery, Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED) else arrayOf(gallery))
        }, enabled = !busy) { Text("Auto-select") }
        val templates = vm.hasOwnMusic(chosen)
        val label = when {
            state.music != null -> "Music: yours"
            templates && !state.silent -> "Music: the template's"
            else -> "Music: none"
        }
        Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
        TextButton({ music.launch(arrayOf("audio/*", "video/*")) }, enabled = !busy) { Text("Change") }
        if (label != "Music: none") TextButton(vm::noMusic, enabled = !busy) { Text("Remove") }
        else if (templates) TextButton({ vm.setMusic(null) }, enabled = !busy) { Text("Template's") }
    }
    state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    state.progress?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    state.note?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    state.low?.let { low ->
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("${low.percent}% match: not made yet", style = MaterialTheme.typography.titleMedium)
                Text(
                    "Your videos look like the template's footage in ${low.suitable} of ${low.judged} shots; a good Reel needs " +
                        "${(START_SHARE * 100).toInt()}%. Add videos closer to the template's scenes, or make it anyway.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(vm::dismissLow) { Text("Add videos") }
                    TextButton({ vm.make(chosen, onProject, anyway = true) }) { Text("Make anyway") }
                }
            }
        }
    }
    state.made?.let { MadeCard(it, onEdit = { onProject(it.id) }, vm::dismissMade) }
    state.fit?.let { FitCard(it, onAddVideos = vm::dismissFit, onClose = vm::dismissFit) }
    LibraryScreen(library, Modifier.weight(1f))
    if (busy) CircularProgressIndicator() else Button({ vm.make(chosen, onProject) }, Modifier.fillMaxWidth()) { Text("Make my Reel") }
}

/** The Reel is in the gallery: say so, and how much of the template the videos filled. */
@Composable
private fun MadeCard(made: Made, onEdit: () -> Unit, onClose: () -> Unit) {
    val context = LocalContext.current
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("${made.templateId.replace('_', ' ')}: saved to your gallery", style = MaterialTheme.typography.titleMedium)
            Text(
                if (made.percent == null) {
                    "In Movies/CopyCut. Your videos filled ${made.filled} of ${made.shots} shots, in the order you added them: " +
                        "this build cannot look at the pictures."
                } else {
                    "In Movies/CopyCut. ${made.percent}% match: your videos look like the template's footage in ${made.suitable} of " +
                        "${made.judged} shots." + if (made.percent < (START_SHARE * 100).toInt()) " Add videos closer to the template's scenes for a better match." else ""
                },
                style = MaterialTheme.typography.bodySmall,
                color = if (made.percent != null && made.percent < (START_SHARE * 100).toInt()) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button({
                    val view = Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(made.uri), "video/mp4")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    runCatching { context.startActivity(view) }
                }) { Text("Play") }
                Button(onEdit) { Text("Edit") }
                TextButton(onClose) { Text("Close") }
            }
        }
    }
}

/** The videos do not fit the template: the score and the shots to film, instead of a poor Reel. */
@Composable
private fun FitCard(fit: TemplateFit, onAddVideos: () -> Unit, onClose: () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                "${fit.templateId.replace('_', ' ')}: ${fit.percent}% match",
                style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.error,
            )
            Text(
                "Your videos suit ${fit.suitable} of ${fit.shots} shots. This template needs ${fit.needPercent}%, " +
                    "so the Reel was not made. Add more suitable videos:",
            )
            LazyColumn(Modifier.heightIn(max = 240.dp)) {
                items(fit.missing) { shot ->
                    Text(
                        "• at ${"%.1f".format(shot.atMs / 1000.0)} s: ${shot.text} (${"%.1f".format(shot.lengthMs / 1000.0)} s)",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onAddVideos) { Text("Add videos") }
                TextButton(onClose) { Text("Close") }
            }
        }
    }
}
