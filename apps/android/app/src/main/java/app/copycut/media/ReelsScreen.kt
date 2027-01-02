package app.copycut.media

import android.text.format.DateUtils
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import app.copycut.templates.WorkMeter
import app.copycut.templates.WorkProgress
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.copycut.ui.Brand
import app.copycut.ui.Icons
import app.copycut.ui.Logo
import app.copycut.ui.RoundIcon
import app.copycut.ui.VideoThumb
import app.copycut.ui.openVideo

/**
 * Home: the way to a new Reel, and the Reels made on this phone. [working] is what the phone is
 * doing when a Reel is being made (the user may have come back here meanwhile).
 */
@Composable
fun ReelsScreen(
    vm: ReelsViewModel, templates: app.copycut.templates.TemplatesViewModel, nameOf: (String) -> String, working: String?, work: WorkProgress?,
    onNew: () -> Unit, onEdit: (Reel) -> Unit, modifier: Modifier = Modifier,
) {
    val templateState by templates.state.collectAsStateWithLifecycle()
    val reels by vm.reels.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var removing by remember { mutableStateOf<Reel?>(null) }
    LazyVerticalGrid(
        GridCells.Fixed(2), modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp), horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Logo(36.dp)
                Spacer(Modifier.width(10.dp))
                Text("CopyCut", fontWeight = FontWeight.Bold, fontSize = 24.sp)
                Spacer(Modifier.weight(1f))
                LegalNotices()
            }
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            if (working != null) {
                Column(
                    Modifier.clip(RoundedCornerShape(24.dp)).background(Brand.Surface).clickable(enabled = !templateState.indexing, onClick = onNew).padding(18.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text("Making your Reel", fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
                    Text(working, color = Brand.Muted, fontSize = 13.sp)
                    WorkMeter(work)
                }
            } else {
                Column(Modifier.clip(RoundedCornerShape(24.dp)).background(Brand.Gradient).padding(20.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Turn your clips into a Reel", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 22.sp)
                    Text("Pick a style, add your videos, and CopyCut does the edit. All on this phone.", color = Color.White.copy(alpha = 0.85f), fontSize = 14.sp)
                    Row(
                        Modifier.padding(top = 6.dp).clip(RoundedCornerShape(50)).background(Color.White).clickable(enabled = !templateState.indexing, onClick = onNew)
                            .padding(horizontal = 18.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Add, null, Modifier.size(18.dp), tint = Brand.Indigo)
                        Spacer(Modifier.width(6.dp))
                        Text("Create a Reel", color = Brand.Indigo, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                    }
                }
            }
        }
        item(span = { GridItemSpan(maxLineSpan) }) { app.copycut.delivery.DownloadCard() }
        if (working == null) item(span = { GridItemSpan(maxLineSpan) }) { IndexCard(templates) }
        if (reels.isEmpty()) {
            item(span = { GridItemSpan(maxLineSpan) }) {
                Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("How it works", fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
                    listOf(
                        "Choose a style" to "Each one is a ready-made edit: cuts, layout, text and music.",
                        "Add your videos" to "Pick them yourself, or let CopyCut pick from your gallery.",
                        "Get your Reel" to "Saved to your gallery. Change text, clips or music after.",
                    ).forEachIndexed { i, (title, body) ->
                        Row(Modifier.clip(RoundedCornerShape(18.dp)).background(Brand.Surface).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(32.dp).clip(CircleShape).background(Brand.SurfaceHigh), contentAlignment = Alignment.Center) {
                                Text("${i + 1}", color = Brand.Primary, fontWeight = FontWeight.Bold)
                            }
                            Spacer(Modifier.width(12.dp))
                            Column(Modifier.weight(1f)) {
                                Text(title, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                                Text(body, color = Brand.Muted, fontSize = 12.sp)
                            }
                        }
                    }
                }
            }
        } else {
            item(span = { GridItemSpan(maxLineSpan) }) { Text("Your Reels", Modifier.padding(top = 4.dp), fontWeight = FontWeight.SemiBold, fontSize = 16.sp) }
        }
        items(reels, key = { it.id }) { reel ->
            Column(Modifier.clip(RoundedCornerShape(18.dp)).background(Brand.Surface)) {
                Box(Modifier.fillMaxWidth().aspectRatio(0.8f).clickable { openVideo(context, reel.uri) }, contentAlignment = Alignment.Center) {
                    VideoThumb(reel.uri, Modifier.fillMaxSize())
                    Box(Modifier.size(44.dp).clip(CircleShape).background(Color.Black.copy(alpha = 0.55f)), contentAlignment = Alignment.Center) {
                        Icon(Icons.Play, "Play", Modifier.size(24.dp), tint = Color.White)
                    }
                }
                Column(Modifier.padding(start = 12.dp, end = 8.dp, top = 8.dp, bottom = 8.dp)) {
                    Text(nameOf(reel.templateId), fontWeight = FontWeight.SemiBold, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(
                        if (System.currentTimeMillis() - reel.madeAt < DateUtils.MINUTE_IN_MILLIS) "Just now" else DateUtils.getRelativeTimeSpanString(reel.madeAt).toString(),
                        color = Brand.Muted, fontSize = 12.sp,
                    )
                    Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        RoundIcon(Icons.Edit, "Edit", { onEdit(reel) }, tint = Brand.Primary)
                        RoundIcon(Icons.Delete, "Remove", { removing = reel })
                    }
                }
            }
        }
    }
    removing?.let { reel ->
        AlertDialog(
            onDismissRequest = { removing = null },
            title = { Text("Remove this Reel?") },
            text = { Text("It is removed from CopyCut and can no longer be edited. The video stays in your gallery.") },
            confirmButton = { TextButton({ vm.delete(reel); removing = null }) { Text("Remove") } },
            dismissButton = { TextButton({ removing = null }) { Text("Cancel") } },
        )
    }
}
