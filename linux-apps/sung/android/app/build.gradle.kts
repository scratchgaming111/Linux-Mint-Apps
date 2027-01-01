plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.sung.player.plus"
    compileSdk = 37
    buildToolsVersion = "37.0.0"

    defaultConfig {
        applicationId = "com.sung.player.plus"
        minSdk = 37
        targetSdk = 37
        versionCode = 5
        versionName = "2.0.0"
        buildConfigField("String", "DEFAULT_PC_SYNC_URL", "\"http://192.168.0.147:8766\"")
        buildConfigField("String", "TARGET_DEVICE", "\"Google Pixel 10 (arm64-v8a / Android 17)\"")

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ""
        }
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2026.06.01")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    implementation("androidx.activity:activity-compose:1.12.4")
    implementation("androidx.core:core-ktx:1.17.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.10.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.10.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.10.0")

    // Media3 ExoPlayer + Background MediaSessionService
    implementation("androidx.media3:media3-exoplayer:1.9.5")
    implementation("androidx.media3:media3-session:1.9.5")
    implementation("androidx.media3:media3-common:1.9.5")
    implementation("androidx.media3:media3-datasource-okhttp:1.9.5")

    // Networking (Innertube + Subsonic + Jellyfin + Spotify/spotDL + LRCLib + PC Sync)
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")

    // Palette extraction for cover-driven Now Playing glow & accent
    implementation("androidx.palette:palette-ktx:1.0.0")
}
