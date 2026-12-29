import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

val engineReady = rootProject.extra["engineReady"] as Boolean

android {
    namespace = "com.inkpdf.android"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.inkpdf.android"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "0.2.0"
    }

    buildTypes {
        release { isMinifyEnabled = false }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures { compose = true }

    // Exactly one of these defines createEngine().
    sourceSets["main"].java.srcDir(if (engineReady) "src/engine/java" else "src/noengine/java")
}

androidComponents { beforeVariants { it.androidTest.enable = false } }     // there are none

kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_17) } }

if (engineReady) apply(from = "engine.gradle")

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.10.01"))
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    testImplementation("junit:junit:4.13.2")
}
