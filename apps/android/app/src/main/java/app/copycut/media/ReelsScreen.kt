package app.copycut.media

import android.content.Intent
import android.net.Uri
import android.text.format.DateUtils
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

/** Home: the Reels made on this phone, and the way to a new one. */
@Composable
fun ReelsScreen(vm: ReelsViewModel, onNew: () -> Unit, onEdit: (Reel) -> Unit, modifier: Modifier = Modifier) {
    val reels by vm.reels.collectAsStateWithLifecycle()
    val context = LocalContext.current
    Column(modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("My Reels", style = MaterialTheme.typography.titleLarge)
        Button(onNew) { Text("New Reel") }
        if (reels.isEmpty()) Text("Reels you make appear here. They are saved in your gallery, under Movies/CopyCut.", style = MaterialTheme.typography.bodySmall)
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(reels, key = { it.id }) { reel ->
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(reel.templateId.replace('_', ' '))
                        Text(
                            "${DateUtils.getRelativeTimeSpanString(reel.madeAt)} · ${reel.filled} of ${reel.shots} shots",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    TextButton({
                        val view = Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(reel.uri), "video/mp4")
                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        runCatching { context.startActivity(view) }
                    }) { Text("Play") }
                    TextButton({ onEdit(reel) }) { Text("Edit") }
                    TextButton({ vm.delete(reel) }) { Text("Remove") }
                }
            }
        }
    }
}
