plugins { alias(libs.plugins.android.application) }

android {
    namespace = "com.sky.kernel"
    compileSdk = 36
    buildToolsVersion = "36.1.0"
    defaultConfig {
        applicationId = "com.sky.kernel"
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
    // skytool is run as a program, so it must be unpacked on install
    packaging { jniLibs { useLegacyPackaging = true } }
}

