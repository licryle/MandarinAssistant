plugins {
    alias(libs.plugins.androidApplication)
    alias(libs.plugins.kotlinCompose)
    alias(libs.plugins.googleServices)
    alias(libs.plugins.crashlytics)
}

android {
    namespace = "fr.berliat.hskwidget.android"
    compileSdk = 37

    defaultConfig {
        applicationId = "fr.berliat.hskwidget"
        minSdk = 26
        targetSdk = 37
        versionCode = libs.versions.app.versionCode.get().toInt()
        versionName = libs.versions.app.versionName.get()

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildTypes {
        release {
            optimization {
                enable = true // Enables code and resource optimizations.
                isMinifyEnabled = true
                isShrinkResources = true
            }
            ndk {
                debugSymbolLevel = "FULL"
            }
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
    }
    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
            excludes += "META-INF/INDEX.LIST"
            excludes += "META-INF/DEPENDENCIES"
        }
    }
}

dependencies {
    implementation(project(":crossPlatform"))
    implementation(project(":googledrivebackup"))
    implementation(project(":AnkiDroidAPIHelper"))
    implementation(libs.filekit.core)
    implementation(libs.filekit.dialogs)
    implementation(libs.google.api.services.drive)
    implementation(libs.androidx.appcompat)
    implementation(libs.androidx.core.ktx)
    implementation(libs.material)
    implementation(libs.compose.ui.tooling.preview)
    implementation(libs.compose.foundation)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.activity.compose)
    // fix/05: HskWidgetApplication implements Configuration.Provider for
    // on-demand WorkManager initialization. Same artifact crossPlatform
    // already bundles, so no APK size change.
    implementation(libs.androidx.work.runtime.ktx)
    
    implementation(platform(libs.firebase.bom))
}

val googleServicesFile = file("google-services.json")
// google-services.json is gitignored and therefore absent in CI, which only builds
// the iOS framework. CI passes -PskipAndroidGoogleServices to skip this check.
if (!googleServicesFile.exists() && !project.hasProperty("skipAndroidGoogleServices")) {
    throw GradleException(
        "Google Services configuration missing: google-services.json not found in androidApp folder (${googleServicesFile.absolutePath}). " +
        "Please download google-services.json from Firebase Console and place it in the androidApp directory."
    )
}

