package app.copycut.templates

import android.media.MediaCodecList
import android.media.MediaFormat
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
internal fun ExportDialog(width: Int, height: Int, durationMs: Long, fps: Int, audio: Boolean,
    title: String, onClose: () -> Unit, onConfirm: (Int) -> Unit) {
    val native = minOf(width, height)
    val choices = remember(width, height, fps) {
        val encoders = MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.filter { it.isEncoder }
            .mapNotNull { runCatching { it.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).videoCapabilities }.getOrNull() }
        listOf(540, 720, 1080, 2160, native).distinct().sorted().map { exportSize(width, height, it) }
            .filter { size -> size.side == native || encoders.any {
                it.areSizeAndRateSupported(size.width, size.height, fps.toDouble()) && it.bitrateRange.contains(size.bitrate)
            } }
    }
    var side by remember { mutableIntStateOf(native) }
    AlertDialog(onDismissRequest = onClose, title = { Text(title) }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            Text("MP4 · H.264 · $fps fps\nEstimated file size", fontSize = 14.sp)
            choices.forEach { size ->
                Row(Modifier.fillMaxWidth().clickable { side = size.side }.padding(vertical = 9.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    RadioButton(selected = side == size.side, onClick = null)
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text("${size.side}p" + when {
                            size.side == native -> " · Original"
                            size.side > native -> " · Upscaled"
                            else -> ""
                        })
                        Text("${size.width} × ${size.height}", fontSize = 12.sp)
                    }
                    Text("≈ " + size.estimate(durationMs, audio), fontSize = 13.sp)
                }
            }
        }
    }, confirmButton = { TextButton({ onConfirm(side) }) { Text("Export ${side}p") } },
        dismissButton = { TextButton(onClose) { Text("Cancel") } })
}
