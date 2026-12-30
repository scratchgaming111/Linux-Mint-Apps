package com.sung.player.plus.discord

import com.sung.player.plus.model.DiscordMode
import com.sung.player.plus.model.DiscordSettings
import com.sung.player.plus.model.DiscordStateKind
import com.sung.player.plus.model.DiscordStatus
import com.sung.player.plus.model.Track
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.abs

/**
 * Dual-mode Discord Rich Presence engine for Sung+ Android:
 *
 * 1) PC Relay Mode (recommended, zero token required):
 *    Pushes live playback metadata to `sung-discord-relay` on the Linux Mint PC,
 *    which forwards it to Discord's official local IPC socket using your Application ID.
 *
 * 2) Direct Discord Gateway Mode (optional, mobile-only anywhere):
 *    Connects directly to `wss://gateway.discord.gg/?v=10&encoding=json` using a
 *    user-supplied token (stored privately in app SharedPreferences; never hardcoded
 *    or logged) and emits a `Listening` activity (`type: 2`) with live timestamps,
 *    track title, artist, album, and external album artwork proxy.
 */
class DiscordRpcManager(
    initialSettings: DiscordSettings,
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val jsonType = "application/json; charset=utf-8".toMediaType()

    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(8, TimeUnit.SECONDS)
        .writeTimeout(8, TimeUnit.SECONDS)
        .build()

    private val wsClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(25, TimeUnit.SECONDS)
        .build()

    private val _status = MutableStateFlow(DiscordStatus())
    val status: StateFlow<DiscordStatus> = _status.asStateFlow()

    @Volatile
    private var settings: DiscordSettings = initialSettings

    // Last pushed state deduplication
    private var lastTrackKey: String = ""
    private var lastPlaying: Boolean = false
    private var lastStartEpochMs: Long = 0L
    private var lastRelayPushMs: Long = 0L

    // Artwork cache (HTTPS URL -> Discord mp:external asset path or iTunes fallback URL)
    private val itunesArtCache = ConcurrentHashMap<String, String>()
    private val externalAssetCache = ConcurrentHashMap<String, String>()

    // Gateway WebSocket state
    @Volatile
    private var webSocket: WebSocket? = null
    @Volatile
    private var gatewayReady: Boolean = false
    @Volatile
    private var gatewayConnecting: Boolean = false
    private var heartbeatJob: Job? = null
    private var reconnectJob: Job? = null
    private val seq = AtomicLong(-1L)
    private val reconnectAttempts = AtomicInteger(0)

    @Volatile
    private var pendingActivity: JSONObject? = null

    fun updateSettings(newSettings: DiscordSettings) {
        val prev = settings
        settings = newSettings
        lastTrackKey = ""
        lastRelayPushMs = 0L

        if (!newSettings.enabled) {
            disconnectGateway()
            if (prev.enabled && prev.relayUrl.isNotBlank() && prev.mode != DiscordMode.GATEWAY) {
                scope.launch { clearRelay(prev.relayUrl) }
            }
            _status.value = DiscordStatus(DiscordStateKind.OFF, "Disabled")
            return
        }

        val wantsGateway = newSettings.mode == DiscordMode.GATEWAY || newSettings.mode == DiscordMode.BOTH
        if (!wantsGateway) {
            disconnectGateway()
        } else if (prev.gatewayToken != newSettings.gatewayToken || !gatewayReady) {
            disconnectGateway()
            if (newSettings.gatewayToken.isNotBlank()) {
                connectGateway()
            }
        }

        _status.value = DiscordStatus(
            state = DiscordStateKind.CONNECTING,
            message = "Ready (${newSettings.mode.label})",
        )
    }

    fun updatePlayback(
        track: Track?,
        isPlaying: Boolean,
        positionMs: Long,
        durationMs: Long,
        force: Boolean = false,
    ) {
        val cfg = settings
        if (!cfg.enabled) return

        val shouldShow = track != null && (isPlaying || cfg.showWhenPaused)
        if (!shouldShow) {
            if (force || lastTrackKey.isNotEmpty() || lastPlaying) {
                clearAll()
            }
            return
        }

        val nowMs = System.currentTimeMillis()
        val key = "${track.videoId}|${track.title}|${track.artist}|${cfg.displayStyle.key}"
        val expectedStartMs = nowMs - positionMs.coerceAtLeast(0L)
        val drifted = isPlaying && cfg.showTimestamps && abs(expectedStartMs - lastStartEpochMs) > 3500L
        val stateChanged = key != lastTrackKey || isPlaying != lastPlaying || drifted

        if (!force && !stateChanged && (nowMs - lastRelayPushMs) < 12_000L) {
            return
        }

        lastTrackKey = key
        lastPlaying = isPlaying
        lastStartEpochMs = expectedStartMs
        lastRelayPushMs = nowMs

        scope.launch {
            val artUrl = if (cfg.showArtwork) resolveArtworkUrl(track) else ""
            val wantsRelay = cfg.mode == DiscordMode.RELAY || cfg.mode == DiscordMode.BOTH
            val wantsGateway = cfg.mode == DiscordMode.GATEWAY || cfg.mode == DiscordMode.BOTH

            var relayOk = false
            var gatewayOk = false
            val errors = mutableListOf<String>()

            if (wantsRelay) {
                val base = cfg.relayUrl.trim().trimEnd('/')
                if (base.isBlank()) {
                    errors.add("Relay URL empty")
                } else {
                    val res = pushRelay(base, track, isPlaying, positionMs, durationMs, artUrl, cfg)
                    relayOk = res.first
                    if (!relayOk && !res.second.isNullOrBlank()) {
                        errors.add("Relay: ${res.second}")
                    }
                }
            }

            if (wantsGateway) {
                if (cfg.gatewayToken.isBlank()) {
                    errors.add("Gateway token empty")
                } else {
                    val resolvedAsset = if (cfg.showArtwork && artUrl.isNotBlank()) {
                        resolveDiscordExternalAsset(artUrl, cfg)
                    } else ""
                    val activity = buildGatewayActivity(
                        track = track,
                        isPlaying = isPlaying,
                        positionMs = positionMs,
                        durationMs = durationMs,
                        artAsset = resolvedAsset,
                        cfg = cfg,
                    )
                    pendingActivity = activity
                    if (gatewayReady && webSocket != null) {
                        sendGatewayPresence(activity)
                        gatewayOk = true
                    } else {
                        connectGateway()
                        errors.add("Gateway connecting...")
                    }
                }
            }

            val anyOk = relayOk || gatewayOk
            _status.value = DiscordStatus(
                state = when {
                    anyOk -> DiscordStateKind.CONNECTED
                    errors.any { it.contains("connecting", ignoreCase = true) } -> DiscordStateKind.CONNECTING
                    else -> DiscordStateKind.ERROR
                },
                message = when {
                    relayOk && gatewayOk -> "Active (Relay + Gateway)"
                    relayOk -> "Active via PC Relay"
                    gatewayOk -> "Active via Discord Gateway"
                    errors.isNotEmpty() -> errors.joinToString(" • ")
                    else -> "Waiting for playback"
                },
                relayOk = relayOk,
                gatewayOk = gatewayOk,
                lastTrack = "${track.title} — ${track.artist}",
                updatedAtMs = System.currentTimeMillis(),
            )
        }
    }

    fun sendTest() {
        val sample = Track(
            videoId = "sung_test",
            title = "Sung+ Discord Test",
            artist = "Sung+ on Pixel 10",
            album = "Rich Presence Connected",
            durationSec = 180L,
            artUrl = null,
        )
        val cfg = settings
        if (!cfg.enabled) {
            _status.value = DiscordStatus(DiscordStateKind.ERROR, "Enable Discord RPC first")
            return
        }
        lastTrackKey = ""
        updatePlayback(sample, isPlaying = true, positionMs = 15_000L, durationMs = 180_000L, force = true)
    }

    fun clearAll() {
        lastTrackKey = ""
        lastPlaying = false
        lastStartEpochMs = 0L
        pendingActivity = null

        val cfg = settings
        scope.launch {
            if (cfg.mode == DiscordMode.RELAY || cfg.mode == DiscordMode.BOTH) {
                if (cfg.relayUrl.isNotBlank()) clearRelay(cfg.relayUrl)
            }
            if ((cfg.mode == DiscordMode.GATEWAY || cfg.mode == DiscordMode.BOTH) && gatewayReady) {
                sendGatewayPresence(null)
            }
            _status.value = DiscordStatus(
                state = if (cfg.enabled) DiscordStateKind.CONNECTING else DiscordStateKind.OFF,
                message = if (cfg.enabled) "Idle (cleared)" else "Disabled",
                relayOk = false,
                gatewayOk = gatewayReady,
                updatedAtMs = System.currentTimeMillis(),
            )
        }
    }

    fun release() {
        disconnectGateway()
        scope.cancel()
    }

    // ---- PC Relay HTTP client ----

    private fun pushRelay(
        baseUrl: String,
        track: Track,
        isPlaying: Boolean,
        positionMs: Long,
        durationMs: Long,
        artUrl: String,
        cfg: DiscordSettings,
    ): Pair<Boolean, String?> = runCatching {
        val body = JSONObject()
            .put("title", track.title)
            .put("artist", track.artist)
            .put("album", track.album.orEmpty())
            .put("video_id", track.videoId)
            .put("art_url", artUrl)
            .put("is_playing", isPlaying)
            .put("status", if (isPlaying) "Playing" else "Paused")
            .put("position_ms", positionMs.coerceAtLeast(0L))
            .put("duration_ms", durationMs.coerceAtLeast(0L))
            .put("display_style", cfg.displayStyle.key)
            .put("show_timestamps", cfg.showTimestamps)
            .put("show_artwork", cfg.showArtwork)
            .put("client_id", cfg.applicationId)
            .put("source", "Sung+ Android")

        val req = Request.Builder()
            .url("$baseUrl/api/presence")
            .post(body.toString().toRequestBody(jsonType))
            .build()

        http.newCall(req).execute().use { resp ->
            if (resp.isSuccessful) {
                true to null
            } else {
                val msg = runCatching {
                    JSONObject(resp.body?.string().orEmpty()).optString("error")
                }.getOrNull().orEmpty().ifBlank { "HTTP ${resp.code}" }
                false to msg
            }
        }
    }.getOrElse { err ->
        false to (err.message ?: "Unreachable")
    }

    private fun clearRelay(rawBaseUrl: String) {
        val base = rawBaseUrl.trim().trimEnd('/')
        if (base.isBlank()) return
        runCatching {
            val req = Request.Builder()
                .url("$base/api/clear")
                .post("{}".toRequestBody(jsonType))
                .build()
            http.newCall(req).execute().close()
        }
    }

    // ---- Artwork helpers ----

    private fun resolveArtworkUrl(track: Track): String {
        val direct = track.artUrl.orEmpty()
        if (direct.startsWith("https://") && direct.length <= 250) return direct
        if (track.title.isBlank()) return ""
        val cacheKey = "${track.artist.lowercase()}|${track.title.lowercase()}"
        itunesArtCache[cacheKey]?.let { return it }

        val query = "${track.artist} ${track.title}".trim()
        val found = runCatching {
            val encoded = URLEncoder.encode(query, "UTF-8")
            val req = Request.Builder()
                .url("https://itunes.apple.com/search?term=$encoded&entity=song&limit=1")
                .build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use ""
                val results = JSONObject(resp.body?.string().orEmpty()).optJSONArray("results")
                val raw = results?.optJSONObject(0)?.optString("artworkUrl100").orEmpty()
                if (raw.startsWith("https://")) raw.replace("100x100bb", "512x512bb") else ""
            }
        }.getOrDefault("")
        if (found.isNotBlank()) itunesArtCache[cacheKey] = found
        return found
    }

    private fun resolveDiscordExternalAsset(imageUrl: String, cfg: DiscordSettings): String {
        if (!imageUrl.startsWith("https://")) return ""
        externalAssetCache[imageUrl]?.let { return it }
        if (cfg.applicationId.isNotBlank() && cfg.gatewayToken.isNotBlank()) {
            val proxied = runCatching {
                val payload = JSONObject().put("urls", JSONArray().put(imageUrl))
                val req = Request.Builder()
                    .url("https://discord.com/api/v10/applications/${cfg.applicationId}/external-assets")
                    .header("Authorization", cfg.gatewayToken)
                    .post(payload.toString().toRequestBody(jsonType))
                    .build()
                http.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) return@use ""
                    val arr = JSONArray(resp.body?.string().orEmpty())
                    val path = arr.optJSONObject(0)?.optString("external_asset_path").orEmpty()
                    if (path.isNotBlank()) "mp:$path" else ""
                }
            }.getOrDefault("")
            if (proxied.isNotBlank()) {
                externalAssetCache[imageUrl] = proxied
                return proxied
            }
        }
        return ""
    }

    // ---- Direct Discord Gateway WebSocket client ----

    private fun connectGateway() {
        val cfg = settings
        if (!cfg.enabled || cfg.gatewayToken.isBlank()) return
        if (gatewayConnecting || gatewayReady) return
        gatewayConnecting = true

        val req = Request.Builder()
            .url("wss://gateway.discord.gg/?v=10&encoding=json")
            .build()

        webSocket = wsClient.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                reconnectAttempts.set(0)
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                handleGatewayMessage(webSocket, text)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                gatewayReady = false
                gatewayConnecting = false
                heartbeatJob?.cancel()
                _status.value = _status.value.copy(
                    state = DiscordStateKind.ERROR,
                    gatewayOk = false,
                    message = "Gateway error: ${t.message ?: "disconnected"}",
                )
                scheduleReconnect()
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                gatewayReady = false
                gatewayConnecting = false
                heartbeatJob?.cancel()
                if (code == 4004) {
                    _status.value = _status.value.copy(
                        state = DiscordStateKind.ERROR,
                        gatewayOk = false,
                        message = "Gateway auth failed (check token)",
                    )
                    return
                }
                if (settings.enabled && (settings.mode == DiscordMode.GATEWAY || settings.mode == DiscordMode.BOTH)) {
                    scheduleReconnect()
                }
            }
        })
    }

    private fun handleGatewayMessage(ws: WebSocket, raw: String) {
        val msg = runCatching { JSONObject(raw) }.getOrNull() ?: return
        if (msg.has("s") && !msg.isNull("s")) {
            seq.set(msg.optLong("s", -1L))
        }
        when (msg.optInt("op", -1)) {
            10 -> { // HELLO
                val intervalMs = msg.optJSONObject("d")?.optLong("heartbeat_interval", 41250L) ?: 41250L
                startHeartbeat(ws, intervalMs)
                sendIdentify(ws)
            }
            1 -> sendHeartbeat(ws)
            0 -> {
                if (msg.optString("t") == "READY") {
                    gatewayReady = true
                    gatewayConnecting = false
                    pendingActivity?.let { sendGatewayPresence(it) }
                    _status.value = _status.value.copy(
                        state = DiscordStateKind.CONNECTED,
                        gatewayOk = true,
                        message = "Gateway connected",
                    )
                }
            }
            7, 9 -> {
                ws.close(1000, "reconnect")
            }
        }
    }

    private fun startHeartbeat(ws: WebSocket, intervalMs: Long) {
        heartbeatJob?.cancel()
        heartbeatJob = scope.launch {
            while (isActive) {
                delay(intervalMs.coerceAtLeast(10_000L))
                sendHeartbeat(ws)
            }
        }
    }

    private fun sendHeartbeat(ws: WebSocket) {
        val s = seq.get()
        val payload = JSONObject()
            .put("op", 1)
            .put("d", if (s >= 0) s else JSONObject.NULL)
        ws.send(payload.toString())
    }

    private fun sendIdentify(ws: WebSocket) {
        val token = settings.gatewayToken.trim()
        if (token.isBlank()) return
        val props = JSONObject()
            .put("os", "Android")
            .put("browser", "Discord Android")
            .put("device", "Pixel 10")
        val identify = JSONObject()
            .put("op", 2)
            .put(
                "d",
                JSONObject()
                    .put("token", token)
                    .put("intents", 0)
                    .put("properties", props)
                    .put("presence", JSONObject().put("status", "online").put("afk", false)),
            )
        ws.send(identify.toString())
    }

    private fun buildGatewayActivity(
        track: Track,
        isPlaying: Boolean,
        positionMs: Long,
        durationMs: Long,
        artAsset: String,
        cfg: DiscordSettings,
    ): JSONObject {
        val nowMs = System.currentTimeMillis()
        val activity = JSONObject()
            .put("name", "Sung")
            .put("type", 2) // LISTENING
            .put("status_display_type", cfg.displayStyle.apiValue)
            .put("details", track.title.take(128))
            .put("state", track.artist.ifBlank { "Sung+" }.take(128))

        if (cfg.applicationId.isNotBlank() && cfg.applicationId.all { it.isDigit() }) {
            activity.put("application_id", cfg.applicationId)
        }

        if (isPlaying && cfg.showTimestamps) {
            val startMs = (nowMs - positionMs.coerceAtLeast(0L)).coerceAtLeast(0L)
            val ts = JSONObject().put("start", startMs)
            if (durationMs > 0L) {
                ts.put("end", startMs + durationMs)
            }
            activity.put("timestamps", ts)
        }

        val assets = JSONObject()
        if (artAsset.isNotBlank()) {
            assets.put("large_image", artAsset)
        }
        val albumText = track.album?.takeIf { it.isNotBlank() }
        if (albumText != null) {
            assets.put("large_text", albumText.take(128))
        } else if (!isPlaying) {
            assets.put("large_text", "Paused")
        }
        if (assets.length() > 0) {
            activity.put("assets", assets)
        }

        return activity
    }

    private fun sendGatewayPresence(activity: JSONObject?) {
        val ws = webSocket ?: return
        val activities = JSONArray()
        if (activity != null) activities.put(activity)
        val payload = JSONObject()
            .put("op", 3)
            .put(
                "d",
                JSONObject()
                    .put("since", JSONObject.NULL)
                    .put("activities", activities)
                    .put("status", "online")
                    .put("afk", false),
            )
        ws.send(payload.toString())
    }

    private fun scheduleReconnect() {
        reconnectJob?.cancel()
        val attempt = reconnectAttempts.incrementAndGet().coerceAtMost(6)
        val delayMs = (2000L * (1L shl (attempt - 1))).coerceAtMost(60_000L)
        reconnectJob = scope.launch {
            delay(delayMs)
            if (settings.enabled && (settings.mode == DiscordMode.GATEWAY || settings.mode == DiscordMode.BOTH)) {
                connectGateway()
            }
        }
    }

    private fun disconnectGateway() {
        reconnectJob?.cancel()
        heartbeatJob?.cancel()
        gatewayReady = false
        gatewayConnecting = false
        runCatching { webSocket?.close(1000, "closed") }
        webSocket = null
    }
}
