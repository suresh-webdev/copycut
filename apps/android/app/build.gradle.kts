import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

// Firebase project settings (ADR 0005) come from the git-ignored local.properties, never the repo:
// firebase.projectId, firebase.appId, firebase.apiKey, firebase.webClientId (Google sign-in).
// Unset (e.g. a fresh checkout): debug builds keep the dev token against the local API.
val local = Properties().apply {
    rootProject.file("local.properties").takeIf { it.isFile }?.inputStream()?.use { load(it) }
}
fun firebase(key: String): String = "\"" + local.getProperty("firebase.$key", "") + "\""

val bundledTemplates = tasks.register<Copy>("bundleTemplates") {
    from("../../../templates") { include("*.json") }
    into(layout.buildDirectory.dir("generated/bundled/templates"))
}
tasks.named("preBuild") { dependsOn(bundledTemplates) }

android {
    namespace = "app.copycut"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.copycut"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        // Owner, 2026-12-27: the base version runs on the phone alone first: no sign-in, no server,
        // no online sync. The server paths stay in the code until the phone path replaces them.
        buildConfigField("boolean", "ON_PHONE", "true")
        buildConfigField("String", "FIREBASE_PROJECT_ID", firebase("projectId"))
        buildConfigField("String", "FIREBASE_APP_ID", firebase("appId"))
        buildConfigField("String", "FIREBASE_API_KEY", firebase("apiKey"))
        buildConfigField("String", "GOOGLE_WEB_CLIENT_ID", firebase("webClientId"))
    }

    buildTypes {
        debug {
            // Local development only: the API on the host machine, seen from the emulator.
            // The dev token is not a secret; the API accepts it only with dev auth switched on.
            buildConfigField("String", "API_BASE", "\"http://10.0.2.2:8000\"")
            buildConfigField("String", "DEV_TOKEN", "\"dev:android\"")
        }
        release {
            // Firebase sign-in + App Check (ADR 0005); the endpoint is set when deployed.
            buildConfigField("String", "API_BASE", "\"\"")
            buildConfigField("String", "DEV_TOKEN", "\"\"")
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    // The web renderer's own font files and their OFL licences: one copy, so both renderers set
    // text with the same faces (render/Text.kt names them as lib/fonts.ts does).
    sourceSets["main"].assets.srcDir("../../../engine/renderer/src/fonts")
    // The built-in templates (owner, 2026-12-27: every template's JSON ships inside the app, so the
    // list needs no server): one copy, taken from the repo's templates/ at build time.
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/bundled"))
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.media3.exoplayer)
    implementation(libs.androidx.media3.ui)
    implementation(libs.androidx.media3.transformer) // on-device analysis proxies (ADR 0005)
    implementation(libs.androidx.media3.effect)
    implementation(libs.androidx.media3.muxer) // the Muxer interface, to drop all metadata
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.onnxruntime.android) // runs the analysis models on the phone (ADR 0006)
    implementation(platform(libs.firebase.bom))
    implementation(libs.firebase.auth)
    implementation(libs.firebase.appcheck.playintegrity)
    implementation(libs.androidx.credentials)
    implementation(libs.androidx.credentials.play.services)
    implementation(libs.googleid)
    testImplementation(libs.junit)
    testImplementation(libs.org.json) // org.json is part of Android; plain JVM tests need the jar
    debugImplementation(libs.androidx.compose.ui.tooling)
}
