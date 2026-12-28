package app.copycut.editor

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import app.copycut.data.ClipItem
import app.copycut.data.ProjectView
import app.copycut.data.TextItem
import app.copycut.ui.Brand
import app.copycut.ui.Icons
import app.copycut.ui.Pill
import app.copycut.ui.VideoThumb
import java.util.Locale

internal fun secs(ms: Long): String = String.format(Locale.US, "%.1f s", ms / 1000.0)

/** The Reel laid out in time: its texts as chips, its shots as a strip of pictures of the user's own videos. */
@Composable
internal fun Timeline(view: ProjectView, selection: Selection?, onSelect: (Selection?) -> Unit) {
    val uris = view.footage.associate { it.id to it.uri }
    Column(Modifier.fillMaxWidth().background(Brand.Surface).padding(vertical = 10.dp)) {
        if (view.texts.isNotEmpty()) {
            LazyRow(
                contentPadding = PaddingValues(horizontal = 12.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                items(view.texts, key = { it.id }) { text ->
                    TextChip(text, selection == Selection.Text(text.id)) { onSelect(Selection.Text(text.id)) }
                }
            }
            Spacer(Modifier.height(8.dp))
        }
        LazyRow(
            contentPadding = PaddingValues(horizontal = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(3.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            items(view.clips, key = { it.id }) { clip ->
                ClipChip(clip, uris[clip.assetId], selection == Selection.Clip(clip.id)) { onSelect(Selection.Clip(clip.id)) }
            }
        }
    }
}

@Composable
private fun TextChip(text: TextItem, selected: Boolean, onClick: () -> Unit) {
    val shape = RoundedCornerShape(10.dp)
    Row(
        Modifier.widthIn(max = 180.dp).clip(shape).background(Brand.SurfaceHigh)
            .border(2.dp, if (selected) Brand.Primary else Color.Transparent, shape).clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.TextStyle, null, Modifier.size(14.dp), tint = Brand.Primary)
        Spacer(Modifier.width(6.dp))
        Text(text.text.replace('\n', ' '), fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Spacer(Modifier.width(8.dp))
        Text(secs(text.startMs), color = Brand.Muted, fontSize = 11.sp, maxLines = 1)
    }
}

@Composable
private fun ClipChip(clip: ClipItem, uri: String?, selected: Boolean, onClick: () -> Unit) {
    // width follows duration so the strip reads like a timeline; very short clips stay tappable
    val width = (clip.lengthMs * 0.09f).dp.coerceIn(44.dp, 160.dp)
    val shape = RoundedCornerShape(8.dp)
    Box(
        Modifier.width(if (clip.isCutout) 44.dp else width).height(if (clip.isCutout) 44.dp else 64.dp).clip(shape)
            .background(Brand.SurfaceHigh)
            .border(2.dp, if (selected) Brand.Primary else Brand.Outline.copy(alpha = 0.6f), shape)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        when {
            // a cut-out is a subject lifted from the shot beside it: it has no picture of its own
            clip.isCutout -> Icon(Icons.Sparkle, "Cut-out", Modifier.size(18.dp), tint = if (clip.assetId == null) Brand.Muted else Brand.Primary)
            clip.assetId == null -> Icon(Icons.Add, "Empty shot", Modifier.size(20.dp), tint = Brand.Muted)
            uri != null -> VideoThumb(uri, Modifier.fillMaxSize(), atMs = (clip.inMs ?: 0) / 100 * 100, side = STRIP_THUMB)
            else -> Text(clip.id.replace('_', ' '), fontSize = 11.sp, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (!clip.isCutout && width >= 64.dp) { // on a narrower shot the label would wrap over the picture
            Pill(secs(clip.lengthMs), Modifier.align(Alignment.BottomStart).padding(3.dp))
        }
    }
}

private const val STRIP_THUMB = 200
