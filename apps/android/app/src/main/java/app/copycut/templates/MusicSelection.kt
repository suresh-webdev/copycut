package app.copycut.templates

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import androidx.media3.common.*
import androidx.media3.exoplayer.ExoPlayer
import kotlinx.coroutines.delay

// Keep the selection in the project asset reference. Strip it before opening the document.
internal data class Excerpt(val source: String, val start: Long, val length: Long) {
    fun reference() = "$source#copycut=$start,$length"
    fun label() = clock(start) + " – " + clock(start + length)
}

internal fun excerpt(value: String?): Excerpt? {
    val fields = value?.substringAfterLast("#copycut=", "")?.split(",") ?: return null
    val start = fields.first().toLongOrNull() ?: return null
    val length = fields.getOrNull(1)?.toLongOrNull() ?: return null
    if (start < 0 || length !in 1..30000 || start > Long.MAX_VALUE - length) return null
    return Excerpt(value.substringBeforeLast("#copycut="), start, length)
}

private fun clock(ms: Long) = "%d:%02d.%d".format(ms / 60000, ms / 1000 % 60, ms / 100 % 10)

@Composable
internal fun MusicSelection(source: String, reelMs: Long?, dismiss: () -> Unit, accept: (String) -> Unit) {
    val context = LocalContext.current
    val previous = excerpt(source)
    val uri = previous?.source ?: source
    val player = remember(uri) { ExoPlayer.Builder(context).build() }
    var total by remember(uri) { mutableLongStateOf(0L) }
    var failed by remember(uri) { mutableStateOf(false) }
    var start by rememberSaveable(source) { mutableLongStateOf(previous?.start ?: 0L) }
    var requested by rememberSaveable(source) { mutableLongStateOf(previous?.length ?: 30000L) }
    val max = minOf(30000L, total, reelMs ?: 30000L)
    val length = minOf(max, requested)
    val selection = Excerpt(uri, start, length)
    var playing by remember { mutableStateOf(false) }
    var position by remember { mutableLongStateOf(0L) }
    androidx.lifecycle.compose.LifecycleEventEffect(androidx.lifecycle.Lifecycle.Event.ON_STOP) {
        playing = false
        player.pause()
    }
    DisposableEffect(player) {
        player.addListener(object : Player.Listener {
            override fun onPlayerError(error: PlaybackException) { failed = true }
            override fun onPlaybackStateChanged(state: Int) {
                if (state == Player.STATE_READY) {
                    total = player.duration
                    if (total <= 0 || !player.currentTracks.isTypeSupported(C.TRACK_TYPE_AUDIO)) failed = true
                }
            }
        })
        player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
            .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, true).build()
        player.setMediaItem(MediaItem.fromUri(Uri.parse(uri)))
        player.prepare()
        onDispose { player.release() }
    }
    LaunchedEffect(player, playing, start, length) {
        if (length > 0 && !failed) {
            player.seekTo(start)
            position = start
            if (playing) {
                player.play()
                while (true) {
                    delay(40)
                    position = player.currentPosition
                    if (position >= start + length || player.playbackState == Player.STATE_ENDED) player.seekTo(start)
                }
            } else player.pause()
        }
    }
    AlertDialog(onDismissRequest = dismiss, title = { Text("Choose music section") }, text = {
        Column {
            when {
                failed -> Text("Choose a playable audio file or video with sound.")
                total <= 0 -> Text("Opening track…")
                else -> {
                    Text(selection.label(), style = MaterialTheme.typography.titleLarge)
                    Text("Start · " + clock(start) + " of " + clock(total))
                    Slider(start.toFloat(), { start = it.toLong().coerceAtMost(total - length) },
                        enabled = total > length, valueRange = 0f..maxOf(1L, total - length).toFloat())
                    Row {
                        TextButton({ start = (start - 100).coerceAtLeast(0) }, enabled = start > 0) { Text("−0.1 s") }
                        TextButton({ start = minOf(start + 100, total - length) }, enabled = start < total - length) { Text("+0.1 s") }
                    }
                    Text("Length · " + clock(length) + " · 30 s max")
                    val min = minOf(max, 1000L)
                    Slider(length.toFloat(), {
                        requested = it.toLong().coerceIn(min, max)
                        start = minOf(start, total - requested)
                    }, enabled = max > min, valueRange = min.toFloat()..maxOf(min + 1, max).toFloat())
                    TextButton({ playing = !playing }) { Text(if (playing) "Stop · " + clock(position) else "Play selection") }
                    Text(if (reelMs == null) "The reel may end sooner if there’s less footage."
                        else "The reel keeps its length. Any time after the music ends is silent.")
                }
            }
        }
    }, confirmButton = {
        TextButton({ accept(selection.reference()) }, enabled = !failed && length > 0 && start + length <= total) { Text("Use section") }
    }, dismissButton = { TextButton(dismiss) { Text("Cancel") } })
}
