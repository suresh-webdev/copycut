package app.copycut.editor

import androidx.annotation.OptIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.AudioAttributes
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import androidx.media3.ui.PlayerView

/**
 * Plays the server-rendered preview of the current project version. When a newer preview is
 * ready the video is swapped in place and playback continues from the same position.
 */
@OptIn(UnstableApi::class)
@Composable
fun PreviewPlayer(
    url: String?,
    headers: Map<String, String>,
    seek: SeekRequest?,
    modifier: Modifier = Modifier,
    autoplay: Boolean = false,
) {
    val context = LocalContext.current
    val player = remember {
        ExoPlayer.Builder(context).build().apply {
            repeatMode = Player.REPEAT_MODE_ONE
            setAudioAttributes(AudioAttributes.DEFAULT, true)
            setHandleAudioBecomingNoisy(true)
        }
    }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(player, lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP) player.pause()
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    DisposableEffect(player) { onDispose { player.release() } }

    LaunchedEffect(url) {
        if (url == null) {
            player.clearMediaItems()
            return@LaunchedEffect
        }
        val position = player.currentPosition
        val wasPlaying = player.isPlaying
        // The preview belongs to one user: it is fetched with their credentials, never public.
        val http = DefaultHttpDataSource.Factory()
            .setDefaultRequestProperties(headers)
        val data = DefaultDataSource.Factory(context, http)
        val source = ProgressiveMediaSource.Factory(data).createMediaSource(MediaItem.fromUri(url))
        player.setMediaSource(source, position)
        player.prepare()
        player.playWhenReady = autoplay || wasPlaying
    }
    LaunchedEffect(seek) {
        if (seek != null) player.seekTo(seek.ms)
    }

    AndroidView(
        modifier = modifier,
        factory = {
            PlayerView(it).apply {
                this.player = player
                setShowNextButton(false)
                setShowPreviousButton(false)
                // The preview is for looking at the edit: controls appear on a tap and hide again
                // instead of staying over the picture whenever playback is paused.
                controllerAutoShow = false
                controllerShowTimeoutMs = CONTROLS_TIMEOUT_MS
            }
        },
    )
}

private const val CONTROLS_TIMEOUT_MS = 2500
