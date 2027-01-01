plugins { alias(libs.plugins.android.application) }

android {
    namespace = "com.sky.sandbox"
    compileSdk = 36
    buildToolsVersion = "36.1.0"
    defaultConfig {
        applicationId = "com.sky.sandbox"
        minSdk = 29
        targetSdk = 36
        versionCode = 1
        versionName = "0.14"
        ndk { abiFilters += "arm64-v8a" }
    }
    System.getenv("KEYSTORE_FILE")?.takeIf { it.isNotEmpty() }?.let { ks ->
        signingConfigs.getByName("debug") {
            storeFile = file(ks)
            storePassword = System.getenv("KEYSTORE_PASSWORD")
            keyAlias = System.getenv("KEY_ALIAS")
            keyPassword = System.getenv("KEY_PASSWORD")
        }
    }
    // both kinds use the debug signing config: your key if one is given above, else the build machine's debug key
    buildTypes { release { signingConfig = signingConfigs.getByName("debug") } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    // skytool and imgtool are run as programs, so they must be unpacked on install
    packaging { jniLibs { useLegacyPackaging = true } }
}

dependencies {
    implementation("com.google.android.material:material:1.13.0")
    implementation("androidx.core:core:1.13.1")
    implementation("androidx.drawerlayout:drawerlayout:1.2.0")
}
