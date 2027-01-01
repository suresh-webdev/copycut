package app.copycut.templates

/** Weighted overall completion and a measured estimate for the current stage only.
 * Different stages have different units, so never project scan speed onto encoding. */
data class WorkProgress(val percent: Int, val secondsLeft: Long? = null, val overall: Boolean = false) {
    private val scope get() = if (overall) "left" else "left in this step"

    fun withRemaining(laterSeconds: Long): WorkProgress =
        WorkProgress(percent, secondsLeft?.plus(laterSeconds), overall = true)

    val estimate: String get() = when {
        secondsLeft == null -> "Estimating time…"
        secondsLeft == 0L -> "Finishing this step…"
        secondsLeft < 60 -> "About $secondsLeft s $scope"
        else -> "About ${secondsLeft / 60} min ${secondsLeft % 60} s $scope"
    }
}

internal class WorkStage(
    private val start: Int,
    private val end: Int,
    private val startedNs: Long = System.nanoTime(),
) {
    fun at(done: Long, total: Long, nowNs: Long = System.nanoTime()): WorkProgress {
        if (done <= 0 || total <= 0) return WorkProgress(start)
        if (done >= total) return WorkProgress(end, 0)
        val elapsed = (nowNs - startedNs) / 1e9
        val seconds = if (elapsed < 0.5) null else kotlin.math.ceil(elapsed * (total - done) / done).toLong()
        return WorkProgress(start + ((end - start) * done / total).toInt(), seconds)
    }
}
