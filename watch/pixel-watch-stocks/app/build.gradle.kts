import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

fun loadDotEnv(file: File): Map<String, String> {
    val result = mutableMapOf<String, String>()
    if (!file.exists()) return result
    file.readLines().forEach { rawLine ->
        val line = rawLine.trim()
        if (line.isEmpty() || line.startsWith("#")) return@forEach
        val idx = line.indexOf('=')
        if (idx <= 0) return@forEach
        val key = line.substring(0, idx).trim()
        var value = line.substring(idx + 1).trim()
        if ((value.startsWith("\"") && value.endsWith("\"")) ||
            (value.startsWith("'") && value.endsWith("'"))
        ) {
            if (value.length >= 2) {
                value = value.substring(1, value.length - 1)
            }
        }
        result[key] = value
    }
    return result
}

val dotEnv = buildMap {
    listOf(
        rootProject.file(".env"),
        rootProject.projectDir.parentFile.resolve(".env"),
        rootProject.projectDir.parentFile.resolve("Project.env"),
        rootProject.projectDir.parentFile.parentFile.resolve(".env"),
        rootProject.projectDir.parentFile.parentFile.resolve("Project.env")
    ).forEach { file ->
        loadDotEnv(file).forEach { (k, v) ->
            if (v.isNotBlank() || !containsKey(k)) put(k, v)
        }
    }
}

fun envOrProp(key: String, defaultValue: String = ""): String {
    val fromEnv = System.getenv(key)
    if (!fromEnv.isNullOrBlank()) return fromEnv.trim()
    return dotEnv[key] ?: defaultValue
}

fun quoteForBuildConfig(value: String): String {
    val escaped = value
        .replace("\\", "\\\\")
        .replace("\"", "\\\"")
    return "\"$escaped\""
}

android {
    namespace = "com.pixelwatch.stocks"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.pixelwatch.stocks"
        minSdk = 30
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        buildConfigField("String", "FINNHUB_API_KEY", quoteForBuildConfig(envOrProp("FINNHUB_API_KEY")))
        buildConfigField("String", "TWELVE_DATA_API_KEY", quoteForBuildConfig(envOrProp("TWELVE_DATA_API_KEY")))
        buildConfigField("String", "ALPHA_VANTAGE_API_KEY", quoteForBuildConfig(envOrProp("ALPHA_VANTAGE_API_KEY")))
        buildConfigField("String", "FMP_API_KEY", quoteForBuildConfig(envOrProp("FMP_API_KEY")))
        buildConfigField("String", "POLYGON_API_KEY", quoteForBuildConfig(envOrProp("POLYGON_API_KEY")))
        buildConfigField("String", "TIINGO_API_KEY", quoteForBuildConfig(envOrProp("TIINGO_API_KEY")))
        buildConfigField("String", "MARKETSTACK_API_KEY", quoteForBuildConfig(envOrProp("MARKETSTACK_API_KEY")))

        buildConfigField(
            "String",
            "DEFAULT_WATCHLIST",
            quoteForBuildConfig(envOrProp("DEFAULT_WATCHLIST", "GOOGL,AAPL"))
        )
        val pollSeconds = envOrProp("POLL_INTERVAL_SECONDS", "15").toIntOrNull()?.coerceIn(2, 3600) ?: 15
        buildConfigField("int", "POLL_INTERVAL_SECONDS", pollSeconds.toString())
        val enableWs = envOrProp("ENABLE_FINNHUB_WS", "true").equals("true", ignoreCase = true)
        buildConfigField("boolean", "ENABLE_FINNHUB_WS", enableWs.toString())
        val enableKeyless = envOrProp("ENABLE_PUBLIC_KEYLESS_FALLBACK", "true").equals("true", ignoreCase = true)
        buildConfigField("boolean", "ENABLE_PUBLIC_KEYLESS_FALLBACK", enableKeyless.toString())
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.11.00")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material:material-icons-extended")

    implementation("androidx.wear.compose:compose-material:1.4.0")
    implementation("androidx.wear.compose:compose-foundation:1.4.0")
    implementation("androidx.wear.compose:compose-navigation:1.4.0")

    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")

    // Wear OS Tiles
    implementation("androidx.wear.tiles:tiles:1.4.1")
    implementation("androidx.wear.protolayout:protolayout:1.2.1")
    implementation("androidx.wear.protolayout:protolayout-material:1.2.1")
    implementation("androidx.wear.protolayout:protolayout-expression:1.2.1")
    implementation("com.google.guava:guava:33.3.1-android")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-guava:1.9.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    // Networking (REST + Finnhub WebSocket)
    implementation("com.squareup.okhttp3:okhttp:4.12.0")

    debugImplementation("androidx.compose.ui:ui-tooling")

    // Unit tests
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
}
