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
    val vm: EditorViewModel = viewModel(factory = viewModelFactory { initializer { EditorViewModel(api) } })
    var account by remember { mutableStateOf(false) }
    EditorScreen(vm, onAccount = if (auth.configured) ({ account = true }) else null)
    if (account) {
        AccountDialog(
            onSignOut = { auth.signOut(); account = false; signedIn = false },
            onDeleted = { auth.signOut(); account = false; signedIn = false },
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
