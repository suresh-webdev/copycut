package app.copycut.auth

import androidx.credentials.exceptions.GetCredentialCancellationException
import app.copycut.data.ApiClient
import app.copycut.data.ApiException
import app.copycut.data.Credentials
import app.copycut.data.DevCredentials
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test

class SignInTest {
    @Test
    fun cancellingGoogleSignInShowsNothing() {
        assertNull(signInMessage(GetCredentialCancellationException()))
    }

    @Test
    fun otherFailuresGetAPlainMessage() {
        assertEquals(
            "Could not sign in. Check your connection and try again.",
            signInMessage(IllegalStateException("network")),
        )
    }

    @Test
    fun devCredentialsSendTheDevToken() = runBlocking {
        assertEquals(mapOf("Authorization" to "Bearer dev:android"), DevCredentials("dev:android").headers())
    }

    @Test
    fun aFailedSignInTokenBecomesAReadableError() {
        val broken = object : Credentials {
            override suspend fun headers(): Map<String, String> = error("token expired")
        }
        val api = ApiClient("http://127.0.0.1:9", broken)
        val e = assertThrows(ApiException::class.java) { runBlocking { api.headers() } }
        assertEquals("Please sign in again.", e.message)
    }
}
