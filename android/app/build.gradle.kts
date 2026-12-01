plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "pt.luiscosta.tempo"
    compileSdk = 35

    defaultConfig {
        applicationId = "pt.luiscosta.tempo"
        minSdk = 26          // Android 8.0 ou mais recente
        targetSdk = 35
        versionCode = 14
        versionName = "1.4"
    }

    // Chave de testes fixa (está no repositório): só para versões de teste no computador.
    // A versão final é assinada com a chave privada; a palavra-passe vem do segredo
    // CHAVE_PASSWORD do GitHub (nunca está escrita no repositório).
    signingConfigs {
        getByName("debug") {
            storeFile = rootProject.file("chave-testes.jks")
            storePassword = "android"
            keyAlias = "testes"
            keyPassword = "android"
        }
        create("final") {
            storeFile = rootProject.file("chave-final.jks")
            storePassword = System.getenv("CHAVE_PASSWORD")
            keyAlias = "tempo"
            keyPassword = System.getenv("CHAVE_PASSWORD")
        }
    }

    buildTypes {
        getByName("release") {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("final")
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
    }
}

dependencies {
    val bibliotecasCompose = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(bibliotecasCompose)
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.animation:animation")
}
