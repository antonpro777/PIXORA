package com.pixora.messenger

import android.Manifest
import androidx.activity.ComponentActivity
import android.app.Activity
import android.app.ActivityManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.messaging.FirebaseMessaging
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private lateinit var webView: WebView
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var pendingWebPermission: PermissionRequest? = null
    private var nativePushToken: String? = null

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { result ->
        val request = pendingWebPermission
        pendingWebPermission = null
        if (request != null) {
            val granted = result.values.all { it }
            if (granted) request.grant(request.resources) else request.deny()
        } else if (Build.VERSION.SDK_INT >= 33 && result[Manifest.permission.POST_NOTIFICATIONS] == true) {
            requestFullScreenIntentAccess()
        }
    }

    private val filePicker = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val callback = fileCallback
        fileCallback = null
        if (result.resultCode == Activity.RESULT_OK) {
            val data = result.data
            val uris = when {
                data?.clipData != null -> Array(data.clipData!!.itemCount) { data.clipData!!.getItemAt(it).uri }
                data?.data != null -> arrayOf(data.data!!)
                else -> emptyArray()
            }
            callback?.onReceiveValue(uris)
        } else callback?.onReceiveValue(null)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        } else {
            window.addFlags(android.view.WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                android.view.WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON or
                android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        createNotificationChannels()
        requestNotificationPermissions()
        initializeFirebaseMessaging()

        webView = WebView(this)
        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true
        webView.settings.databaseEnabled = true
        webView.settings.cacheMode = android.webkit.WebSettings.LOAD_DEFAULT
        webView.settings.loadsImagesAutomatically = true
        webView.settings.setSupportZoom(false)
        webView.settings.allowFileAccess = true
        webView.settings.mediaPlaybackRequiresUserGesture = false
        webView.settings.javaScriptCanOpenWindowsAutomatically = false
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val uri = request.url
                if (uri.host == "pixora-rho-eight.vercel.app") return false
                startActivity(Intent(Intent.ACTION_VIEW, uri))
                return true
            }

            override fun onPageFinished(view: WebView, url: String) {
                super.onPageFinished(view, url)
                applyPerformanceProfile()
                registerPushTokenInWeb()
                dispatchPendingChat()
                dispatchPendingCallAction()
            }
        }
        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                runOnUiThread {
                    val requested = request.resources.mapNotNull {
                        when (it) {
                            PermissionRequest.RESOURCE_AUDIO_CAPTURE -> Manifest.permission.RECORD_AUDIO
                            PermissionRequest.RESOURCE_VIDEO_CAPTURE -> Manifest.permission.CAMERA
                            else -> null
                        }
                    }.distinct()
                    val missing = requested.filter {
                        ContextCompat.checkSelfPermission(this@MainActivity, it) != PackageManager.PERMISSION_GRANTED
                    }
                    if (missing.isEmpty()) request.grant(request.resources)
                    else {
                        pendingWebPermission = request
                        permissionLauncher.launch(missing.toTypedArray())
                    }
                }
            }

            override fun onShowFileChooser(
                view: WebView,
                callback: ValueCallback<Array<Uri>>,
                params: FileChooserParams
            ): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("image/*", "video/*", "audio/*", "application/pdf", "text/plain"))
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                filePicker.launch(intent)
                return true
            }
        }
        setContentView(FrameLayout(this).apply {
            addView(webView, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            ))
        })
        if (savedInstanceState == null) webView.loadUrl("https://pixora-rho-eight.vercel.app")
        else webView.restoreState(savedInstanceState)
    }

    /**
     * Preserve all app features while reducing expensive visual effects on older phones.
     */
    private fun applyPerformanceProfile() {
        if (!::webView.isInitialized) return
        val activityManager = getSystemService(ActivityManager::class.java)
        val memory = ActivityManager.MemoryInfo()
        activityManager.getMemoryInfo(memory)
        val cores = Runtime.getRuntime().availableProcessors()
        val totalRamMb = memory.totalMem / (1024L * 1024L)
        val lowEnd = activityManager.isLowRamDevice ||
            totalRamMb < 3072L ||
            cores <= 4 ||
            Build.VERSION.SDK_INT <= 26
        val script = """
            (function () {
                var root = document.documentElement;
                root.classList.toggle('pixora-low-end', ${lowEnd});
                window.PIXORA_DEVICE_PROFILE = {
                    lowEnd: ${lowEnd},
                    androidApi: ${Build.VERSION.SDK_INT},
                    cpuCores: ${cores},
                    totalRamMb: ${totalRamMb}
                };
                if (${lowEnd} && !document.getElementById('pixora-low-end-style')) {
                    var style = document.createElement('style');
                    style.id = 'pixora-low-end-style';
                    style.textContent =
                        'html.pixora-low-end *, html.pixora-low-end *::before, html.pixora-low-end *::after {' +
                        'animation-duration:0.001ms !important; animation-iteration-count:1 !important;' +
                        'transition-duration:0.001ms !important; scroll-behavior:auto !important;' +
                        'backdrop-filter:none !important; -webkit-backdrop-filter:none !important;' +
                        'box-shadow:none !important; text-shadow:none !important; will-change:auto !important;' +
                        '}';
                    (document.head || root).appendChild(style);
                }
            })();
        """.trimIndent()
        webView.evaluateJavascript(script, null)
    }

    private fun requestNotificationPermissions() {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            permissionLauncher.launch(arrayOf(Manifest.permission.POST_NOTIFICATIONS))
            return
        }
        requestFullScreenIntentAccess()
    }

    private fun requestFullScreenIntentAccess() {
        if (Build.VERSION.SDK_INT >= 34 &&
            !getSystemService(NotificationManager::class.java).canUseFullScreenIntent()
        ) {
            runCatching {
                startActivity(Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:$packageName")))
            }
        }
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val manager = getSystemService(NotificationManager::class.java)
            val messages = NotificationChannel(
                "pixora_messages", "Сообщения", NotificationManager.IMPORTANCE_HIGH
            ).apply { description = "Новые сообщения mengboost" }
            val calls = NotificationChannel(
                PixoraMessagingService.CALL_CHANNEL_ID,
                "Входящие звонки",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Системные уведомления о входящих аудио- и видеозвонках"
                setSound(
                    android.media.RingtoneManager.getDefaultUri(android.media.RingtoneManager.TYPE_RINGTONE),
                    android.media.AudioAttributes.Builder()
                        .setUsage(android.media.AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                        .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                )
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 450, 250, 450, 250, 700)
                lockscreenVisibility = android.app.Notification.VISIBILITY_PUBLIC
            }
            manager.createNotificationChannel(messages)
            manager.createNotificationChannel(calls)
        }
    }

    private fun initializeFirebaseMessaging() {
        val configured = BuildConfig.FCM_PROJECT_ID.isNotBlank() &&
            BuildConfig.FCM_APPLICATION_ID.isNotBlank() &&
            BuildConfig.FCM_API_KEY.isNotBlank() &&
            BuildConfig.FCM_SENDER_ID.isNotBlank()
        if (!configured) return
        runCatching {
            val options = FirebaseOptions.Builder()
                .setProjectId(BuildConfig.FCM_PROJECT_ID)
                .setApplicationId(BuildConfig.FCM_APPLICATION_ID)
                .setApiKey(BuildConfig.FCM_API_KEY)
                .setGcmSenderId(BuildConfig.FCM_SENDER_ID)
                .build()
            val app = FirebaseApp.getApps(this).firstOrNull()
                ?: FirebaseApp.initializeApp(this, options)
                ?: return
            FirebaseMessaging.getInstance().token.addOnSuccessListener { token ->
                nativePushToken = token
                registerPushTokenInWeb()
            }
        }
    }

    private fun registerPushTokenInWeb() {
        val token = nativePushToken ?: return
        if (!::webView.isInitialized) return
        val js = "window.registerNativePushToken && window.registerNativePushToken(${JSONObject.quote(token)});"
        webView.evaluateJavascript(js, null)
    }

    private fun dispatchPendingCallAction() {
        if (!::webView.isInitialized) return
        val callId = intent.getStringExtra("call_id") ?: return
        val action = intent.getStringExtra("call_action") ?: "ring"
        val mode = intent.getStringExtra("call_mode") ?: "audio"
        val callerName = intent.getStringExtra("caller_name") ?: "Входящий звонок"
        val check = "typeof window.handleNativeCallAction === 'function'"
        webView.evaluateJavascript(check) { ready ->
            if (ready == "true") {
                val js = "window.handleNativeCallAction(${JSONObject.quote(callId)}, ${JSONObject.quote(action)}, ${JSONObject.quote(mode)}, ${JSONObject.quote(callerName)});"
                webView.evaluateJavascript(js, null)
                intent.removeExtra("call_id")
                intent.removeExtra("call_action")
                intent.removeExtra("call_mode")
                intent.removeExtra("caller_name")
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        dispatchPendingChat()
        dispatchPendingCallAction()
    }

    private fun dispatchPendingChat() {
        if (!::webView.isInitialized) return
        val senderId = intent.getStringExtra("open_chat_user_id") ?: return
        intent.removeExtra("open_chat_user_id")
        webView.loadUrl("https://pixora-rho-eight.vercel.app/?to=" + Uri.encode(senderId))
    }

    override fun onSaveInstanceState(outState: Bundle) {
        webView.saveState(outState)
        super.onSaveInstanceState(outState)
    }

    @Deprecated("Deprecated in Android API")
    override fun onBackPressed() {
        if (::webView.isInitialized && webView.canGoBack()) webView.goBack()
        else super.onBackPressed()
    }

    override fun onDestroy() {
        fileCallback?.onReceiveValue(null)
        if (::webView.isInitialized) webView.destroy()
        super.onDestroy()
    }
}
