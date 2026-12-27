package com.sung.player.data

import android.content.ComponentName
import android.content.Context
import androidx.wear.tiles.TileService
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceUpdateRequester
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.Wearable
import com.sung.player.complication.SungComplicationService
import com.sung.player.tile.SungTileService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.tasks.await
import kotlinx.coroutines.withContext

/**
 * Unifies playback state from Sung Android (Wearable Data Layer) and Linux Mint (MPRIS LAN bridge).
 */
object NowPlayingRepository {
    const val PATH_NOW_PLAYING = "/sung/now_playing"
    const val PATH_CONTROL = "/sung/control"
    const val PATH_REQUEST_SYNC = "/sung/request_sync"

    private val _phoneState = MutableStateFlow(WatchNowPlaying())
    private val _mintState = MutableStateFlow(WatchNowPlaying())
    private val _mintReachable = MutableStateFlow(false)
    private val _active = MutableStateFlow(WatchNowPlaying())

    val active: StateFlow<WatchNowPlaying> = _active.asStateFlow()
    val mintReachable: StateFlow<Boolean> = _mintReachable.asStateFlow()

    fun loadCached(context: Context) {
        if (!_active.value.hasTrack) {
            _active.value = WatchConfig(context).loadLast()
        }
    }

    fun updateFromPhone(context: Context, state: WatchNowPlaying) {
        _phoneState.value = state
        recompute(context)
    }

    suspend fun readPhoneDataLayer(context: Context) = withContext(Dispatchers.IO) {
        runCatching {
            val client = Wearable.getDataClient(context)
            val buffer = client.dataItems.await()
            try {
                for (item in buffer) {
                    if (item.uri.path == PATH_NOW_PLAYING) {
                        val state = fromDataMap(client, DataMapItem.fromDataItem(item))
                        _phoneState.value = state
                    }
                }
            } finally {
                buffer.release()
            }
            recompute(context)
        }
    }

    suspend fun requestPhoneSync(context: Context) = withContext(Dispatchers.IO) {
        runCatching {
            val nodes = Wearable.getNodeClient(context).connectedNodes.await()
            val msgClient = Wearable.getMessageClient(context)
            for (n in nodes) {
                msgClient.sendMessage(n.id, PATH_REQUEST_SYNC, ByteArray(0)).await()
            }
        }
    }

    suspend fun pollMint(context: Context) {
        val cfg = WatchConfig(context)
        val fetched = MintBridgeClient.fetchNowPlaying(cfg.mintBaseUrl)
        _mintReachable.value = fetched != null
        if (fetched != null) {
            _mintState.value = fetched
            recompute(context)
        }
    }

    fun recompute(context: Context) {
        val mode = WatchConfig(context).sourceMode
        val phone = _phoneState.value
        val mint = _mintState.value
        val picked = when (mode) {
            SourceMode.PHONE -> phone
            SourceMode.LINUX_MINT -> mint
            SourceMode.AUTO -> when {
                phone.isPlaying && phone.hasTrack -> phone
                mint.isPlaying && mint.hasTrack -> mint
                phone.hasTrack && (!mint.hasTrack || phone.updatedAt >= mint.updatedAt) -> phone
                mint.hasTrack -> mint
                else -> WatchNowPlaying()
            }
        }
        val prev = _active.value
        _active.value = picked
        WatchConfig(context).saveLast(picked)
        if (prev.title != picked.title || prev.artist != picked.artist || prev.isPlaying != picked.isPlaying || prev.source != picked.source) {
            notifySurfaces(context)
        }
    }

    suspend fun sendControl(context: Context, action: String) = withContext(Dispatchers.IO) {
        val cfg = WatchConfig(context)
        val target = _active.value.source.ifBlank {
            when (cfg.sourceMode) {
                SourceMode.LINUX_MINT -> "linux_mint"
                else -> "android"
            }
        }
        if (target == "linux_mint" || (cfg.sourceMode == SourceMode.LINUX_MINT)) {
            MintBridgeClient.sendControl(cfg.mintBaseUrl, action)
            pollMint(context)
        } else {
            runCatching {
                val nodes = Wearable.getNodeClient(context).connectedNodes.await()
                val msgClient = Wearable.getMessageClient(context)
                for (n in nodes) {
                    msgClient.sendMessage(n.id, PATH_CONTROL, action.toByteArray(Charsets.UTF_8)).await()
                }
            }
        }
    }

    fun notifySurfaces(context: Context) {
        runCatching {
            ComplicationDataSourceUpdateRequester.create(
                context,
                ComponentName(context, SungComplicationService::class.java),
            ).requestUpdateAll()
        }
        runCatching {
            TileService.getUpdater(context).requestUpdate(SungTileService::class.java)
        }
    }

    suspend fun fromDataMap(client: DataClient, item: DataMapItem): WatchNowPlaying {
        val map = item.dataMap
        val artAsset = map.getAsset("art")
        val artBytes = artAsset?.let { asset ->
            runCatching {
                client.getFdForAsset(asset).await().inputStream.use { it.readBytes() }
            }.getOrNull()
        }
        return WatchNowPlaying(
            title = map.getString("title", ""),
            artist = map.getString("artist", ""),
            album = map.getString("album", ""),
            isPlaying = map.getBoolean("is_playing", false),
            positionMs = map.getLong("position_ms", 0L),
            durationMs = map.getLong("duration_ms", 0L),
            source = map.getString("source", "android"),
            updatedAt = map.getLong("updated_at", System.currentTimeMillis()),
            artBytes = artBytes,
        )
    }
}
