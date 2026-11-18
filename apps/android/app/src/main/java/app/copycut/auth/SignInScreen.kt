package app.copycut.auth

import android.app.Activity
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.credentials.exceptions.GetCredentialCancellationException
import com.google.firebase.auth.FirebaseAuthInvalidCredentialsException
import com.google.firebase.auth.FirebaseAuthInvalidUserException
import com.google.firebase.auth.FirebaseAuthUserCollisionException
import com.google.firebase.auth.FirebaseAuthWeakPasswordException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

private enum class Mode { SignIn, SignUp, Reset, Verify }

/** A plain-language message for a sign-in failure; null = nothing to show (user cancelled). */
internal fun signInMessage(e: Exception): String? = when (e) {
    is GetCredentialCancellationException -> null
    is FirebaseAuthWeakPasswordException -> "Choose a longer password (at least 6 characters)."
    is FirebaseAuthUserCollisionException -> "An account with this email already exists. Sign in instead."
    is FirebaseAuthInvalidUserException,
    is FirebaseAuthInvalidCredentialsException -> "Wrong email or password."
    else -> "Could not sign in. Check your connection and try again."
}

/** Sign in, create an account, reset a password, or continue with Google (ADR 0005). */
@Composable
fun SignInScreen(auth: Auth, onSignedIn: () -> Unit) {
    var mode by remember { mutableStateOf(Mode.SignIn) }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val activity = LocalContext.current as Activity

    fun run(action: suspend () -> SignIn?) {
        busy = true
        message = null
        scope.launch {
            try {
                when (action()) {
                    SignIn.Done -> onSignedIn()
                    SignIn.VerifyEmail -> mode = Mode.Verify
                    null -> Unit
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                message = signInMessage(e)
            } finally {
                busy = false
            }
        }
    }

    Surface(color = MaterialTheme.colorScheme.background, modifier = Modifier.fillMaxSize()) {
        Column(
            Modifier.fillMaxSize().padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp, androidx.compose.ui.Alignment.CenterVertically),
        ) {
            Text("CopyCut", style = MaterialTheme.typography.headlineMedium)
            when (mode) {
                Mode.Verify -> {
                    Text("We sent a link to $email. Open it, then come back and tap Continue.")
                    Button({ run { auth.checkVerified() } }, Modifier.fillMaxWidth(), !busy) { Text("Continue") }
                    TextButton({ run { auth.resendVerification(); message = "Sent again."; null } }, enabled = !busy) {
                        Text("Send the link again")
                    }
                    TextButton({ auth.signOut(); mode = Mode.SignIn }) { Text("Use another account") }
                }
                Mode.Reset -> {
                    EmailField(email) { email = it }
                    Button(
                        { run { auth.resetPassword(email.trim()); message = "Check your inbox for a reset link."; null } },
                        Modifier.fillMaxWidth(), !busy && email.isNotBlank(),
                    ) { Text("Send reset link") }
                    TextButton({ mode = Mode.SignIn }) { Text("Back to sign in") }
                }
                Mode.SignIn, Mode.SignUp -> {
                    EmailField(email) { email = it }
                    OutlinedTextField(
                        password, { password = it }, Modifier.fillMaxWidth(), label = { Text("Password") },
                        singleLine = true, visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    )
                    val ready = !busy && email.isNotBlank() && password.isNotEmpty()
                    if (mode == Mode.SignIn) {
                        Button({ run { auth.signIn(email.trim(), password) } }, Modifier.fillMaxWidth(), ready) {
                            Text("Sign in")
                        }
                        TextButton({ mode = Mode.Reset }) { Text("Forgot password?") }
                        TextButton({ mode = Mode.SignUp }) { Text("New here? Create an account") }
                    } else {
                        Button({ run { auth.signUp(email.trim(), password) } }, Modifier.fillMaxWidth(), ready) {
                            Text("Create account")
                        }
                        TextButton({ mode = Mode.SignIn }) { Text("Have an account? Sign in") }
                    }
                    OutlinedButton({ run { auth.signInWithGoogle(activity) } }, Modifier.fillMaxWidth(), !busy) {
                        Text("Continue with Google")
                    }
                }
            }
            message?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }
}

@Composable
private fun EmailField(value: String, onChange: (String) -> Unit) {
    OutlinedTextField(
        value, onChange, Modifier.fillMaxWidth(), label = { Text("Email") }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
    )
}
