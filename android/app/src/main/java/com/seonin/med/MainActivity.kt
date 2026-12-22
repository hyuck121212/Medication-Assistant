package com.seonin.med

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.speech.tts.TextToSpeech
import android.view.Gravity
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import java.io.File
import java.net.URI
import java.net.URISyntaxException
import java.util.Locale

/** 웹 화면을 띄우고, 웹만으로 안 되는 카메라·알람·읽어 주기를 이어 준다. */
class MainActivity : AppCompatActivity() {
    companion object {
        const val OPEN_TODAY = "open_today"
    }

    private lateinit var web: WebView
    private lateinit var offline: View
    private var chooser: ValueCallback<Array<Uri>>? = null
    private var shot: Uri? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false

    private val askNotify = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }
    private val pick = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        val uri = if (r.resultCode == Activity.RESULT_OK) r.data?.data ?: shot else null
        chooser?.onReceiveValue(uri?.let { arrayOf(it) })
        chooser = null
        shot = null
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) clearShots()
        web = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.textZoom = 100 // 글자 크기는 앱 설정에서 바꾼다
            setBackgroundColor(Color.TRANSPARENT)
            addJavascriptInterface(Bridge(), "AndroidBridge")
            webViewClient = Client()
            webChromeClient = Chrome()
        }
        offline = offlineView()
        val root = FrameLayout(this).apply {
            addView(web)
            addView(offline)
        }
        setContentView(root)
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, i ->
            val b = i.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            WindowInsetsCompat.CONSUMED
        }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (web.canGoBack()) web.goBack() else finish()
            }
        })
        tts = TextToSpeech(this) { ttsReady = it == TextToSpeech.SUCCESS && (tts?.setLanguage(Locale.KOREAN) ?: -1) >= TextToSpeech.LANG_AVAILABLE }
        if (savedInstanceState == null || web.restoreState(savedInstanceState) == null) open(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra(OPEN_TODAY, false)) open(intent)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    override fun onDestroy() {
        tts?.shutdown()
        web.destroy()
        super.onDestroy()
    }

    private fun open(i: Intent?) = web.loadUrl(BuildConfig.SERVER_URL + if (i?.getBooleanExtra(OPEN_TODAY, false) == true) "#/today" else "")

    private fun clearShots() {
        File(cacheDir, "shots").deleteRecursively()
    }

    private fun offlineView() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER
        visibility = View.GONE
        setBackgroundColor(Color.WHITE)
        addView(TextView(context).apply {
            setText(R.string.offline)
            textSize = 22f
            gravity = Gravity.CENTER
            setTextColor(Color.BLACK)
        })
        addView(Button(context).apply {
            setText(R.string.retry)
            textSize = 20f
            setOnClickListener {
                offline.visibility = View.GONE
                web.reload()
            }
        })
    }

    private inner class Client : WebViewClient() {
        /** 우리 서버가 아닌 주소는 앱 안에서 열지 않는다(자바스크립트 연결 통로를 다른 사이트에 주지 않는다). */
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (Origin.same(request.url.toString(), BuildConfig.SERVER_URL)) return false
            if (request.url.scheme == "https") {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, request.url))
                } catch (_: ActivityNotFoundException) {
                    say(R.string.no_app)
                }
            }
            return true
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) offline.visibility = View.VISIBLE
        }
    }

    private inner class Chrome : WebChromeClient() {
        override fun onPermissionRequest(request: PermissionRequest) = request.deny()

        override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
            chooser?.onReceiveValue(null)
            chooser = callback
            return try {
                pick.launch(if (params.isCaptureEnabled) camera() else Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*"))
                true
            } catch (_: ActivityNotFoundException) {
                chooser = null
                say(R.string.no_app)
                false
            }
        }
    }

    /** 찍은 사진은 앱 전용 임시 폴더에만 두고, 다음 촬영이나 다음 실행 때 지운다. */
    private fun camera(): Intent {
        clearShots()
        val dir = File(cacheDir, "shots").apply { mkdirs() }
        shot = FileProvider.getUriForFile(this, "$packageName.files", File(dir, "${System.currentTimeMillis()}.jpg"))
        return Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, shot)
            .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }

    private fun say(id: Int) = Toast.makeText(this, id, Toast.LENGTH_LONG).show()

    /** 웹 화면에서 부르는 기능. 문자를 보내거나 기기 정보를 읽는 기능은 두지 않는다. */
    inner class Bridge {
        @JavascriptInterface
        fun speak(text: String) = runOnUiThread {
            if (ttsReady) {
                tts?.setSpeechRate(0.9f)
                tts?.speak(text.take(3000), TextToSpeech.QUEUE_FLUSH, null, "med")
            } else {
                say(R.string.no_voice)
            }
        }

        @JavascriptInterface
        fun hush() = runOnUiThread { tts?.stop() }

        @JavascriptInterface
        fun setReminders(json: String) = runOnUiThread { Reminders.set(applicationContext, json) }

        /** 알림을 켤 때만 권한을 묻는다. */
        @JavascriptInterface
        fun requestNotifications() = runOnUiThread {
            if (Build.VERSION.SDK_INT >= 33) askNotify.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
}

object Origin {
    fun same(a: String, b: String): Boolean = try {
        val x = URI(a)
        val y = URI(b)
        x.scheme == y.scheme && x.host != null && x.host == y.host && port(x) == port(y)
    } catch (_: URISyntaxException) {
        false
    }

    private fun port(u: URI) = if (u.port != -1) u.port else if (u.scheme == "https") 443 else 80
}
