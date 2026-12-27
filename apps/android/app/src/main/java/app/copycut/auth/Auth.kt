package app.copycut.auth

import android.app.Activity
import android.content.Context
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import app.copycut.BuildConfig
import app.copycut.data.Credentials
import com.google.android.gms.tasks.Task
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.appcheck.FirebaseAppCheck
import com.google.firebase.appcheck.playintegrity.PlayIntegrityAppCheckProviderFactory
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.FirebaseUser
import com.google.firebase.auth.GoogleAuthProvider
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine

/** What signing in led to. */
sealed interface SignIn {
    data object Done : SignIn
    data object VerifyEmail : SignIn // email + password: the address is not verified yet
}

/**
 * Firebase Authentication (ADR 0005): email + password (Firebase sends the verification and
 * password-reset emails; the app never stores passwords) and Google sign-in through Credential
 * Manager. App Check uses Play Integrity. Settings come from local.properties via BuildConfig;
 * without them [configured] is false and debug builds keep the dev token.
 */
class Auth(context: Context) {
    val configured: Boolean = BuildConfig.FIREBASE_APP_ID.isNotEmpty() && !BuildConfig.ON_PHONE

    private val auth: FirebaseAuth? = if (!configured) null else {
        val options = FirebaseOptions.Builder()
            .setProjectId(BuildConfig.FIREBASE_PROJECT_ID)
            .setApplicationId(BuildConfig.FIREBASE_APP_ID)
            .setApiKey(BuildConfig.FIREBASE_API_KEY)
            .build()
        val app = FirebaseApp.getApps(context).firstOrNull()
            ?: FirebaseApp.initializeApp(context, options)
        if (!BuildConfig.DEBUG) { // Play Integrity needs a Play-installed build; debug skips it
            FirebaseAppCheck.getInstance(app)
                .installAppCheckProviderFactory(PlayIntegrityAppCheckProviderFactory.getInstance())
        }
        FirebaseAuth.getInstance(app)
    }

    private fun firebase(): FirebaseAuth = checkNotNull(auth) { "Firebase is not configured" }

    /** Signed in, and allowed in: Google accounts are verified, email ones must verify first. */
    val ready: Boolean get() = auth?.currentUser?.let(::verified) == true

    private fun verified(user: FirebaseUser): Boolean =
        user.isEmailVerified || user.providerData.any { it.providerId == GoogleAuthProvider.PROVIDER_ID }

    suspend fun signUp(email: String, password: String): SignIn {
        val user = firebase().createUserWithEmailAndPassword(email, password).await().user
        user?.sendEmailVerification()?.await()
        return SignIn.VerifyEmail
    }

    suspend fun signIn(email: String, password: String): SignIn {
        val user = firebase().signInWithEmailAndPassword(email, password).await().user
        return if (user != null && verified(user)) SignIn.Done else SignIn.VerifyEmail
    }

    /** After the user tapped the link in the email: refresh and check again. */
    suspend fun checkVerified(): SignIn {
        val user = firebase().currentUser ?: return SignIn.VerifyEmail
        user.reload().await()
        return if (firebase().currentUser?.let(::verified) == true) SignIn.Done else SignIn.VerifyEmail
    }

    suspend fun resendVerification() {
        firebase().currentUser?.sendEmailVerification()?.await()
    }

    suspend fun resetPassword(email: String) {
        firebase().sendPasswordResetEmail(email).await()
    }

    /** Google sign-in: Credential Manager shows the account chooser; Firebase signs in with it. */
    suspend fun signInWithGoogle(activity: Activity): SignIn {
        val option = GetGoogleIdOption.Builder()
            .setServerClientId(BuildConfig.GOOGLE_WEB_CLIENT_ID)
            .setFilterByAuthorizedAccounts(false)
            .build()
        val request = GetCredentialRequest.Builder().addCredentialOption(option).build()
        val credential = CredentialManager.create(activity).getCredential(activity, request).credential
        check(credential is CustomCredential &&
            credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL) {
            "Google sign-in returned no account"
        }
        val idToken = GoogleIdTokenCredential.createFrom(credential.data).idToken
        firebase().signInWithCredential(GoogleAuthProvider.getCredential(idToken, null)).await()
        return SignIn.Done
    }

    fun signOut() {
        auth?.signOut()
    }

    /** The headers every API call carries: a fresh ID token and an App Check token. */
    val credentials: Credentials = object : Credentials {
        override suspend fun headers(): Map<String, String> {
            val user = checkNotNull(firebase().currentUser) { "Not signed in" }
            val idToken = checkNotNull(user.getIdToken(false).await().token) { "No sign-in token" }
            val headers = mapOf("Authorization" to "Bearer $idToken")
            // debug builds talk to a local dev API with App Check off (refused outside dev)
            if (BuildConfig.DEBUG) return headers
            val appCheck = FirebaseAppCheck.getInstance(firebase().app).getAppCheckToken(false).await()
            return headers + ("X-Firebase-AppCheck" to appCheck.token)
        }
    }
}

/** Play services Task → coroutine (avoids another dependency for one helper). */
internal suspend fun <T> Task<T>.await(): T = suspendCancellableCoroutine { cont ->
    addOnCompleteListener { task ->
        val error = task.exception
        if (error != null) cont.resumeWithException(error)
        else if (task.isCanceled) cont.cancel()
        else cont.resume(task.result)
    }
}
