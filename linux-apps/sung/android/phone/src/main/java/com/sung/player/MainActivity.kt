package com.sung.player

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.sung.player.playback.SungPlaybackService
import com.sung.player.store.SungLibraryStore
import com.sung.player.theme.SungTheme
import com.sung.player.ui.SungApp

class MainActivity : ComponentActivity() {

    private val notifPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { /* optional */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notifPerm.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        val store = SungLibraryStore(applicationContext)
        ensureService()

        setContent {
            SungTheme {
                SungApp(
                    store = store,
                    onEnsureService = { ensureService() },
                )
            }
        }
    }

    private fun ensureService() {
        startService(Intent(this, SungPlaybackService::class.java))
    }
}
