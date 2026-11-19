package app.copycut.templates

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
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
fun TemplatesScreen(vm: TemplatesViewModel, onProject: (String) -> Unit, modifier: Modifier = Modifier) {
    val state by vm.state.collectAsStateWithLifecycle()
    Column(modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Templates", style = MaterialTheme.typography.titleLarge)
        Text(
            "Your videos stay on your phone: only their analysis is sent to fill the template.",
            style = MaterialTheme.typography.bodySmall,
        )
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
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
