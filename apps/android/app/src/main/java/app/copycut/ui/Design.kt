package app.copycut.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** The app's colours: one dark surface set and one gradient that marks the main action. */
object Brand {
    val Indigo = Color(0xFF6C5CFF)
    val Pink = Color(0xFFFF4D8D)
    val Primary = Color(0xFFA394FF)
    val Bg = Color(0xFF0B0C10)
    val Surface = Color(0xFF15171D)
    val SurfaceHigh = Color(0xFF20232D)
    val Outline = Color(0xFF2E3240)
    val Muted = Color(0xFF9AA1B2)
    val Ok = Color(0xFF5FD39A)
    val Warn = Color(0xFFF0C674)
    val Danger = Color(0xFFFF7A7A)
    val Gradient = Brush.linearGradient(listOf(Indigo, Pink))
}

@Composable
fun CopyCutTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Brand.Primary,
            onPrimary = Color(0xFF14102E),
            background = Brand.Bg,
            surface = Brand.Surface,
            surfaceVariant = Brand.SurfaceHigh,
            surfaceContainer = Brand.Surface,
            surfaceContainerHigh = Brand.SurfaceHigh,
            surfaceContainerLow = Brand.Surface,
            onSurfaceVariant = Brand.Muted,
            outline = Brand.Outline,
            error = Brand.Danger,
        ),
        shapes = Shapes(small = RoundedCornerShape(10.dp), medium = RoundedCornerShape(16.dp), large = RoundedCornerShape(24.dp)),
        content = content,
    )
}

// Drawn here, not from an icon library: the app needs nine of them.
private fun icon(path: String): ImageVector =
    ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
        .addPath(addPathNodes(path), fill = SolidColor(Color.White)).build()

object Icons {
    val Back = icon("M20,11H7.83l5.59,-5.59L12,4l-8,8 8,8 1.41,-1.41L7.83,13H20v-2z")
    val Add = icon("M19,13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z")
    val Play = icon("M8,5v14l11,-7z")
    val Close = icon("M19,6.41L17.59,5 12,10.59 6.41,5 5,6.41 10.59,12 5,17.59 6.41,19 12,13.41 17.59,19 19,17.59 13.41,12z")
    val Music = icon("M12,3v10.55c-0.59,-0.34 -1.27,-0.55 -2,-0.55 -2.21,0 -4,1.79 -4,4s1.79,4 4,4 4,-1.79 4,-4V7h4V3h-6z")
    val Edit = icon("M3,17.25V21h3.75L17.81,9.94l-3.75,-3.75L3,17.25zM20.71,7.04c0.39,-0.39 0.39,-1.02 0,-1.41l-2.34,-2.34c-0.39,-0.39 -1.02,-0.39 -1.41,0l-1.83,1.83 3.75,3.75 1.83,-1.83z")
    val Delete = icon("M6,19c0,1.1 0.9,2 2,2h8c1.1,0 2,-0.9 2,-2V7H6v12zM19,4h-3.5l-1,-1h-5l-1,1H5v2h14V4z")
    val Check = icon("M9,16.17L4.83,12l-1.41,1.41L9,19 21,7l-1.41,-1.41z")
    val Sparkle = icon(
        "M19,9l1.25,-2.75L23,5l-2.75,-1.25L19,1l-1.25,2.75L15,5l2.75,1.25L19,9zM11.5,9.5L9,4 6.5,9.5 1,12l5.5,2.5L9,20l2.5,-5.5L17,12l-5.5,-2.5z" +
            "M19,15l-1.25,2.75L15,19l2.75,1.25L19,23l1.25,-2.75L23,19l-2.75,-1.25L19,15z",
    )
}

/** The CopyCut mark (the launcher icon's drawing): a copied frame behind a frame with a play triangle. */
@Composable
fun Logo(size: Dp, modifier: Modifier = Modifier) {
    Canvas(modifier.size(size).clip(RoundedCornerShape(size * 0.28f)).background(Brand.Gradient)) {
        val u = this.size.width / 48f // the mark on a 48-unit square
        val r = CornerRadius(3 * u)
        drawRoundRect(Color.White.copy(alpha = 0.45f), Offset(10 * u, 9 * u), Size(19 * u, 25 * u), r)
        drawRoundRect(Color.White, Offset(18 * u, 14 * u), Size(19 * u, 25 * u), r)
        drawPath(
            Path().apply { moveTo(24 * u, 21 * u); lineTo(24 * u, 32 * u); lineTo(33 * u, 26.5f * u); close() },
            Brand.Indigo,
        )
    }
}

/** The one main action of a screen. */
@Composable
fun GradientButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true, icon: ImageVector? = null) {
    Row(
        modifier.fillMaxWidth().height(54.dp).clip(RoundedCornerShape(16.dp))
            .then(if (enabled) Modifier.background(Brand.Gradient) else Modifier.background(Brand.SurfaceHigh))
            .clickable(enabled = enabled, onClick = onClick),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        val tint = if (enabled) Color.White else Brand.Muted
        if (icon != null) {
            Icon(icon, null, Modifier.size(20.dp), tint = tint)
            Spacer(Modifier.width(8.dp))
        }
        Text(text, color = tint, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
    }
}

/** A quieter action beside or under the main one. */
@Composable
fun SoftButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true, icon: ImageVector? = null) {
    Row(
        modifier.height(46.dp).clip(RoundedCornerShape(14.dp)).background(Brand.SurfaceHigh)
            .clickable(enabled = enabled, onClick = onClick).padding(horizontal = 16.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        val tint = if (enabled) Color.White else Brand.Muted
        if (icon != null) {
            Icon(icon, null, Modifier.size(18.dp), tint = if (enabled) Brand.Primary else Brand.Muted)
            Spacer(Modifier.width(8.dp))
        }
        Text(text, color = tint, fontWeight = FontWeight.Medium, fontSize = 14.sp)
    }
}

@Composable
fun RoundIcon(icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true, tint: Color = Color.White) {
    Box(
        modifier.size(40.dp).clip(CircleShape).background(Brand.SurfaceHigh).clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) { Icon(icon, label, Modifier.size(20.dp), tint = if (enabled) tint else Brand.Muted) }
}

@Composable
fun Pill(text: String, modifier: Modifier = Modifier, color: Color = Color.Black.copy(alpha = 0.45f)) {
    Text(
        text, modifier.clip(RoundedCornerShape(50)).background(color).padding(horizontal = 8.dp, vertical = 3.dp),
        color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.Medium,
    )
}

/** The top of a step in the create flow: back, the title, and where the user is in the three steps. */
@Composable
fun FlowBar(title: String, step: Int, onBack: () -> Unit, backEnabled: Boolean = true) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        RoundIcon(Icons.Back, "Back", onBack, enabled = backEnabled)
        Spacer(Modifier.width(12.dp))
        Text(title, Modifier.weight(1f), fontWeight = FontWeight.SemiBold, fontSize = 18.sp, maxLines = 1)
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
            for (i in 1..3) {
                Box(
                    Modifier.height(4.dp).width(if (i == step) 22.dp else 10.dp).clip(RoundedCornerShape(50))
                        .then(if (i <= step) Modifier.background(Brand.Gradient) else Modifier.background(Brand.Outline)),
                )
            }
        }
    }
}
