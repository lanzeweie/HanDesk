plugins {
    id("com.android.application")
}

android {
    namespace = "com.hanhan.adbtoggle"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.hanhan.adbtoggle"
        minSdk = 24
        targetSdk = 31
        versionCode = 1
        versionName = "1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }

    buildTypes {
        debug { }
        release {
            isMinifyEnabled = false
        }
    }
}
