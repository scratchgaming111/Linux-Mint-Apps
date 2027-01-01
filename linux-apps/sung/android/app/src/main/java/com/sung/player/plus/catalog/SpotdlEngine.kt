package com.sung.player.plus.catalog

import android.content.Context
import com.sung.player.plus.audio.OfflineCacheManager
import com.sung.player.plus.model.SearchFilter
import com.sung.player.plus.model.SpotdlJob
import com.sung.player.plus.model.SpotdlJobState
import com.sung.player.plus.model.SpotdlMode
import com.sung.player.plus.model.SpotdlPreset
import com.sung.player.plus.model.SpotdlSettings
import com.sung.player.plus.model.Track
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.net.URLEncoder
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * SpotDL / Spotify Downloader engine for Sung+ Pixel 10.
 * Ported from `0002-spotdl-integration.patch`.
 *
 * Supports two modes:
 *   1) On Pixel 10 (standalone): resolves Spotify track/album/playlist metadata via Spotify oEmbed
 *      and public embed pages -> matches each track on YouTube Music -> downloads offline audio!
 *   2) PC spotDL Relay: dispatches URL straight to your Linux Mint PC (`sung_sync_server.py`
 *      `/api/spotdl/start`) when running.
 */
object SpotdlEngine {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
    private val SPOTIFY_REGEX = Regex("""(https?://open\.spotify\.com/(?:intl-[a-z]+/)?(track|album|playlist)/([A-Za-z0-9]+)|spotify:(track|album|playlist):([A-Za-z0-9]+))""")
    private val EMBED_TITLE_REGEX = Regex(""""title"\s*:\s*"([^"]+)"""")
    private val EMBED_SUBTITLE_REGEX = Regex(""""subtitle"\s*:\s*"([^"]+)"""")
    private val TRACKLIST_REGEX = Regex(""""uri"\s*:\s*"spotify:track:([A-Za-z0-9]+)"\s*,\s*"title"\s*:\s*"([^"]+)"(?:\s*,\s*"subtitle"\s*:\s*"([^"]+)")?""")

    private val http = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build()

    private val _jobs = MutableStateFlow<List<SpotdlJob>>(emptyList())
    val jobs: StateFlow<List<SpotdlJob>> = _jobs.asStateFlow()

    fun isSpotifyUrl(text: String): Boolean = SPOTIFY_REGEX.containsMatchIn(text)

    fun extractSpotifyUrl(text: String): String? = SPOTIFY_REGEX.find(text)?.value

    fun clearFinished() {
        _jobs.value = _jobs.value.filter { it.state in listOf(SpotdlJobState.QUEUED, SpotdlJobState.RESOLVING, SpotdlJobState.DOWNLOADING) }
    }

    fun cancelJob(id: String) {
        updateJob(id) {
            if (it.state in listOf(SpotdlJobState.QUEUED, SpotdlJobState.RESOLVING, SpotdlJobState.DOWNLOADING)) {
                it.copy(state = SpotdlJobState.CANCELLED, message = "Cancelled")
            } else it
        }
    }

    fun enqueue(
        context: Context,
        rawUrl: String,
        settings: SpotdlSettings,
        relayUrl: String,
        onOfflineSaved: (() -> Unit)? = null,
    ) {
        val url = rawUrl.trim()
        if (url.isEmpty()) return
        val jobId = UUID.randomUUID().toString().take(8)
        val initial = SpotdlJob(
            id = jobId,
            sourceUrl = url,
            title = if (isSpotifyUrl(url)) "Resolving Spotify link…" else url,
            state = SpotdlJobState.RESOLVING,
            message = if (settings.mode == SpotdlMode.PC_RELAY) "Sending to PC spotDL relay…" else "Reading metadata…",
        )
        _jobs.value = listOf(initial) + _jobs.value

        scope.launch {
            if (settings.mode == SpotdlMode.PC_RELAY) {
                val relayOk = sendToPcRelay(jobId, url, settings, relayUrl)
                if (relayOk) return@launch
                updateJob(jobId) { it.copy(message = "PC relay unreachable — falling back to Pixel 10…") }
            }
            runOnDevice(context.applicationContext, jobId, url, settings, onOfflineSaved)
        }
    }

    private suspend fun sendToPcRelay(jobId: String, url: String, settings: SpotdlSettings, relayUrl: String): Boolean =
        withContext(Dispatchers.IO) {
            val base = relayUrl.trim().trimEnd('/')
            if (!base.startsWith("http")) return@withContext false
            runCatching {
                val body = JSONObject()
                    .put("url", url)
                    .put("format", settings.format.key)
                    .put("preset", settings.preset.key)
                val req = Request.Builder()
                    .url("$base/api/spotdl/start")
                    .post(body.toString().toRequestBody(JSON_TYPE))
                    .build()
                http.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) return@use false
                    val obj = JSONObject(resp.body?.string().orEmpty())
                    val msg = obj.optString("message").ifBlank { "Queued on Linux Mint PC spotDL" }
                    updateJob(jobId) {
                        it.copy(
                            title = obj.optString("title").ifBlank { url },
                            state = SpotdlJobState.DONE,
                            progress = 1f,
                            message = msg,
                        )
                    }
                    true
                }
            }.getOrDefault(false)
        }

    private suspend fun runOnDevice(
        context: Context,
        jobId: String,
        url: String,
        settings: SpotdlSettings,
        onOfflineSaved: (() -> Unit)?,
    ) {
        try {
            val match = SPOTIFY_REGEX.find(url)
            val queries = if (match != null) {
                val kind = match.groupValues[2].ifBlank { match.groupValues[4] }
                val spotifyId = match.groupValues[3].ifBlank { match.groupValues[5] }
                resolveSpotifyQueries(kind, spotifyId)
            } else {
                listOf(Triple(url, "", null))
            }

            if (queries.isEmpty()) {
                updateJob(jobId) { it.copy(state = SpotdlJobState.FAILED, message = "Could not read Spotify metadata") }
                return
            }

            val first = queries.first()
            updateJob(jobId) { it.copy(title = first.first, artist = first.second, artUrl = first.third) }

            // If album/playlist, fan out child jobs
            if (queries.size > 1) {
                val children = queries.mapIndexed { idx, q ->
                    SpotdlJob(
                        id = "${jobId}_$idx",
                        sourceUrl = url,
                        title = q.first,
                        artist = q.second,
                        artUrl = q.third,
                        state = SpotdlJobState.QUEUED,
                        message = "Waiting in batch (${idx + 1}/${queries.size})",
                    )
                }
                _jobs.value = children + _jobs.value.filterNot { it.id == jobId }
                for (child in children) {
                    if (_jobs.value.firstOrNull { it.id == child.id }?.state == SpotdlJobState.CANCELLED) continue
                    downloadSingleMatch(context, child.id, child.title, child.artist, child.artUrl, settings, onOfflineSaved)
                }
            } else {
                downloadSingleMatch(context, jobId, first.first, first.second, first.third, settings, onOfflineSaved)
            }
        } catch (e: Exception) {
            updateJob(jobId) { it.copy(state = SpotdlJobState.FAILED, message = e.message ?: "SpotDL error") }
        }
    }

    private suspend fun downloadSingleMatch(
        context: Context,
        jobId: String,
        title: String,
        artist: String,
        fallbackArt: String?,
        settings: SpotdlSettings,
        onOfflineSaved: (() -> Unit)?,
    ) {
        updateJob(jobId) { it.copy(state = SpotdlJobState.RESOLVING, message = "Matching on YouTube Music…") }
        val searchQuery = listOf(title, artist).filter { it.isNotBlank() }.joinToString(" ")
        val result = SungCatalog.search(searchQuery, SearchFilter.SONGS)
        val track: Track = result.tracks.firstOrNull()
            ?: SungCatalog.search(searchQuery, SearchFilter.ALL).tracks.firstOrNull()
            ?: run {
                updateJob(jobId) { it.copy(state = SpotdlJobState.FAILED, message = "No YouTube Music match found") }
                return
            }

        updateJob(jobId) {
            it.copy(
                title = track.title,
                artist = track.artist,
                artUrl = track.artUrl ?: fallbackArt,
                matchedVideoId = track.videoId,
                state = SpotdlJobState.DOWNLOADING,
                progress = 0.05f,
                message = "Downloading ${settings.format.label}…",
            )
        }

        val dl = OfflineCacheManager.downloadTrack(
            context = context,
            track = track,
            preferredExt = settings.format.ext,
            saver = settings.preset == SpotdlPreset.SAVER,
            onProgress = { pct ->
                updateJob(jobId) {
                    it.copy(
                        progress = pct,
                        message = "Downloading ${(pct * 100).toInt()}%…",
                    )
                }
            },
        )
        dl.onSuccess { file ->
            updateJob(jobId) {
                it.copy(
                    state = SpotdlJobState.DONE,
                    progress = 1f,
                    savedPath = file.absolutePath,
                    message = "Saved offline (${file.name})",
                )
            }
            onOfflineSaved?.invoke()
        }.onFailure { err ->
            updateJob(jobId) { it.copy(state = SpotdlJobState.FAILED, message = err.message ?: "Download failed") }
        }
    }

    private fun resolveSpotifyQueries(kind: String, id: String): List<Triple<String, String, String?>> {
        val canonical = "https://open.spotify.com/$kind/$id"
        // Try Spotify embed page first (works for tracks, albums, and playlists!)
        val embedTracks = runCatching {
            val req = Request.Builder()
                .url("https://open.spotify.com/embed/$kind/$id")
                .header("User-Agent", "Mozilla/5.0 (Linux; Android 17; Pixel 10) AppleWebKit/537.36 Chrome/150.0.0.0 Mobile Safari/537.36")
                .build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use emptyList()
                val html = resp.body?.string().orEmpty()
                if (kind == "album" || kind == "playlist") {
                    val found = TRACKLIST_REGEX.findAll(html).map { m ->
                        Triple(unescape(m.groupValues[2]), unescape(m.groupValues[3]), null as String?)
                    }.toList()
                    if (found.isNotEmpty()) return@use found.take(50)
                }
                val title = EMBED_TITLE_REGEX.find(html)?.groupValues?.get(1)?.let(::unescape)
                val sub = EMBED_SUBTITLE_REGEX.find(html)?.groupValues?.get(1)?.let(::unescape).orEmpty()
                if (!title.isNullOrBlank()) listOf(Triple(title, sub, null)) else emptyList()
            }
        }.getOrDefault(emptyList())
        if (embedTracks.isNotEmpty()) return embedTracks

        // Fallback: official Spotify oEmbed endpoint (no API key needed)
        return runCatching {
            val enc = URLEncoder.encode(canonical, "UTF-8")
            val req = Request.Builder().url("https://open.spotify.com/oembed?url=$enc").build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use emptyList()
                val obj = JSONObject(resp.body?.string().orEmpty())
                val title = obj.optString("title")
                val thumb = obj.optString("thumbnail_url").takeIf { it.startsWith("http") }
                if (title.isNotBlank()) listOf(Triple(title, "", thumb)) else emptyList()
            }
        }.getOrDefault(emptyList())
    }

    private fun unescape(s: String): String =
        s.replace("\\u0026", "&").replace("\\u0027", "'").replace("\\\"", "\"").replace("\\/", "/")

    private fun updateJob(id: String, transform: (SpotdlJob) -> SpotdlJob) {
        _jobs.value = _jobs.value.map { if (it.id == id) transform(it) else it }
    }
}
