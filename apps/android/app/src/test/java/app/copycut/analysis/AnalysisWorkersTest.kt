package app.copycut.analysis

import org.junit.Assert.assertEquals
import org.junit.Test

class AnalysisWorkersTest {
    @Test fun scalesWithCpuAndQueueSize() {
        for (cores in listOf(1, 2, 4, 6, 8, 12)) {
            assertEquals((cores / 2).coerceIn(1, 4), analysisWorkers(20, cores, 5000, false, false))
        }
        assertEquals(0, analysisWorkers(0, 8, 5000, false, false))
        assertEquals(2, analysisWorkers(2, 8, 5000, false, false))
    }

    @Test fun limitsByAvailableMemoryAndWorkload() {
        assertEquals(1, analysisWorkers(20, 8, 5000, true, true))
        assertEquals(1, analysisWorkers(20, 8, -1, false, false))
        assertEquals(2, analysisWorkers(20, 8, 1600, false, false))
        assertEquals(4, analysisWorkers(20, 8, 1600, false, true))
    }
}
