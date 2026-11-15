plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "app.aurashot"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.aurashot"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }

    buildTypes {
        debug {
            // Local development only: the API on the host machine, seen from the emulator.
            // The dev token is not a secret; the API accepts it only with dev auth switched on.
            buildConfigField("String", "API_BASE", "\"http://10.0.2.2:8000\"")
            buildConfigField("String", "DEV_TOKEN", "\"dev:android\"")
        }
        release {
            // Real sign-in (ID token + Play Integrity) is not wired yet: release has no endpoint.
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
    implementation(libs.kotlinx.coroutines.android)
    testImplementation(libs.junit)
    testImplementation(libs.org.json) // org.json is part of Android; plain JVM tests need the jar
    debugImplementation(libs.androidx.compose.ui.tooling)
}
