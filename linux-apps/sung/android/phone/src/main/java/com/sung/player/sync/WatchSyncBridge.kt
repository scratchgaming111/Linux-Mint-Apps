package com.sung.player.sync

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import com.google.android.gms.wearable.Asset
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import com.sung.player.model.PlaybackSnapshot
import com.sung.player.playback.SungPlaybackService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit

/**
 * Publishes Sung Android's playback state + cover thumbnail to the paired Pixel Watch 5
 * over Google Play Services Wearable Data Layer (works over Bluetooth even off Wi-Fi).
 */
class WatchSyncBridge(private val context: Context) {
    private val dataClient = Wearable.getDataClient(context)
    private val nodeClient = Wearable.getNodeClient(context)
    private val http = OkHttpClient.Builder()
        .connectTimeout(6, TimeUnit.SECONDS)
        .readTimeout(8, TimeUnit.SECONDS)
        .build()

    @Volatile
    private var lastArtUrl: String? = null
    @Volatile
    private var lastArtBytes: ByteArray? = null

    suspend fun connectedNodeCount(): Int = withContext(Dispatchers.IO) {
        runCatching { nodeClient.connectedNodes.await().size }.getOrDefault(0)
    }

    suspend fun push(snapshot: PlaybackSnapshot): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            val track = snapshot.current
            val artBytes = if (track?.artUrl != null && track.artUrl == lastArtUrl && lastArtBytes != null) {
                lastArtBytes
            } else if (track?.artUrl != null) {
                fetchSmallArt(track.artUrl).also {
                    lastArtUrl = track.artUrl
                    lastArtBytes = it
                }
            } else {
                lastArtUrl = null
                lastArtBytes = null
                null
            }

            val req = PutDataMapRequest.create(PATH_NOW_PLAYING).apply {
                dataMap.putString("video_id", track?.videoId.orEmpty())
                dataMap.putString("title", track?.title.orEmpty())
                dataMap.putString("artist", track?.artist.orEmpty())
                dataMap.putString("album", track?.album.orEmpty())
                dataMap.putBoolean("is_playing", snapshot.isPlaying)
                dataMap.putLong("position_ms", snapshot.positionMs)
                dataMap.putLong("duration_ms", snapshot.durationMs)
                dataMap.putString("source", "android")
                dataMap.putLong("updated_at", System.currentTimeMillis())
                if (artBytes != null) {
                    dataMap.putAsset("art", Asset.createFromBytes(artBytes))
                }
            }.asPutDataRequest().setUrgent()

            dataClient.putDataItem(req).await()
            true
        }.getOrDefault(false)
    }

    private fun fetchSmallArt(url: String): ByteArray? = runCatching {
        val req = Request.Builder().url(url).build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) return@runCatching null
            val raw = resp.body?.bytes() ?: return@runCatching null
            val bmp = BitmapFactory.decodeByteArray(raw, 0, raw.size) ?: return@runCatching null
            val scaled = Bitmap.createScaledBitmap(bmp, 180, 180, true)
            val out = ByteArrayOutputStream()
            scaled.compress(Bitmap.CompressFormat.JPEG, 78, out)
            if (scaled !== bmp) bmp.recycle()
            out.toByteArray()
        }
    }.getOrNull()

    companion object {
        const val PATH_NOW_PLAYING = "/sung/now_playing"
        const val PATH_CONTROL = "/sung/control"
        const val PATH_REQUEST_SYNC = "/sung/request_sync"
    }
}

/**
 * Receives media control messages (`play_pause`, `next`, `previous`, `sync`) from Pixel Watch 5.
 */
class WatchCommandListenerService : WearableListenerService() {
    override fun onMessageReceived(messageEvent: MessageEvent) {
        val svc = SungPlaybackService.instance
        when (messageEvent.path) {
            WatchSyncBridge.PATH_CONTROL -> {
                val cmd = String(messageEvent.data, Charsets.UTF_8).trim()
                if (svc != null) {
                    when (cmd) {
                        "play_pause" -> svc.togglePlayPause()
                        "next" -> svc.skipNext()
                        "previous" -> svc.skipPrev()
                    }
                    return
                }
                val action = when (cmd) {
                    "play_pause" -> SungPlaybackService.ACTION_TOGGLE
                    "next" -> SungPlaybackService.ACTION_NEXT
                    "previous" -> SungPlaybackService.ACTION_PREV
                    else -> return
                }
                runCatching {
                    startService(Intent(this, SungPlaybackService::class.java).setAction(action))
                }
            }
            WatchSyncBridge.PATH_REQUEST_SYNC -> {
                if (svc != null) {
                    svc.triggerWatchSync()
                } else {
                    runCatching {
                        startService(
                            Intent(this, SungPlaybackService::class.java)
                                .setAction(SungPlaybackService.ACTION_FORCE_SYNC)
                        )
                    }
                }
            }
        }
    }
}
