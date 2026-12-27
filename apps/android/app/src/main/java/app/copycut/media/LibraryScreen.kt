package app.copycut.media

import app.copycut.BuildConfig
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

/** "My videos": pick from the phone, see each one's analysis, delete any (ADR 0005). */
@Composable
fun LibraryScreen(vm: LibraryViewModel, modifier: Modifier = Modifier) {
    val entries by vm.entries.collectAsStateWithLifecycle()
    val error by vm.error.collectAsStateWithLifecycle()
    var deleting by remember { mutableStateOf<Entry?>(null) }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia()) {
        if (it.isNotEmpty()) vm.add(it)
    }
    Column(modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("My videos", style = MaterialTheme.typography.titleLarge)
        Text(
            "Videos stay on your phone. Each one is analysed once and reused for any template; " +
                "unused for $RETENTION_DAYS days, its analysis is removed.",
            style = MaterialTheme.typography.bodySmall,
        )
        Button({ pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.VideoOnly)) }) {
            Text("Add videos")
        }
        error?.let { msg ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(msg, color = MaterialTheme.colorScheme.error, modifier = Modifier.weight(1f))
                TextButton(vm::dismissError) { Text("OK") }
            }
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(entries, key = { it.uri }) { e ->
                Row(
                    Modifier.fillMaxWidth().clickable(enabled = e.status == Status.Failed) { vm.retry(e) },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Video ${entries.indexOf(e) + 1}", Modifier.weight(1f))
                    Text(
                        when (e.status) {
                            Status.New -> if (BuildConfig.ON_PHONE) "Added" else "Waiting"
                            Status.Analysing -> "Analysing…"
                            Status.Ready -> "Ready"
                            Status.Failed -> "Failed — tap to retry"
                        },
                        style = MaterialTheme.typography.bodySmall,
                    )
                    TextButton({ deleting = e }) { Text("Delete") }
                }
            }
        }
    }
    deleting?.let { e ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Remove this video from CopyCut?") },
            text = { Text("Its analysis is deleted. The video itself stays in your gallery.") },
            confirmButton = { TextButton({ vm.delete(e); deleting = null }) { Text("Remove") } },
            dismissButton = { TextButton({ deleting = null }) { Text("Cancel") } },
        )
    }
}
