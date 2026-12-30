package com.sung.player.plus

import android.Manifest
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.sung.player.plus.playback.SungPlaybackService
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungTheme
import com.sung.player.plus.ui.SungApp

class MainActivity : ComponentActivity() {

    private var serviceBound = false
    private val serviceConn = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) = Unit
        override fun onServiceDisconnected(name: ComponentName?) = Unit
    }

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

    override fun onDestroy() {
        if (serviceBound) {
            runCatching { unbindService(serviceConn) }
            serviceBound = false
        }
        super.onDestroy()
    }

    private fun ensureService() {
        val intent = Intent(this, SungPlaybackService::class.java)
        if (!serviceBound) {
            serviceBound = bindService(intent, serviceConn, Context.BIND_AUTO_CREATE)
        }
        runCatching { startService(intent) }
    }
}
