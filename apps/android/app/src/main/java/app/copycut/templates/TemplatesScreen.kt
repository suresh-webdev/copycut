package app.copycut.templates

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.ui.platform.LocalContext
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

/** Pick a template; the Reel is made from your Ready videos (ADR 0005). */
@Composable
fun TemplatesScreen(
    vm: TemplatesViewModel,
    onProject: (String) -> Unit,
    onAddVideos: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val state by vm.state.collectAsStateWithLifecycle()
    val music = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { if (it != null) vm.setMusic(it) }
    Column(modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Templates", style = MaterialTheme.typography.titleLarge)
        Text(
            if (BuildConfig.ON_PHONE) "Everything is made on this phone. Nothing is uploaded."
            else "Your videos stay on your phone: only their analysis is sent to fill the template.",
            style = MaterialTheme.typography.bodySmall,
        )
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        if (BuildConfig.ON_PHONE) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(if (state.music == null) "Music: none" else "Music: chosen", Modifier.weight(1f))
                TextButton({ music.launch(arrayOf("audio/*", "video/*")) }) { Text(if (state.music == null) "Choose music" else "Change") }
                if (state.music != null) TextButton({ vm.setMusic(null) }) { Text("Remove") }
            }
        }
        state.made?.let { MadeCard(it, vm::dismissMade) }
        state.fit?.let { FitCard(it, onAddVideos = { vm.dismissFit(); onAddVideos() }, onClose = vm::dismissFit) }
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
                    if (state.making == t.id) {
                        CircularProgressIndicator()
                    } else {
                        Button({ vm.make(t, onProject) }, enabled = state.making == null) { Text("Make my Reel") }
                    }
                }
            }
        }
        if (!state.loading && state.templates.isEmpty()) TextButton(vm::refresh) { Text("Retry") }
    }
}

/** The Reel is in the gallery: say so, and how much of the template the videos filled. */
@Composable
private fun MadeCard(made: Made, onClose: () -> Unit) {
    val context = LocalContext.current
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("${made.templateId.replace('_', ' ')}: saved to your gallery", style = MaterialTheme.typography.titleMedium)
            Text(
                "In Movies/CopyCut. Your videos filled ${made.filled} of ${made.shots} shots, in the order you added them: " +
                    "the app does not yet choose which video suits which shot.",
                style = MaterialTheme.typography.bodySmall,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button({
                    val view = Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(made.uri), "video/mp4")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    runCatching { context.startActivity(view) }
                }) { Text("Play") }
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
