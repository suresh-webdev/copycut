package app.aurashot

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import app.aurashot.editor.EditorScreen
import app.aurashot.editor.EditorTheme

// Phase 3 so far: the guided editor on a server-side sample project. Still to come before it:
// template picker → media import (proxies + EXIF strip on device) → upload selected intervals.
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { EditorTheme { EditorScreen() } }
    }
}
