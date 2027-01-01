package app.copycut.analysis

/** Conservative scheduling estimates, in MiB above Android's low-memory threshold.
 * Full analysis holds decoder buffers and source-resolution planes. Discovery uses scaled frames.
 */
internal fun analysisWorkers(
    count: Int,
    cores: Int,
    headroomMiB: Long,
    memoryPressure: Boolean,
    quick: Boolean,
): Int {
    if (count == 0) return 0
    if (memoryPressure) return 1
    val memorySlots = headroomMiB / if (quick) 384 else 640
    // Allow CPU time for frame conversion and inference, and bound simultaneous decoders.
    return minOf(count, cores / 2, memorySlots.coerceIn(1, 4).toInt()).coerceAtLeast(1)
}
