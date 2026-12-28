package app.copycut.templates

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import app.copycut.ui.Brand
import app.copycut.ui.FlowBar
import app.copycut.ui.GradientButton
import app.copycut.ui.Icons
import app.copycut.ui.SoftButton
import app.copycut.ui.VideoThumb
import app.copycut.ui.openVideo

/** Step three: the Reel is in the gallery. See it, how well the videos matched, and go on to edit it. */
@Composable
internal fun ColumnScope.ResultStep(made: Made, chosen: TemplateItem, note: String?, onEdit: () -> Unit, onDone: () -> Unit) {
    val context = LocalContext.current
    FlowBar("Your Reel is ready", 3, onBack = onDone)
    Column(
        Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp), horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        val wide = chosen.width > chosen.height
        Box(
            Modifier.fillMaxWidth(if (wide) 1f else 0.62f).aspectRatio(chosen.width.toFloat() / chosen.height)
                .clip(RoundedCornerShape(20.dp)).clickable { openVideo(context, made.uri) },
            contentAlignment = Alignment.Center,
        ) {
            VideoThumb(made.uri, Modifier.fillMaxSize())
            Box(Modifier.size(56.dp).clip(CircleShape).background(Color.Black.copy(alpha = 0.55f)), contentAlignment = Alignment.Center) {
                Icon(Icons.Play, "Play", Modifier.size(30.dp), tint = Color.White)
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Icon(Icons.Check, null, Modifier.size(16.dp), tint = Brand.Ok)
            Text("Saved to your gallery, in Movies/CopyCut", color = Brand.Muted, fontSize = 13.sp)
        }
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(Brand.Surface).padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (made.percent != null) {
                MatchMeter(made.percent, made.suitable, made.judged)
                if (made.percent < (START_SHARE * 100).toInt()) {
                    Text("Add videos of scenes closer to the style's for a better match.", color = Brand.Muted, fontSize = 12.sp)
                }
            } else {
                Text("Your videos filled ${made.filled} of ${made.shots} shots.", fontWeight = FontWeight.Medium, fontSize = 14.sp)
            }
            note?.let { Text(it, color = Brand.Warn, fontSize = 12.sp) }
        }
    }
    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        GradientButton("Edit this Reel", onEdit, icon = Icons.Edit)
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            SoftButton("Play", { openVideo(context, made.uri) }, Modifier.weight(1f), icon = Icons.Play)
            SoftButton("Done", onDone, Modifier.weight(1f), icon = Icons.Check)
        }
    }
}
