// The PDF engine (Python + PyMuPDF) is only added once tools/build_engine.sh
// has produced its wheel; without it the interface still builds.
val engineReady = file("engine").listFiles()?.any { it.extension == "whl" } == true
extra["engineReady"] = engineReady

buildscript {
    val wheel = file("engine").listFiles()?.any { it.extension == "whl" } == true
    repositories {
        google()
        mavenCentral()
    }
    dependencies {
        if (wheel) classpath("com.chaquo.python:gradle:17.2.0")
    }
}

plugins {
    id("com.android.application") version "8.13.2" apply false
    id("org.jetbrains.kotlin.android") version "2.2.20" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.2.20" apply false
}
