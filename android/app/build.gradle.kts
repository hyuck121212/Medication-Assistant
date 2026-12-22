plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

// 앱이 열 서버 주소. 예: gradlew assembleRelease -PserverUrl=https://example.com/
val serverUrl = (findProperty("serverUrl") as String?) ?: "http://localhost:5001/"

android {
    namespace = "com.seonin.med"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = "com.seonin.med"
        minSdk = 24
        targetSdk = 36
        versionCode = 2
        versionName = "2.0"
        buildConfigField("String", "SERVER_URL", "\"$serverUrl\"")
    }
    buildFeatures { buildConfig = true }
    buildTypes {
        release { isMinifyEnabled = false }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    kotlinOptions { jvmTarget = "11" }
}

// 배포용 앱은 암호화된 주소로만 만들 수 있다.
tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    doFirst { require(serverUrl.startsWith("https://")) { "배포용 빌드에는 -PserverUrl=https://... 가 필요합니다." } }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.appcompat)
    implementation(libs.androidx.activity)
    testImplementation(libs.junit)
    testImplementation(libs.json)
}
