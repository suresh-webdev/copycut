package app.copycut.editor

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PiecePreviewRequestTest {
    @Test
    fun onlyTheActiveRequestForTheCurrentProjectAndEditCanPlay() {
        val request = PiecePreviewRequest("project-a", 4)
        val current = EditorUiState(projectId = "project-a", version = 4)
        assertTrue(request.accepts(request, current))
        assertFalse(request.accepts(request, current.copy(version = 5)))
        assertFalse(request.accepts(request, current.copy(projectId = "project-b")))
        assertFalse(request.accepts(null, current))
        assertFalse(request.accepts(PiecePreviewRequest("project-a", 4), current))
    }
}
