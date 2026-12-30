package com.sung.player.plus.discord

import com.sung.player.plus.store.SungLibraryStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Bi-directional star ratings sync with the Linux Mint PC (`sung_discord_relay.py`).
 */
object RatingSyncClient {
    private val jsonType = "application/json; charset=utf-8".toMediaType()
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS)
        .writeTimeout(10, TimeUnit.SECONDS)
        .build()

    suspend fun syncWithPc(store: SungLibraryStore): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val base = store.discordSettings.relayUrl.trim().trimEnd('/')
            require(base.startsWith("http")) { "Set PC Relay URL in Settings → Discord first" }

            val payload = store.exportRatingsJson()
            val req = Request.Builder()
                .url("$base/api/ratings/sync")
                .post(payload.toString().toRequestBody(jsonType))
                .build()

            http.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    val err = runCatching { JSONObject(raw).optString("error") }.getOrNull().orEmpty()
                    throw IllegalStateException(err.ifBlank { "HTTP ${resp.code}" })
                }
                val json = JSONObject(raw)
                val remoteTracks = json.optJSONObject("tracks") ?: JSONObject()
                val mergedLocal = store.mergeRemoteRatingsJson(remoteTracks)
                val mergedPc = json.optInt("merged_tracks", 0)
                "Synced! ($mergedPc sent to PC • $mergedLocal updated on phone)"
            }
        }
    }
}
