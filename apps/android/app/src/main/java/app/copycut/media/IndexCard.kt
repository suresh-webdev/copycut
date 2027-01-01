package app.copycut.media

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import app.copycut.templates.TemplatesViewModel
import app.copycut.templates.WorkMeter
import app.copycut.ui.Brand

@Composable
internal fun IndexCard(vm: TemplatesViewModel) {
    val state by vm.state.collectAsState()
    var manage by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia()) {
        if (it.isNotEmpty()) vm.buildIndex(it)
    }
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
        if (grants.values.any { it }) vm.buildIndex() else vm.indexDenied()
    }
    Column(Modifier.fillMaxWidth().background(Brand.Surface, RoundedCornerShape(20.dp)).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("Gallery index", fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
        Text(state.indexStatus ?: if (state.indexCount > 0) "Ready for matching · ${state.indexCount} indexed"
            else "Index photos and videos once for faster matches across styles. Everything stays on this phone.",
            color = Brand.Muted, fontSize = 13.sp)
        if (state.indexing) {
            WorkMeter(state.work)
            TextButton(vm::cancelIndex) { Text("Cancel indexing") }
        } else Row {
            TextButton({ manage = true }) { Text(if (state.indexCount > 0) "Manage index" else "Index media") }
            if (state.indexCount > 0) TextButton({ vm.buildIndex(refresh = true) }) { Text("Refresh") }
        }
    }
    if (manage) AlertDialog(onDismissRequest = { manage = false }, title = { Text("Gallery index") },
        text = {
            Column {
                Text("Choose what CopyCut can match. A new selection replaces the index. Clearing it keeps your original media and saved reels.")
                TextButton({
                    manage = false
                    picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
                }) { Text("Choose photos and videos") }
                TextButton({
                    manage = false
                    permissions.launch(when {
                        Build.VERSION.SDK_INT >= 34 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO, Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)
                        Build.VERSION.SDK_INT >= 33 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO)
                        else -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)
                    })
                }) { Text("Index entire allowed gallery") }
                if (state.indexCount > 0) TextButton({ manage = false; vm.clearIndex() }) { Text("Clear index", color = Brand.Danger) }
            }
        }, confirmButton = { TextButton({ manage = false }) { Text("Close") } })
}
