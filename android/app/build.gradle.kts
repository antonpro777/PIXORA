plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.pixora.messenger"
    compileSdk = 35

    buildFeatures { buildConfig = true }

    defaultConfig {
        applicationId = "com.pixora.messenger"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
        fun envValue(name: String): String = System.getenv(name)?.replace("\\", "\\\\")?.replace("\"", "\\\"") ?: ""
        buildConfigField("String", "FCM_PROJECT_ID", "\"${envValue("FCM_PROJECT_ID")}\"")
        buildConfigField("String", "FCM_APPLICATION_ID", "\"${envValue("FCM_APPLICATION_ID")}\"")
        buildConfigField("String", "FCM_API_KEY", "\"${envValue("FCM_API_KEY")}\"")
        buildConfigField("String", "FCM_SENDER_ID", "\"${envValue("FCM_SENDER_ID")}\"")
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation(platform("com.google.firebase:firebase-bom:33.7.0"))
    implementation("com.google.firebase:firebase-messaging")
}
