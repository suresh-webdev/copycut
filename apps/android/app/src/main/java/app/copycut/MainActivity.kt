package app.copycut

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import app.copycut.auth.Auth
import app.copycut.auth.SignInScreen
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import app.copycut.data.DevCredentials
import app.copycut.editor.EditorScreen
import app.copycut.editor.EditorTheme
import app.copycut.editor.EditorViewModel
import app.copycut.editor.OwnVideos
import app.copycut.media.exportWithPieces
import app.copycut.media.piecesFor
import app.copycut.media.previewWithPieces
import java.io.File
import java.util.UUID
import android.net.Uri
import androidx.compose.ui.platform.LocalContext
import org.json.JSONObject
import app.copycut.media.LibraryScreen
import app.copycut.media.LibraryViewModel
import app.copycut.media.ReelsScreen
import app.copycut.media.ReelsViewModel
import app.copycut.templates.TemplatesScreen
import app.copycut.templates.TemplatesViewModel
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val auth = Auth(applicationContext)
        setContent { EditorTheme { AppRoot(auth) } }
    }
}

/**
 * Sign-in first (ADR 0005), then the editor. Without Firebase settings (a debug build on a fresh
 * checkout) the app uses the local API's dev token and skips sign-in.
 */
@Composable
private fun AppRoot(auth: Auth) {
    var signedIn by remember { mutableStateOf(!auth.configured || auth.ready) }
    if (!signedIn) {
        SignInScreen(auth) { signedIn = true }
        return
    }
    val api = remember {
        ApiClient(
            BuildConfig.API_BASE,
            if (auth.configured) auth.credentials else DevCredentials(BuildConfig.DEV_TOKEN),
        )
    }
    val library: LibraryViewModel = viewModel(
        factory = viewModelFactory { initializer { LibraryViewModel(this[APPLICATION_KEY]!!, api) } },
    )
    val context = LocalContext.current.applicationContext
    val own = remember {
        object : OwnVideos {
            private fun resolve(key: String): Uri? =
                library.entries.value.firstOrNull { it.profileKey == key }?.uri?.let(Uri::parse)

            override fun covers(project: JSONObject): Boolean =
                piecesFor(project).let { p -> p.isNotEmpty() && p.all { resolve(it.key) != null } }

            override suspend fun export(projectId: String, project: JSONObject): Uri =
                exportWithPieces(context, api, projectId, project, ::resolve)

            override suspend fun preview(projectId: String, version: Int, project: JSONObject): File {
                val output = File(context.cacheDir, "piece-preview-${UUID.randomUUID()}.mp4")
                previewWithPieces(context, api, projectId, version, project, output, ::resolve)
                return output
            }
        }
    }
    val editor: EditorViewModel = viewModel(factory = viewModelFactory { initializer { EditorViewModel(api, own) } })
    val reels: ReelsViewModel = viewModel()
    val templates: TemplatesViewModel = viewModel(
        factory = viewModelFactory {
            initializer { TemplatesViewModel(this[APPLICATION_KEY]!!, api, library.entries, library::markUsed, reels::add) }
        },
    )
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var account by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    Scaffold(
        bottomBar = {
            NavigationBar {
                listOf("My Reels", "My videos", "Templates", "Editor").forEachIndexed { i, name ->
                    NavigationBarItem(tab == i, { tab = i }, icon = {}, label = { Text(name) })
                }
            }
        },
    ) { padding ->
        Box(Modifier.padding(padding)) {
            when (tab) {
                0 -> ReelsScreen(reels, onNew = { tab = 2 }, Modifier.statusBarsPadding())
                1 -> LibraryScreen(library, Modifier.statusBarsPadding())
                2 -> TemplatesScreen(
                    templates,
                    onProject = { id -> editor.open(id); tab = 3 },
                    onAddVideos = { tab = 1 },
                    Modifier.statusBarsPadding(),
                )
                else -> EditorScreen(editor, onAccount = if (auth.configured) ({ account = true }) else null)
            }
        }
    }
    if (account) {
        AccountDialog(
            onSignOut = { editor.discardPiecePreview(); auth.signOut(); account = false; signedIn = false },
            onDeleted = {
                editor.discardPiecePreview()
                scope.launch { library.deleteAll() }
                auth.signOut(); account = false; signedIn = false
            },
            onDismiss = { account = false },
            api = api,
        )
    }
}

@Composable
private fun AccountDialog(api: ApiClient, onSignOut: () -> Unit, onDeleted: () -> Unit, onDismiss: () -> Unit) {
    var confirm by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(if (confirm) "Delete your account?" else "Account") },
        text = {
            Text(
                error ?: if (confirm) {
                    "Your account and projects are deleted from our server. Videos stay in your " +
                        "phone's gallery; CopyCut's copies and analysis on this phone are deleted too."
                } else {
                    "Sign out, or delete your account and everything CopyCut keeps for it."
                },
            )
        },
        confirmButton = {
            if (confirm) {
                TextButton({
                    scope.launch {
                        try {
                            api.deleteAccount()
                            onDeleted()
                        } catch (e: ApiException) {
                            error = e.message
                        }
                    }
                }) { Text("Delete") }
            } else {
                TextButton(onSignOut) { Text("Sign out") }
            }
        },
        dismissButton = {
            if (confirm) TextButton(onDismiss) { Text("Cancel") }
            else TextButton({ confirm = true }) { Text("Delete account") }
        },
    )
}
