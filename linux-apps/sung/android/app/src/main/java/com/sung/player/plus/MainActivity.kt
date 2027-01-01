package com.sung.player.plus

import android.Manifest
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.IBinder
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import com.sung.player.plus.playback.SungPlaybackService
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungTheme
import com.sung.player.plus.ui.SungApp

/**
 * Main entry point for Sung+ Pixel 10 (Android 17 / API 37).
 * Supports edge-to-edge UI, predictive back, media permissions, and deep links/share intents
 * for Spotify and YouTube Music URLs.
 */
class MainActivity : ComponentActivity() {

    private var serviceBound = false
    private var incomingShareUrl by mutableStateOf("")

    private val serviceConn = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) = Unit
        override fun onServiceDisconnected(name: ComponentName?) = Unit
    }

    private val permsLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { /* permissions are optional */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val needed = listOf(
            Manifest.permission.POST_NOTIFICATIONS,
            Manifest.permission.READ_MEDIA_AUDIO,
        ).filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (needed.isNotEmpty()) {
            permsLauncher.launch(needed.toTypedArray())
        }

        incomingShareUrl = extractSharedText(intent)

        val store = SungLibraryStore(applicationContext)
        ensureService()

        setContent {
            SungTheme {
                SungApp(
                    store = store,
                    onEnsureService = { ensureService() },
                    incomingShareUrl = incomingShareUrl,
                    onConsumeShareUrl = { incomingShareUrl = "" },
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val url = extractSharedText(intent)
        if (url.isNotBlank()) incomingShareUrl = url
    }

    override fun onDestroy() {
        if (serviceBound) {
            runCatching { unbindService(serviceConn) }
            serviceBound = false
        }
        super.onDestroy()
    }

    private fun extractSharedText(intent: Intent?): String {
        if (intent == null) return ""
        return when (intent.action) {
            Intent.ACTION_SEND -> intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
            Intent.ACTION_VIEW -> intent.dataString.orEmpty()
            else -> ""
        }.trim()
    }

    private fun ensureService() {
        val intent = Intent(this, SungPlaybackService::class.java)
        if (!serviceBound) {
            serviceBound = bindService(intent, serviceConn, Context.BIND_AUTO_CREATE)
        }
        runCatching { startService(intent) }
    }
}
