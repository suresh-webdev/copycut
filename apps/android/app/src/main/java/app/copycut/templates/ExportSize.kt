package app.copycut.templates

import kotlin.math.roundToInt
import java.util.Locale

internal data class ExportSize(val width: Int, val height: Int) {
    val side get() = minOf(width, height)
    val bitrate get() = when {
        side <= 540 -> 4_000_000
        side <= 720 -> 8_000_000
        side <= 1080 -> 20_000_000
        else -> 45_000_000
    }
    fun estimate(durationMs: Long, audio: Boolean): String =
        formatMB(((bitrate + if (audio) 160_000 else 0) * durationMs) / 8000L)
}

internal fun formatMB(bytes: Long) = String.format(Locale.US, "%.1f MB", bytes / 1_000_000.0)

internal fun exportSize(width: Int, height: Int, side: Int): ExportSize {
    require(width > 0 && height > 0 && side > 0)
    val scale = side.toDouble() / minOf(width, height)
    fun even(px: Int) = (px * scale / 2).roundToInt() * 2
    return ExportSize(even(width), even(height))
}
