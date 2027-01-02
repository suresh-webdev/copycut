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

if (providers.gradleProperty("wifiInstaller").orNull == "true") layout.buildDirectory.set(file("build/wifi-build"))

val bundledLegal = tasks.register<Sync>("bundleLegal") {
    from("../../..") { include("LICENSE") }
    into(layout.buildDirectory.dir("generated/legal"))
}
val bundledTemplates = tasks.register<Copy>("bundleTemplates") {
    from("../../../templates") { include("*.json", "*.npz") } // each template and its reference vectors
    into(layout.buildDirectory.dir("generated/content/templates"))
}
// The looks model (`python -m copycut_analyzer.phone_looks export build/phone-models/looks.onnx`,
// 177 MB, not in git) rides inside the app until there is a download step. Without the file the
// app is built without it and fills templates without looking at the pictures.
val wifiCatalog = file("../../../build/wifi/catalog")
val wifiInstaller = providers.gradleProperty("wifiInstaller").orNull == "true"
val smallInstaller = wifiInstaller || providers.gradleProperty("smallInstaller").orNull == "true"
if (wifiInstaller) {
    check(wifiCatalog.resolve("downloads.json").isFile && wifiCatalog.resolve("local.crt").isFile) {
        "Run tools/wifi_assets.py prepare before building the Wi-Fi test APK"
    }
}
val modelDir = file("../../../build/phone-models")
val modelFiles = listOf("looks.onnx", "cutouts/enc.onnx", "cutouts/first.onnx", "cutouts/track.onnx")
tasks.register<Zip>("modelPack") {
    from(modelDir) { include(modelFiles) }
    archiveFileName.set("copycut-models.zip")
    destinationDirectory.set(file("../../../build/apk"))
    doFirst { check(modelFiles.all { modelDir.resolve(it).isFile }) }
}
val bundledModels = tasks.register<Sync>("bundleModels") {
    from("../../../build/phone-models") { include("looks.onnx", "cutouts/*.onnx") }
    into(layout.buildDirectory.dir("generated/ai/models"))
}
// Each template's own sound (owner, 2026-12-27: a Reel takes its template's audio unless the user
// changes it): `make template-audio` takes it from the local reference videos into build/, which
// is not in git. The audio is its makers': a build for the Play Store needs the rights settled.
val bundledMusic = tasks.register<Copy>("bundleMusic") {
    from("../../../build/template-audio") { include("*.m4a") }
    into(layout.buildDirectory.dir("generated/content/music"))
}
tasks.named("preBuild") {
    dependsOn(bundledTemplates, bundledMusic, bundledLegal)
    if (!smallInstaller) dependsOn(bundledModels)
}

// Refresh private debug previews when the reference files or generation script change.
val previewScript = rootProject.file("tools/previews.sh")
val previewDir = file("../../../build/template-previews")
val references = file("../../../templates/videos")
val debugPreviews = tasks.register<Exec>("debugPreviews") {
    inputs.file(previewScript)
    inputs.files(fileTree("../../../templates") { include("*.json", "videos/*.mp4") })
    outputs.dir(previewDir)
    commandLine("bash", previewScript.absolutePath)
    onlyIf { references.isDirectory }
}
val wifiAssets = tasks.register<Sync>("wifiAssets") {
    dependsOn(debugPreviews)
    from(previewDir) { include("*.jpg") }
    from(wifiCatalog) { include("downloads.json", "local.crt", "director.token") }
    into(layout.buildDirectory.dir("generated/wifi"))
}
tasks.matching { it.name == "mergeDebugAssets" }.configureEach {
    if (wifiInstaller) dependsOn(wifiAssets) else dependsOn(debugPreviews)
}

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
        // The model runtime is 26-45 MB for each processor type; phones (and this project's
        // emulator) are arm64, and the models are too heavy for 32-bit phones anyway.
        ndk { abiFilters += "arm64-v8a" }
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
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/legal"))
    sourceSets["main"].assets.srcDir("../../../engine/renderer/src/fonts")
    // The built-in templates (owner, 2026-12-27: every template's JSON ships inside the app, so the
    // list needs no server): one copy, taken from the repo's templates/ at build time.
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/content"))
    if (!smallInstaller) sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/ai"))
    if (wifiInstaller) sourceSets["debug"].assets.srcDir(layout.buildDirectory.dir("generated/wifi"))
    else sourceSets["debug"].assets.srcDir(previewDir)
    // Stream compressed weights to private storage on first use. Keep video assets seekable.
    androidResources { noCompress += listOf("m4a") }
    packaging { jniLibs.useLegacyPackaging = true }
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
