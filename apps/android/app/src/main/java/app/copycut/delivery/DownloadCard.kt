package app.copycut.delivery

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import app.copycut.ui.Brand

@Composable
internal fun DownloadCard(vm: OfflineAssets = viewModel()) {
    val state by vm.state.collectAsStateWithLifecycle()
    if (!state.enabled) return
    if (state.ready) {
        Text("All previews and AI models available offline", color = Brand.Ok, fontSize = 13.sp)
        return
    }
    val fraction = if (state.total == 0L) 0f else state.bytes.toFloat() / state.total
    Column(Modifier.fillMaxWidth().background(Brand.Surface, RoundedCornerShape(20.dp)).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("One-time Wi-Fi setup", fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
        Text(state.status, fontSize = 13.sp)
        LinearProgressIndicator({ fraction }, Modifier.fillMaxWidth(), color = Brand.Pink, trackColor = Brand.SurfaceHigh)
        Text("${(fraction * 100).toInt().coerceAtMost(99)}% · ${state.bytes / 1000000} of ${state.total / 1000000} MB",
            color = Brand.Muted, fontSize = 13.sp)
        Text("Keep CopyCut open. You can make reels without AI while files download.", color = Brand.Muted, fontSize = 12.sp)
        if (state.active) TextButton(vm::pause) { Text("Pause") }
        else TextButton(vm::start) { Text("Resume download") }
    }
}
