package app.copycut.media

import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.dp

@Composable
internal fun LegalNotices() {
    var open by remember { mutableStateOf(false) }
    TextButton(onClick = { open = true }) { Text("Legal") }
    if (!open) return

    val assets = LocalContext.current.assets
    val uriHandler = LocalUriHandler.current
    val terms = remember(assets) {
        assets.open("LICENSE").bufferedReader().use { it.readText() }
    }
    AlertDialog(
        onDismissRequest = { open = false },
        title = { Text("CopyCut · Terms of use") },
        text = {
            SelectionContainer {
                Text(terms, Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState()))
            }
        },
        dismissButton = {
            TextButton(onClick = { uriHandler.openUri("https://github.com/suresh-webdev/copycut") }) {
                Text("Source code")
            }
        },
        confirmButton = { TextButton(onClick = { open = false }) { Text("Close") } },
    )
}
