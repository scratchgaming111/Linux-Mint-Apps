package com.sung.player.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * HTTP client for the Linux Mint MPRIS bridge (`bridge/sung_mpris_bridge.py`).
 */
object MintBridgeClient {
    private val client = OkHttpClient.Builder()
        .connectTimeout(3, TimeUnit.SECONDS)
        .readTimeout(4, TimeUnit.SECONDS)
        .build()

    @Volatile
    private var lastArtKey: String? = null
    @Volatile
    private var lastArtBytes: ByteArray? = null

    suspend fun fetchNowPlaying(baseUrl: String): WatchNowPlaying? = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url("$baseUrl/api/now-playing").build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use null
                val json = JSONObject(resp.body?.string().orEmpty())
                val title = json.optString("title")
                val artKey = json.optString("art_key")
                val artBytes = if (artKey.isNotBlank() && artKey == lastArtKey && lastArtBytes != null) {
                    lastArtBytes
                } else if (artKey.isNotBlank()) {
                    fetchArt(baseUrl).also {
                        lastArtKey = artKey
                        lastArtBytes = it
                    }
                } else {
                    lastArtKey = null
                    lastArtBytes = null
                    null
                }
                WatchNowPlaying(
                    title = title,
                    artist = json.optString("artist"),
                    album = json.optString("album"),
                    isPlaying = json.optBoolean("is_playing", false),
                    positionMs = json.optLong("position_ms", 0L),
                    durationMs = json.optLong("duration_ms", 0L),
                    source = if (title.isNotBlank()) "linux_mint" else "none",
                    updatedAt = System.currentTimeMillis(),
                    artBytes = artBytes,
                )
            }
        }.getOrNull()
    }

    suspend fun sendControl(baseUrl: String, action: String): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder()
                .url("$baseUrl/api/control?action=$action")
                .post("".toRequestBody("text/plain".toMediaType()))
                .build()
            client.newCall(req).execute().use { it.isSuccessful }
        }.getOrDefault(false)
    }

    private fun fetchArt(baseUrl: String): ByteArray? = runCatching {
        client.newCall(Request.Builder().url("$baseUrl/api/art").build()).execute().use { resp ->
            if (!resp.isSuccessful) null else resp.body?.bytes()
        }
    }.getOrNull()
}
