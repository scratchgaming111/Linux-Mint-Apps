package com.sung.player.plus.catalog

import com.sung.player.plus.model.CollectionDetail
import com.sung.player.plus.model.CollectionItem
import com.sung.player.plus.model.CollectionKind
import com.sung.player.plus.model.MusicServerConfig
import com.sung.player.plus.model.ServerType
import com.sung.player.plus.model.Track
import com.sung.player.plus.model.TrackSource
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.net.URLEncoder
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * Native Subsonic / Navidrome (OpenSubsonic) & Jellyfin server client.
 * Ported from Sung's `sung-server` crate.
 */
object MusicServerClient {
    private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
    private val http = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .build()

    private fun enc(s: String): String = URLEncoder.encode(s, "UTF-8")

    private fun md5(input: String): String =
        MessageDigest.getInstance("MD5").digest(input.toByteArray())
            .joinToString("") { "%02x".format(it) }

    private fun subsonicAuth(cfg: MusicServerConfig): String {
        val salt = UUID.randomUUID().toString().take(10)
        val token = md5(cfg.passwordOrToken + salt)
        return "u=${enc(cfg.username)}&t=$token&s=$salt&v=1.16.1&c=SungPlus&f=json"
    }

    private fun subsonicUrl(cfg: MusicServerConfig, endpoint: String, params: String = ""): String {
        val base = cfg.url.trim().trimEnd('/')
        val extra = if (params.isNotBlank()) "&$params" else ""
        return "$base/rest/$endpoint.view?${subsonicAuth(cfg)}$extra"
    }

    suspend fun testConnection(cfg: MusicServerConfig): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val base = cfg.url.trim().trimEnd('/')
            require(base.startsWith("http")) { "Server URL must start with http:// or https://" }
            when (cfg.type) {
                ServerType.SUBSONIC -> {
                    val req = Request.Builder().url(subsonicUrl(cfg, "ping")).build()
                    http.newCall(req).execute().use { resp ->
                        if (!resp.isSuccessful) throw IllegalStateException("HTTP ${resp.code}")
                        val root = JSONObject(resp.body?.string().orEmpty()).optJSONObject("subsonic-response")
                        val status = root?.optString("status")
                        if (status != "ok") {
                            val err = root?.optJSONObject("error")?.optString("message").orEmpty()
                            throw IllegalStateException(err.ifBlank { "Auth failed" })
                        }
                        "Connected • Subsonic v${root.optString("version")}"
                    }
                }
                ServerType.JELLYFIN -> {
                    val req = Request.Builder()
                        .url("$base/System/Info/Public")
                        .build()
                    http.newCall(req).execute().use { resp ->
                        if (!resp.isSuccessful) throw IllegalStateException("HTTP ${resp.code}")
                        val obj = JSONObject(resp.body?.string().orEmpty())
                        "Connected • Jellyfin ${obj.optString("Version")} (${obj.optString("ServerName")})"
                    }
                }
            }
        }
    }

    suspend fun browseAlbums(cfg: MusicServerConfig): List<CollectionItem> = withContext(Dispatchers.IO) {
        val base = cfg.url.trim().trimEnd('/')
        when (cfg.type) {
            ServerType.SUBSONIC -> {
                val url = subsonicUrl(cfg, "getAlbumList2", "type=newest&size=40")
                val req = Request.Builder().url(url).build()
                http.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) return@use emptyList()
                    val list = JSONObject(resp.body?.string().orEmpty())
                        .optJSONObject("subsonic-response")
                        ?.optJSONObject("albumList2")
                        ?.optJSONArray("album") ?: return@use emptyList()
                    (0 until list.length()).mapNotNull { i ->
                        val a = list.optJSONObject(i) ?: return@mapNotNull null
                        val id = a.optString("id").takeIf { it.isNotBlank() } ?: return@mapNotNull null
                        val coverId = a.optString("coverArt")
                        val art = if (coverId.isNotBlank()) subsonicUrl(cfg, "getCoverArt", "id=${enc(coverId)}&size=500") else null
                        CollectionItem(
                            id = "srv_album:$id",
                            kind = CollectionKind.SERVER_ALBUM,
                            title = a.optString("name", "Album"),
                            subtitle = listOfNotNull(a.optString("artist").takeIf { it.isNotBlank() }, a.optInt("year").takeIf { it > 0 }?.toString()).joinToString(" • "),
                            artUrl = art,
                            serverId = cfg.id,
                        )
                    }
                }
            }
            ServerType.JELLYFIN -> {
                val token = jellyfinToken(cfg)
                val req = Request.Builder()
                    .url("$base/Items?IncludeItemTypes=MusicAlbum&Recursive=true&Limit=40&SortBy=DateCreated&SortOrder=Descending")
                    .header("X-Emby-Token", token)
                    .build()
                http.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) return@use emptyList()
                    val items = JSONObject(resp.body?.string().orEmpty()).optJSONArray("Items") ?: return@use emptyList()
                    (0 until items.length()).mapNotNull { i ->
                        val a = items.optJSONObject(i) ?: return@mapNotNull null
                        val id = a.optString("Id").takeIf { it.isNotBlank() } ?: return@mapNotNull null
                        CollectionItem(
                            id = "srv_album:$id",
                            kind = CollectionKind.SERVER_ALBUM,
                            title = a.optString("Name", "Album"),
                            subtitle = a.optString("AlbumArtist"),
                            artUrl = "$base/Items/$id/Images/Primary?maxWidth=500",
                            serverId = cfg.id,
                        )
                    }
                }
            }
        }
    }

    suspend fun browsePlaylists(cfg: MusicServerConfig): List<CollectionItem> = withContext(Dispatchers.IO) {
        val base = cfg.url.trim().trimEnd('/')
        when (cfg.type) {
            ServerType.SUBSONIC -> {
                val req = Request.Builder().url(subsonicUrl(cfg, "getPlaylists")).build()
                http.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) return@use emptyList()
                    val list = JSONObject(resp.body?.string().orEmpty())
                        .optJSONObject("subsonic-response")
                        ?.optJSONObject("playlists")
                        ?.optJSONArray("playlist") ?: return@use emptyList()
                    (0 until list.length()).mapNotNull { i ->
                        val p = list.optJSONObject(i) ?: return@mapNotNull null
                        val id = p.optString("id").takeIf { it.isNotBlank() } ?: return@mapNotNull null
                        val coverId = p.optString("coverArt")
                        CollectionItem(
                            id = "srv_pl:$id",
                            kind = CollectionKind.SERVER_PLAYLIST,
                            title = p.optString("name", "Playlist"),
                            subtitle = "${p.optInt("songCount")} songs",
                            artUrl = if (coverId.isNotBlank()) subsonicUrl(cfg, "getCoverArt", "id=${enc(coverId)}&size=500") else null,
                            serverId = cfg.id,
                        )
                    }
                }
            }
            ServerType.JELLYFIN -> {
                val token = jellyfinToken(cfg)
                val req = Request.Builder()
                    .url("$base/Items?IncludeItemTypes=Playlist&Recursive=true&Limit=40")
                    .header("X-Emby-Token", token)
                    .build()
                http.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) return@use emptyList()
                    val items = JSONObject(resp.body?.string().orEmpty()).optJSONArray("Items") ?: return@use emptyList()
                    (0 until items.length()).mapNotNull { i ->
                        val p = items.optJSONObject(i) ?: return@mapNotNull null
                        val id = p.optString("Id").takeIf { it.isNotBlank() } ?: return@mapNotNull null
                        CollectionItem(
                            id = "srv_pl:$id",
                            kind = CollectionKind.SERVER_PLAYLIST,
                            title = p.optString("Name", "Playlist"),
                            subtitle = "Jellyfin Playlist",
                            artUrl = "$base/Items/$id/Images/Primary?maxWidth=500",
                            serverId = cfg.id,
                        )
                    }
                }
            }
        }
    }

    suspend fun albumDetail(cfg: MusicServerConfig, rawAlbumId: String): CollectionDetail = withContext(Dispatchers.IO) {
        val id = rawAlbumId.removePrefix("srv_album:")
        val base = cfg.url.trim().trimEnd('/')
        when (cfg.type) {
            ServerType.SUBSONIC -> {
                val req = Request.Builder().url(subsonicUrl(cfg, "getAlbum", "id=${enc(id)}")).build()
                http.newCall(req).execute().use { resp ->
                    val album = JSONObject(resp.body?.string().orEmpty())
                        .optJSONObject("subsonic-response")?.optJSONObject("album")
                    val title = album?.optString("name").orEmpty().ifBlank { "Album" }
                    val artist = album?.optString("artist").orEmpty()
                    val coverId = album?.optString("coverArt").orEmpty()
                    val art = if (coverId.isNotBlank()) subsonicUrl(cfg, "getCoverArt", "id=${enc(coverId)}&size=500") else null
                    val songs = album?.optJSONArray("song")
                    val tracks = (0 until (songs?.length() ?: 0)).mapNotNull { i ->
                        songs?.optJSONObject(i)?.let { subsonicSongToTrack(cfg, it, art) }
                    }
                    CollectionDetail(CollectionItem(rawAlbumId, CollectionKind.SERVER_ALBUM, title, artist, art, serverId = cfg.id), tracks)
                }
            }
            ServerType.JELLYFIN -> {
                val token = jellyfinToken(cfg)
                val req = Request.Builder()
                    .url("$base/Items?ParentId=$id&IncludeItemTypes=Audio&SortBy=IndexNumber")
                    .header("X-Emby-Token", token)
                    .build()
                http.newCall(req).execute().use { resp ->
                    val items = JSONObject(resp.body?.string().orEmpty()).optJSONArray("Items")
                    val art = "$base/Items/$id/Images/Primary?maxWidth=500"
                    val tracks = (0 until (items?.length() ?: 0)).mapNotNull { i ->
                        items?.optJSONObject(i)?.let { jellyfinItemToTrack(cfg, token, it, art) }
                    }
                    CollectionDetail(CollectionItem(rawAlbumId, CollectionKind.SERVER_ALBUM, tracks.firstOrNull()?.album ?: "Album", tracks.firstOrNull()?.artist.orEmpty(), art, serverId = cfg.id), tracks)
                }
            }
        }
    }

    suspend fun playlistDetail(cfg: MusicServerConfig, rawPlaylistId: String): CollectionDetail = withContext(Dispatchers.IO) {
        val id = rawPlaylistId.removePrefix("srv_pl:")
        val base = cfg.url.trim().trimEnd('/')
        when (cfg.type) {
            ServerType.SUBSONIC -> {
                val req = Request.Builder().url(subsonicUrl(cfg, "getPlaylist", "id=${enc(id)}")).build()
                http.newCall(req).execute().use { resp ->
                    val pl = JSONObject(resp.body?.string().orEmpty())
                        .optJSONObject("subsonic-response")?.optJSONObject("playlist")
                    val title = pl?.optString("name").orEmpty().ifBlank { "Playlist" }
                    val coverId = pl?.optString("coverArt").orEmpty()
                    val art = if (coverId.isNotBlank()) subsonicUrl(cfg, "getCoverArt", "id=${enc(coverId)}&size=500") else null
                    val entries = pl?.optJSONArray("entry")
                    val tracks = (0 until (entries?.length() ?: 0)).mapNotNull { i ->
                        entries?.optJSONObject(i)?.let { subsonicSongToTrack(cfg, it, art) }
                    }
                    CollectionDetail(CollectionItem(rawPlaylistId, CollectionKind.SERVER_PLAYLIST, title, "${tracks.size} songs", art, serverId = cfg.id), tracks)
                }
            }
            ServerType.JELLYFIN -> {
                val token = jellyfinToken(cfg)
                val req = Request.Builder()
                    .url("$base/Items?ParentId=$id&IncludeItemTypes=Audio")
                    .header("X-Emby-Token", token)
                    .build()
                http.newCall(req).execute().use { resp ->
                    val items = JSONObject(resp.body?.string().orEmpty()).optJSONArray("Items")
                    val art = "$base/Items/$id/Images/Primary?maxWidth=500"
                    val tracks = (0 until (items?.length() ?: 0)).mapNotNull { i ->
                        items?.optJSONObject(i)?.let { jellyfinItemToTrack(cfg, token, it, art) }
                    }
                    CollectionDetail(CollectionItem(rawPlaylistId, CollectionKind.SERVER_PLAYLIST, "Jellyfin Playlist", "${tracks.size} songs", art, serverId = cfg.id), tracks)
                }
            }
        }
    }

    suspend fun search(cfg: MusicServerConfig, query: String): List<Track> = withContext(Dispatchers.IO) {
        val base = cfg.url.trim().trimEnd('/')
        when (cfg.type) {
            ServerType.SUBSONIC -> {
                val req = Request.Builder().url(subsonicUrl(cfg, "search3", "query=${enc(query)}&songCount=30&albumCount=0&artistCount=0")).build()
                http.newCall(req).execute().use { resp ->
                    val songs = JSONObject(resp.body?.string().orEmpty())
                        .optJSONObject("subsonic-response")?.optJSONObject("searchResult3")?.optJSONArray("song")
                    (0 until (songs?.length() ?: 0)).mapNotNull { i ->
                        songs?.optJSONObject(i)?.let { subsonicSongToTrack(cfg, it, null) }
                    }
                }
            }
            ServerType.JELLYFIN -> {
                val token = jellyfinToken(cfg)
                val req = Request.Builder()
                    .url("$base/Items?SearchTerm=${enc(query)}&IncludeItemTypes=Audio&Recursive=true&Limit=30")
                    .header("X-Emby-Token", token)
                    .build()
                http.newCall(req).execute().use { resp ->
                    val items = JSONObject(resp.body?.string().orEmpty()).optJSONArray("Items")
                    (0 until (items?.length() ?: 0)).mapNotNull { i ->
                        items?.optJSONObject(i)?.let { jellyfinItemToTrack(cfg, token, it, null) }
                    }
                }
            }
        }
    }

    private fun subsonicSongToTrack(cfg: MusicServerConfig, s: JSONObject, fallbackArt: String?): Track? {
        val id = s.optString("id").takeIf { it.isNotBlank() } ?: return null
        val coverId = s.optString("coverArt")
        val art = if (coverId.isNotBlank()) subsonicUrl(cfg, "getCoverArt", "id=${enc(coverId)}&size=500") else fallbackArt
        return Track(
            videoId = "subsonic:${cfg.id}:$id",
            title = s.optString("title", "Track"),
            artist = s.optString("artist"),
            album = s.optString("album").takeIf { it.isNotBlank() },
            durationSec = s.optLong("duration").takeIf { it > 0 },
            artUrl = art,
            source = TrackSource.SUBSONIC,
            directUri = subsonicUrl(cfg, "stream", "id=${enc(id)}"),
            genre = s.optString("genre").takeIf { it.isNotBlank() },
            year = s.optInt("year").takeIf { it > 0 },
            serverId = cfg.id,
        )
    }

    private fun jellyfinToken(cfg: MusicServerConfig): String {
        val base = cfg.url.trim().trimEnd('/')
        if (cfg.username.isBlank()) return cfg.passwordOrToken.trim()
        val body = JSONObject().put("Username", cfg.username).put("Pw", cfg.passwordOrToken)
        val req = Request.Builder()
            .url("$base/Users/AuthenticateByName")
            .header("X-Emby-Authorization", "MediaBrowser Client=\"SungPlus\", Device=\"Pixel 10\", DeviceId=\"sung-pixel10\", Version=\"2.0\"")
            .post(body.toString().toRequestBody(JSON_TYPE))
            .build()
        return runCatching {
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use cfg.passwordOrToken.trim()
                JSONObject(resp.body?.string().orEmpty()).optString("AccessToken").ifBlank { cfg.passwordOrToken.trim() }
            }
        }.getOrDefault(cfg.passwordOrToken.trim())
    }

    private fun jellyfinItemToTrack(cfg: MusicServerConfig, token: String, obj: JSONObject, fallbackArt: String?): Track? {
        val id = obj.optString("Id").takeIf { it.isNotBlank() } ?: return null
        val base = cfg.url.trim().trimEnd('/')
        val ticks = obj.optLong("RunTimeTicks", 0L)
        val artists = obj.optJSONArray("Artists")
        val artist = if (artists != null && artists.length() > 0) {
            (0 until artists.length()).joinToString(", ") { artists.optString(it) }
        } else obj.optString("AlbumArtist")
        return Track(
            videoId = "jellyfin:${cfg.id}:$id",
            title = obj.optString("Name", "Track"),
            artist = artist,
            album = obj.optString("Album").takeIf { it.isNotBlank() },
            durationSec = if (ticks > 0) ticks / 10_000_000L else null,
            artUrl = "$base/Items/$id/Images/Primary?maxWidth=500".takeIf { fallbackArt == null } ?: fallbackArt,
            source = TrackSource.JELLYFIN,
            directUri = "$base/Audio/$id/universal?static=true&api_key=${enc(token)}",
            year = obj.optInt("ProductionYear").takeIf { it > 0 },
            serverId = cfg.id,
        )
    }
}
