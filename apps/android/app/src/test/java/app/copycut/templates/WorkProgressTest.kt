package app.copycut.templates

import org.junit.Assert.assertEquals
import org.junit.Test

class WorkProgressTest {
    @Test fun estimatesFromThroughputAndReservesCompletionForSave() {
        val render = WorkStage(55, 98, 0)
        assertEquals(WorkProgress(55), render.at(0, 0, 0))
        assertEquals(WorkProgress(55), render.at(1, 100, 10_000_000))
        assertEquals(WorkProgress(76, 10), render.at(50, 100, 10_000_000_000))
        assertEquals(WorkProgress(98, 0), render.at(100, 100, 20_000_000_000))
    }

    @Test fun overallEstimateAddsFutureStagesOnce() {
        val phase = WorkStage(2, 43, 0)
        assertEquals("Estimating time…", phase.at(0, 5, 0).withRemaining(55).estimate)
        assertEquals("About 1 min 3 s left", phase.at(1, 5, 2_000_000_000).withRemaining(55).estimate)
        assertEquals("About 55 s left", phase.at(5, 5, 10_000_000_000).withRemaining(55).estimate)
    }

    @Test fun progressNeverDecreasesDuringAStage() {
        val stage = WorkStage(2, 43, 0)
        val values = (0L..200).map { stage.at(it, 199, it * 20_000_000).percent }
        assertEquals(values.sorted(), values)
        assertEquals(43, values.last())
    }
}
