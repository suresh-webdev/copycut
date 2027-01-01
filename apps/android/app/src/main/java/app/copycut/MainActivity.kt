package app.copycut

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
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
import app.copycut.ui.CopyCutTheme
import app.copycut.templates.templateName
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import app.copycut.editor.EditorViewModel
import app.copycut.editor.ExportStatus
import app.copycut.editor.PreviewStatus
import app.copycut.editor.OwnVideos
import app.copycut.editor.PhoneReels
import app.copycut.analysis.CutoutMaker
import android.media.MediaExtractor
import android.media.MediaFormat
import app.copycut.media.saveToMovies
import app.copycut.templates.PREVIEW_SHORT_SIDE
import app.copycut.templates.renderOnPhone
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import app.copycut.media.exportWithPieces
import app.copycut.media.piecesFor
import app.copycut.media.previewWithPieces
import java.io.File
import java.util.UUID
import android.net.Uri
import androidx.compose.ui.platform.LocalContext
import org.json.JSONObject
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
        setContent { CopyCutTheme { AppRoot(auth) } }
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
    val downloads: app.copycut.delivery.OfflineAssets = viewModel()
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
    val reels: ReelsViewModel = viewModel()
    val phone = remember {
        object : PhoneReels {
            override fun open(reelId: String): Pair<JSONObject, String>? {
                val reel = reels.find(reelId) ?: return null
                return reels.project(reelId)?.let { it to reel.uri }
            }

            override fun save(reelId: String, project: JSONObject) {
                reels.find(reelId)?.let { reels.add(it, project) }
            }

            override suspend fun preview(reelId: String, project: JSONObject, out: File) {
                val reel = reels.find(reelId) ?: error("no such Reel")
                renderOnPhone(context, project, reel.templateId, out, PREVIEW_SHORT_SIDE)
            }

            override suspend fun recut(reelId: String, project: JSONObject): JSONObject = withContext(Dispatchers.IO) {
                val copy = JSONObject(project.toString())
                if (CutoutMaker(context).fill(copy) { _, _ -> }.first > 0) copy else project
            }

            override fun templateMusic(reelId: String): Boolean =
                reels.find(reelId)?.let { context.assets.list("music").orEmpty().contains("${it.templateId}.m4a") } ?: false

            override fun usableMusic(uri: String): Boolean = runCatching {
                val extractor = MediaExtractor()
                try {
                    extractor.setDataSource(context, Uri.parse(uri), null)
                    (0 until extractor.trackCount).any { extractor.getTrackFormat(it).getString(MediaFormat.KEY_MIME) == MediaFormat.MIMETYPE_AUDIO_AAC }
                } finally {
                    extractor.release()
                }
            }.getOrDefault(false)

            override suspend fun export(reelId: String, project: JSONObject, side: Int, progress: (String) -> Unit): String {
                val reel = reels.find(reelId) ?: error("no such Reel")
                val out = File(context.cacheDir, "export-${UUID.randomUUID()}.mp4")
                try {
                    withContext(Dispatchers.IO) {
                        suspend fun write(compat: Boolean) {
                            renderOnPhone(context, project, reel.templateId, out, side, compat) { n, total ->
                                progress((if (compat) "Retrying" else "Exporting") + " · ${side}p · ${n * 99 / total}%")
                            }
                        }
                        try {
                            write(false)
                        } catch (e: kotlinx.coroutines.CancellationException) {
                            throw e
                        } catch (e: Exception) {
                            write(true)
                        }
                    }
                    val saved = withContext(Dispatchers.IO) { saveToMovies(context, out, "CopyCut-${reel.templateId}-${System.currentTimeMillis()}.mp4") }
                    reels.add(reel.copy(uri = saved.toString()), reels.project(reelId) ?: project)
                    return "Saved · ${side}p · " + app.copycut.templates.formatMB(out.length())
                } finally {
                    out.delete()
                }
            }
        }
    }
    val editor: EditorViewModel = viewModel(
        factory = viewModelFactory {
            initializer { if (BuildConfig.ON_PHONE) EditorViewModel(api, phone = phone) else EditorViewModel(api, own) }
        },
    )
    val templates: TemplatesViewModel = viewModel(
        factory = viewModelFactory {
            initializer { TemplatesViewModel(this[APPLICATION_KEY]!!, api, library.entries, library::markUsed, reels::add) }
        },
    )
    val making by templates.state.collectAsState()
    val editing by editor.state.collectAsState()
    val busy = making.making != null || making.selecting
    if (BuildConfig.ON_PHONE) {
        val working = busy || making.indexing || editing.preview == PreviewStatus.Rendering || editing.export == ExportStatus.Rendering
        LaunchedEffect(working) { WorkService.set(context, working) }
    }
    // Home, the three-step create flow, and the editor opened on one Reel: no tabs, back leads home.
    var screen by rememberSaveable { mutableStateOf("home") }
    var account by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val nameOf = { id: String -> templateName(making.templates.firstOrNull { it.id == id }?.style.orEmpty(), id) }
    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        val insets = Modifier.statusBarsPadding().navigationBarsPadding()
        when (screen) {
            "home" -> ReelsScreen(
                reels, templates, nameOf,
                work = making.work,
                working = if (busy) making.progress ?: "Working…" else null,
                onNew = { if (!busy) templates.choose(null); screen = "create" },
                onEdit = { editor.openReel(it.id); screen = "editor" },
                modifier = insets,
            )
            "create" -> TemplatesScreen(
                templates, library,
                onProject = { id -> if (BuildConfig.ON_PHONE) editor.openReel(id) else editor.open(id); screen = "editor" },
                onClose = { screen = "home" },
                modifier = insets,
            )
            else -> {
                BackHandler { screen = "home" }
                EditorScreen(editor, onAccount = if (auth.configured) ({ account = true }) else null, onBack = { screen = "home" })
            }
        }
    }
    if (account) {
        AccountDialog(
            onSignOut = { editor.discardPiecePreview(); auth.signOut(); account = false; signedIn = false },
            onDeleted = {
                editor.discardPiecePreview()
                scope.launch { library.deleteAll(); templates.clearIndex() }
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
