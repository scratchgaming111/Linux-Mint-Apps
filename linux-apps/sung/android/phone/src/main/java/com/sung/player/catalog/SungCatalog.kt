package com.sung.player.catalog

import com.sung.player.model.CollectionDetail
import com.sung.player.model.CollectionItem
import com.sung.player.model.CollectionKind
import com.sung.player.model.SearchFilter
import com.sung.player.model.SearchResult
import com.sung.player.model.Shelf
import com.sung.player.model.Track
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.Calendar
import java.util.TimeZone
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

/**
 * Direct YouTube Music Innertube catalog client.
 * Ported from Sung's `sung-catalog` crate (`site.rs`, `pages.rs`, `answers.rs`, `rows.rs`).
 * Needs no account, no Python, no ytmusicapi.
 */
object SungCatalog {
    private const val SITE = "https://music.youtube.com"
    private const val BROWSER =
        "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
    private const val COOKIE = "SOCS=CAI"
    private const val DOT = " \u2022 "
    private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()

    private val client = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(12, TimeUnit.SECONDS)
        .build()

    private val visitorId = AtomicReference<String?>(null)

    private fun webRemixVersion(): String {
        val cal = Calendar.getInstance(TimeZone.getTimeZone("UTC"))
        val y = cal.get(Calendar.YEAR)
        val m = cal.get(Calendar.MONTH) + 1
        val d = cal.get(Calendar.DAY_OF_MONTH)
        return "1.%04d%02d%02d.01.00".format(y, m, d)
    }

    private fun ask(endpoint: String, body: JSONObject): JSONObject {
        val ctx = JSONObject()
            .put(
                "client",
                JSONObject()
                    .put("clientName", "WEB_REMIX")
                    .put("clientVersion", webRemixVersion())
                    .put("hl", "en")
                    .put("gl", "US"),
            )
            .put("user", JSONObject())
        body.put("context", ctx)

        val reqBuilder = Request.Builder()
            .url("$SITE/youtubei/v1/$endpoint?alt=json&prettyPrint=false")
            .post(body.toString().toRequestBody(JSON_TYPE))
            .header("User-Agent", BROWSER)
            .header("Origin", SITE)
            .header("Cookie", COOKIE)
            .header("Content-Type", "application/json")
        visitorId.get()?.let { reqBuilder.header("X-Goog-Visitor-Id", it) }

        client.newCall(reqBuilder.build()).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("YouTube Music HTTP ${resp.code}")
            }
            val text = resp.body?.string().orEmpty()
            val json = JSONObject(text)
            if (visitorId.get() == null) {
                val vd = json.optJSONObject("responseContext")?.optString("visitorData")
                if (!vd.isNullOrBlank()) {
                    visitorId.compareAndSet(null, vd)
                }
            }
            return json
        }
    }

    suspend fun home(): List<Shelf> = withContext(Dispatchers.IO) {
        val shelves = mutableListOf<Shelf>()
        val first = ask("browse", JSONObject().put("browseId", "FEmusic_home"))
        var (parsed, next) = parseHome(first)
        shelves.addAll(parsed)
        var pages = 1
        while (!next.isNullOrBlank() && shelves.size < 8 && pages < 4) {
            val cont = ask("browse", JSONObject().put("continuation", next))
            val step = parseHome(cont)
            if (step.first.isEmpty()) break
            shelves.addAll(step.first)
            next = step.second
            pages++
        }
        shelves.filter { it.tracks.isNotEmpty() || it.collections.isNotEmpty() }
    }

    suspend fun search(query: String, filter: SearchFilter): SearchResult =
        withContext(Dispatchers.IO) {
            val q = query.trim()
            if (q.isEmpty()) return@withContext SearchResult()
            val body = JSONObject().put("query", q)
            filter.params?.let { body.put("params", it) }
            val json = ask("search", body)
            parseSearch(json, filter)
        }

    suspend fun album(browseId: String): CollectionDetail = withContext(Dispatchers.IO) {
        val json = ask("browse", JSONObject().put("browseId", browseId))
        val header = findHeader(json)
        val title = runsText(header?.optJSONObject("title")).ifBlank { "Album" }
        val subtitle = runsText(header?.optJSONObject("subtitle"))
        val art = bestThumb(
            header?.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
                ?: header?.optJSONObject("thumbnail")?.optJSONObject("croppedSquareThumbnailRenderer")
                    ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
        )
        val defaultArtist = extractArtistFromSubtitle(subtitle)
        val tracks = mutableListOf<Track>()
        val contents = extractShelfContents(json)
        for (i in 0 until contents.length()) {
            val row = contents.optJSONObject(i)?.optJSONObject("musicResponsiveListItemRenderer")
                ?: continue
            parseListTrack(row, fallbackArt = art, fallbackArtist = defaultArtist, fallbackAlbum = title, fallbackAlbumId = browseId)
                ?.let(tracks::add)
        }
        CollectionDetail(
            item = CollectionItem(browseId, CollectionKind.ALBUM, title, subtitle, art),
            tracks = tracks,
            description = runsText(header?.optJSONObject("description")?.optJSONObject("musicDescriptionShelfRenderer")?.optJSONObject("description")).takeIf { it.isNotBlank() },
        )
    }

    suspend fun playlist(rawId: String): CollectionDetail = withContext(Dispatchers.IO) {
        val cleanId = rawId.removePrefix("VL")
        if (cleanId.startsWith("RD") && !cleanId.startsWith("RDCLAK")) {
            val radio = watchQueue(videoId = null, playlistId = cleanId)
            return@withContext CollectionDetail(
                item = CollectionItem(cleanId, CollectionKind.PLAYLIST, "Mix", "${radio.size} songs", radio.firstOrNull()?.artUrl),
                tracks = radio,
            )
        }
        val json = ask("browse", JSONObject().put("browseId", "VL$cleanId"))
        val header = findHeader(json)
        val title = runsText(header?.optJSONObject("title")).ifBlank { "Playlist" }
        val subtitle = runsText(header?.optJSONObject("subtitle"))
        val art = bestThumb(
            header?.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
                ?: header?.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                    ?.optJSONObject("thumbnails") as? JSONArray
        )
        val tracks = mutableListOf<Track>()
        val contents = extractShelfContents(json)
        for (i in 0 until contents.length()) {
            val row = contents.optJSONObject(i)?.optJSONObject("musicResponsiveListItemRenderer")
                ?: continue
            parseListTrack(row, fallbackArt = art)?.let(tracks::add)
        }
        CollectionDetail(
            item = CollectionItem(cleanId, CollectionKind.PLAYLIST, title, subtitle.ifBlank { "${tracks.size} songs" }, art ?: tracks.firstOrNull()?.artUrl),
            tracks = tracks,
        )
    }

    suspend fun artist(channelId: String): CollectionDetail = withContext(Dispatchers.IO) {
        val json = ask("browse", JSONObject().put("browseId", channelId))
        val header = json.optJSONObject("header")?.optJSONObject("musicImmersiveHeaderRenderer")
            ?: json.optJSONObject("header")?.optJSONObject("musicVisualHeaderRenderer")
            ?: findHeader(json)
        val title = runsText(header?.optJSONObject("title")).ifBlank { "Artist" }
        val desc = runsText(header?.optJSONObject("description")).takeIf { it.isNotBlank() }
        val art = bestThumb(
            header?.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
                ?: header?.optJSONObject("foregroundThumbnail")?.optJSONObject("musicThumbnailRenderer")
                    ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
        )
        val tracks = mutableListOf<Track>()
        val sections = json.optJSONObject("contents")
            ?.optJSONObject("singleColumnBrowseResultsRenderer")
            ?.optJSONArray("tabs")
            ?.optJSONObject(0)
            ?.optJSONObject("tabRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("sectionListRenderer")
            ?.optJSONArray("contents") ?: JSONArray()
        for (i in 0 until sections.length()) {
            val shelf = sections.optJSONObject(i)?.optJSONObject("musicShelfRenderer") ?: continue
            val items = shelf.optJSONArray("contents") ?: continue
            for (j in 0 until items.length()) {
                val row = items.optJSONObject(j)?.optJSONObject("musicResponsiveListItemRenderer")
                    ?: continue
                parseListTrack(row, fallbackArtist = title, fallbackArt = art)?.let(tracks::add)
            }
        }
        CollectionDetail(
            item = CollectionItem(channelId, CollectionKind.ARTIST, title, "${tracks.size} popular songs", art),
            tracks = tracks,
            description = desc,
        )
    }

    /**
     * Fetches the radio / Up Next queue for a song or mix (same `next` endpoint Sung uses).
     */
    suspend fun watchQueue(videoId: String?, playlistId: String? = null): List<Track> =
        withContext(Dispatchers.IO) {
            val body = JSONObject().put("isAudioOnly", true).put("enablePersistentPlaylistPanel", true)
            if (!videoId.isNullOrBlank()) {
                body.put("videoId", videoId)
                body.put("playlistId", playlistId ?: "RDAMVM$videoId")
            } else if (!playlistId.isNullOrBlank()) {
                body.put("playlistId", playlistId)
            } else {
                return@withContext emptyList()
            }
            val json = ask("next", body)
            val tabs = json.optJSONObject("contents")
                ?.optJSONObject("singleColumnMusicWatchNextResultsRenderer")
                ?.optJSONObject("tabbedRenderer")
                ?.optJSONObject("watchNextTabbedResultsRenderer")
                ?.optJSONArray("tabs") ?: return@withContext emptyList()
            val panelContents = tabs.optJSONObject(0)
                ?.optJSONObject("tabRenderer")
                ?.optJSONObject("content")
                ?.optJSONObject("musicQueueRenderer")
                ?.optJSONObject("content")
                ?.optJSONObject("playlistPanelRenderer")
                ?.optJSONArray("contents") ?: return@withContext emptyList()

            val result = mutableListOf<Track>()
            for (i in 0 until panelContents.length()) {
                val r = panelContents.optJSONObject(i)
                    ?.optJSONObject("playlistPanelVideoRenderer") ?: continue
                val vid = r.optString("videoId").takeIf { it.isNotBlank() } ?: continue
                val title = runsText(r.optJSONObject("title"))
                if (title.isBlank()) continue
                val byline = r.optJSONObject("longBylineText")?.optJSONArray("runs")
                    ?: r.optJSONObject("shortBylineText")?.optJSONArray("runs")
                val (artist, artistId, album, albumId) = parseByline(byline)
                val dur = parseDuration(runsText(r.optJSONObject("lengthText")))
                val art = bestThumb(r.optJSONObject("thumbnail")?.optJSONArray("thumbnails"))
                result.add(
                    Track(
                        videoId = vid,
                        title = title,
                        artist = artist,
                        artistId = artistId,
                        album = album,
                        albumId = albumId,
                        durationSec = dur,
                        artUrl = art,
                    )
                )
            }
            result
        }

    // ---- Parsing helpers (ported from Sung rows.rs / answers.rs) ----

    private fun parseHome(json: JSONObject): Pair<List<Shelf>, String?> {
        val sectionList = json.optJSONObject("contents")
            ?.optJSONObject("singleColumnBrowseResultsRenderer")
            ?.optJSONArray("tabs")
            ?.optJSONObject(0)
            ?.optJSONObject("tabRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("sectionListRenderer")
            ?: json.optJSONObject("continuationContents")
                ?.optJSONObject("sectionListContinuation")
            ?: return emptyList<Shelf>() to null

        val contents = sectionList.optJSONArray("contents") ?: JSONArray()
        val shelves = mutableListOf<Shelf>()
        for (i in 0 until contents.length()) {
            val sec = contents.optJSONObject(i) ?: continue
            val carousel = sec.optJSONObject("musicCarouselShelfRenderer") ?: continue
            val title = runsText(
                carousel.optJSONObject("header")
                    ?.optJSONObject("musicCarouselShelfBasicHeaderRenderer")
                    ?.optJSONObject("title")
            ).ifBlank { "Recommended" }
            val items = carousel.optJSONArray("contents") ?: continue
            val tracks = mutableListOf<Track>()
            val collections = mutableListOf<CollectionItem>()
            for (j in 0 until items.length()) {
                val obj = items.optJSONObject(j) ?: continue
                obj.optJSONObject("musicResponsiveListItemRenderer")?.let { row ->
                    parseListTrack(row)?.let(tracks::add)
                }
                obj.optJSONObject("musicTwoRowItemRenderer")?.let { tile ->
                    val nav = tile.optJSONObject("navigationEndpoint")
                    val vid = nav?.optJSONObject("watchEndpoint")?.optString("videoId")?.takeIf { it.isNotBlank() }
                    val browseId = nav?.optJSONObject("browseEndpoint")?.optString("browseId")?.takeIf { it.isNotBlank() }
                    val tileTitle = runsText(tile.optJSONObject("title"))
                    val tileSub = runsText(tile.optJSONObject("subtitle"))
                    val art = bestThumb(
                        tile.optJSONObject("thumbnailRenderer")
                            ?.optJSONObject("musicThumbnailRenderer")
                            ?.optJSONObject("thumbnail")
                            ?.optJSONArray("thumbnails")
                    )
                    if (vid != null && tileTitle.isNotBlank()) {
                        val artist = tileSub.split(DOT).firstOrNull()?.takeIf { it != "Song" && it != "Video" }
                            ?: tileSub.split(DOT).getOrNull(1).orEmpty()
                        tracks.add(Track(vid, tileTitle, artist, artUrl = art))
                    } else if (browseId != null && tileTitle.isNotBlank()) {
                        val kind = kindForBrowseId(browseId)
                        if (kind != null) {
                            collections.add(CollectionItem(browseId.removePrefix("VL"), kind, tileTitle, tileSub, art))
                        }
                    }
                }
            }
            if (tracks.isNotEmpty() || collections.isNotEmpty()) {
                shelves.add(Shelf(title, tracks, collections))
            }
        }
        val next = sectionList.optJSONArray("continuations")
            ?.optJSONObject(0)
            ?.optJSONObject("nextContinuationData")
            ?.optString("continuation")
            ?.takeIf { it.isNotBlank() }
        return shelves to next
    }

    private fun parseSearch(json: JSONObject, filter: SearchFilter): SearchResult {
        val sections = json.optJSONObject("contents")
            ?.optJSONObject("tabbedSearchResultsRenderer")
            ?.optJSONArray("tabs")
            ?.optJSONObject(0)
            ?.optJSONObject("tabRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("sectionListRenderer")
            ?.optJSONArray("contents") ?: return SearchResult()

        val tracks = mutableListOf<Track>()
        val collections = mutableListOf<CollectionItem>()

        for (i in 0 until sections.length()) {
            val sec = sections.optJSONObject(i) ?: continue
            // Top card ("Best match")
            sec.optJSONObject("musicCardShelfRenderer")?.let { card ->
                val title = runsText(card.optJSONObject("title"))
                val subtitle = runsText(card.optJSONObject("subtitle"))
                val art = bestThumb(
                    card.optJSONObject("thumbnail")
                        ?.optJSONObject("musicThumbnailRenderer")
                        ?.optJSONObject("thumbnail")
                        ?.optJSONArray("thumbnails")
                )
                val nav = card.optJSONObject("title")?.optJSONArray("runs")
                    ?.optJSONObject(0)?.optJSONObject("navigationEndpoint")
                val vid = nav?.optJSONObject("watchEndpoint")?.optString("videoId")?.takeIf { it.isNotBlank() }
                val browseId = nav?.optJSONObject("browseEndpoint")?.optString("browseId")?.takeIf { it.isNotBlank() }
                if (vid != null && title.isNotBlank() && (filter == SearchFilter.ALL || filter == SearchFilter.SONGS || filter == SearchFilter.VIDEOS)) {
                    val (artist, artistId, album, albumId, dur) = parseSubtitleRuns(
                        card.optJSONObject("subtitle")?.optJSONArray("runs"),
                        isMixed = true,
                    )
                    tracks.add(Track(vid, title, artist, artistId, album, albumId, dur, art, isVideo = filter == SearchFilter.VIDEOS))
                } else if (browseId != null && title.isNotBlank() && filter == SearchFilter.ALL) {
                    kindForBrowseId(browseId)?.let { kind ->
                        collections.add(CollectionItem(browseId.removePrefix("VL"), kind, title, subtitle, art))
                    }
                }
            }

            val shelf = sec.optJSONObject("musicShelfRenderer") ?: continue
            val items = shelf.optJSONArray("contents") ?: continue
            for (j in 0 until items.length()) {
                val row = items.optJSONObject(j)?.optJSONObject("musicResponsiveListItemRenderer")
                    ?: continue
                val browseId = row.optJSONObject("navigationEndpoint")
                    ?.optJSONObject("browseEndpoint")?.optString("browseId")?.takeIf { it.isNotBlank() }
                val isGroup = filter == SearchFilter.ALBUMS ||
                    filter == SearchFilter.ARTISTS ||
                    filter == SearchFilter.PLAYLISTS ||
                    (filter == SearchFilter.ALL && browseId != null && kindForBrowseId(browseId) != null && extractVideoId(row) == null)

                if (isGroup && browseId != null) {
                    val kind = kindForBrowseId(browseId) ?: continue
                    val flex = row.optJSONArray("flexColumns")
                    val title = flexColumnText(flex, 0)
                    val subtitle = flexColumnText(flex, 1)
                    val art = bestThumb(
                        row.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                            ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
                    )
                    if (title.isNotBlank()) {
                        collections.add(CollectionItem(browseId.removePrefix("VL"), kind, title, subtitle, art))
                    }
                } else {
                    parseListTrack(row, isMixed = filter == SearchFilter.ALL, isVideo = filter == SearchFilter.VIDEOS)
                        ?.let(tracks::add)
                }
            }
        }
        return SearchResult(tracks, collections)
    }

    private fun parseListTrack(
        row: JSONObject,
        isMixed: Boolean = false,
        isVideo: Boolean = false,
        fallbackArt: String? = null,
        fallbackArtist: String? = null,
        fallbackAlbum: String? = null,
        fallbackAlbumId: String? = null,
    ): Track? {
        val vid = extractVideoId(row) ?: return null
        val flex = row.optJSONArray("flexColumns")
        val title = flexColumnText(flex, 0).ifBlank { return null }
        val metaRuns = flexColumnRuns(flex, 1)
        val meta = parseSubtitleRuns(metaRuns, isMixed = isMixed)

        // Duration sometimes lives in fixedColumns (album/playlist tracklists)
        val fixedDur = row.optJSONArray("fixedColumns")?.optJSONObject(0)
            ?.optJSONObject("musicResponsiveListItemFixedColumnRenderer")
            ?.let { parseDuration(runsText(it.optJSONObject("text"))) }

        val art = bestThumb(
            row.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
        ) ?: fallbackArt

        return Track(
            videoId = vid,
            title = title,
            artist = meta.artist.ifBlank { fallbackArtist.orEmpty() },
            artistId = meta.artistId,
            album = meta.album ?: fallbackAlbum,
            albumId = meta.albumId ?: fallbackAlbumId,
            durationSec = meta.durationSec ?: fixedDur,
            artUrl = art,
            isVideo = isVideo,
        )
    }

    private fun extractVideoId(row: JSONObject): String? {
        val overlay = row.optJSONObject("overlay")
            ?.optJSONObject("musicItemThumbnailOverlayRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("musicPlayButtonRenderer")
            ?.optJSONObject("playNavigationEndpoint")
            ?.optJSONObject("watchEndpoint")
            ?.optString("videoId")
        if (!overlay.isNullOrBlank()) return overlay

        val playlistItem = row.optJSONObject("playlistItemData")?.optString("videoId")
        if (!playlistItem.isNullOrBlank()) return playlistItem

        val firstRun = flexColumnRuns(row.optJSONArray("flexColumns"), 0)?.optJSONObject(0)
        val navVid = firstRun?.optJSONObject("navigationEndpoint")
            ?.optJSONObject("watchEndpoint")?.optString("videoId")
        return navVid?.takeIf { it.isNotBlank() }
    }

    private fun findHeader(json: JSONObject): JSONObject? {
        val direct = json.optJSONObject("header")
        if (direct != null) {
            direct.optJSONObject("musicDetailHeaderRenderer")?.let { return it }
            direct.optJSONObject("musicResponsiveHeaderRenderer")?.let { return it }
            direct.optJSONObject("musicEditablePlaylistDetailHeaderRenderer")
                ?.optJSONObject("header")?.optJSONObject("musicDetailHeaderRenderer")
                ?.let { return it }
        }
        // Two-column layout (new YouTube Music album/playlist pages)
        val twoCol = json.optJSONObject("contents")?.optJSONObject("twoColumnBrowseResultsRenderer")
        val primary = twoCol?.optJSONArray("tabs")?.optJSONObject(0)
            ?.optJSONObject("tabRenderer")?.optJSONObject("content")
            ?.optJSONObject("sectionListRenderer")?.optJSONArray("contents")
        primary?.optJSONObject(0)?.optJSONObject("musicResponsiveHeaderRenderer")?.let { return it }
        primary?.optJSONObject(0)?.optJSONObject("musicEditablePlaylistDetailHeaderRenderer")
            ?.optJSONObject("header")?.optJSONObject("musicResponsiveHeaderRenderer")?.let { return it }
        return null
    }

    private fun extractShelfContents(json: JSONObject): JSONArray {
        // Two-column layout
        json.optJSONObject("contents")?.optJSONObject("twoColumnBrowseResultsRenderer")
            ?.optJSONObject("secondaryContents")?.optJSONObject("sectionListRenderer")
            ?.optJSONArray("contents")?.let { secs ->
                for (i in 0 until secs.length()) {
                    val s = secs.optJSONObject(i) ?: continue
                    s.optJSONObject("musicShelfRenderer")?.optJSONArray("contents")?.let { return it }
                    s.optJSONObject("musicPlaylistShelfRenderer")?.optJSONArray("contents")?.let { return it }
                }
            }
        // Single-column layout
        json.optJSONObject("contents")?.optJSONObject("singleColumnBrowseResultsRenderer")
            ?.optJSONArray("tabs")?.optJSONObject(0)?.optJSONObject("tabRenderer")
            ?.optJSONObject("content")?.optJSONObject("sectionListRenderer")
            ?.optJSONArray("contents")?.let { secs ->
                for (i in 0 until secs.length()) {
                    val s = secs.optJSONObject(i) ?: continue
                    s.optJSONObject("musicShelfRenderer")?.optJSONArray("contents")?.let { return it }
                    s.optJSONObject("musicPlaylistShelfRenderer")?.optJSONArray("contents")?.let { return it }
                }
            }
        return JSONArray()
    }

    private data class ParsedMeta(
        val artist: String = "",
        val artistId: String? = null,
        val album: String? = null,
        val albumId: String? = null,
        val durationSec: Long? = null,
    )

    private fun parseSubtitleRuns(runs: JSONArray?, isMixed: Boolean): ParsedMeta {
        if (runs == null) return ParsedMeta()
        val artists = mutableListOf<String>()
        var artistId: String? = null
        var album: String? = null
        var albumId: String? = null
        var duration: Long? = null
        for (i in 0 until runs.length()) {
            val run = runs.optJSONObject(i) ?: continue
            val txt = run.optString("text").trim()
            if (txt.isEmpty() || txt == "\u2022" || txt == "," || txt == "&") continue
            val navBrowse = run.optJSONObject("navigationEndpoint")
                ?.optJSONObject("browseEndpoint")?.optString("browseId").orEmpty()
            if (isMixed && i == 0 && navBrowse.isEmpty() && runs.optJSONObject(1)?.optString("text") == DOT) {
                continue
            }
            when {
                navBrowse.startsWith("MPRE") || navBrowse.contains("release_detail") -> {
                    album = txt
                    albumId = navBrowse
                }
                navBrowse.startsWith("UC") -> {
                    artists.add(txt)
                    if (artistId == null) artistId = navBrowse
                }
                parseDuration(txt) != null -> duration = parseDuration(txt)
                isYear(txt) || isCount(txt) -> Unit
                txt in listOf("Song", "Video", "Album", "Single", "EP", "Artist", "Playlist") -> Unit
                else -> if (artists.isEmpty()) artists.add(txt)
            }
        }
        return ParsedMeta(artists.joinToString(", "), artistId, album, albumId, duration)
    }

    private fun parseByline(runs: JSONArray?): ParsedMeta {
        return parseSubtitleRuns(runs, isMixed = false)
    }

    private fun extractArtistFromSubtitle(subtitle: String): String {
        return subtitle.split(DOT)
            .map { it.trim() }
            .firstOrNull { it.isNotEmpty() && it !in listOf("Album", "Single", "EP") && !isYear(it) }
            .orEmpty()
    }

    private fun kindForBrowseId(id: String): CollectionKind? = when {
        id.startsWith("MPRE") || id.contains("release_detail") -> CollectionKind.ALBUM
        id.startsWith("UC") -> CollectionKind.ARTIST
        id.startsWith("VL") || id.startsWith("PL") || id.startsWith("RDCLAK") || id.startsWith("OLAK") -> CollectionKind.PLAYLIST
        else -> null
    }

    private fun flexColumnRuns(flex: JSONArray?, index: Int): JSONArray? =
        flex?.optJSONObject(index)
            ?.optJSONObject("musicResponsiveListItemFlexColumnRenderer")
            ?.optJSONObject("text")
            ?.optJSONArray("runs")

    private fun flexColumnText(flex: JSONArray?, index: Int): String =
        runsArrayText(flexColumnRuns(flex, index))

    private fun runsText(obj: JSONObject?): String = runsArrayText(obj?.optJSONArray("runs"))

    private fun runsArrayText(runs: JSONArray?): String {
        if (runs == null) return ""
        val sb = StringBuilder()
        for (i in 0 until runs.length()) {
            sb.append(runs.optJSONObject(i)?.optString("text").orEmpty())
        }
        return sb.toString().trim()
    }

    private fun bestThumb(thumbs: JSONArray?): String? {
        if (thumbs == null || thumbs.length() == 0) return null
        var bestUrl: String? = null
        var bestW = -1
        for (i in 0 until thumbs.length()) {
            val t = thumbs.optJSONObject(i) ?: continue
            val w = t.optInt("width", 0)
            val url = t.optString("url").takeIf { it.startsWith("http") } ?: continue
            if (w >= bestW) {
                bestW = w
                bestUrl = url
            }
        }
        // Upscale small lh3/yt3 square thumbnails cleanly for sharp phone covers
        return bestUrl?.replace(Regex("=w\\d+-h\\d+"), "=w544-h544")
    }

    private fun parseDuration(text: String): Long? {
        if (!text.contains(':')) return null
        val parts = text.trim().split(':')
        if (parts.size !in 2..3) return null
        var total = 0L
        for (p in parts) {
            if (p.isEmpty() || !p.all { it.isDigit() }) return null
            total = total * 60 + p.toLong()
        }
        return total.takeIf { it > 0 }
    }

    private fun isYear(text: String): Boolean = text.length == 4 && text.all { it.isDigit() }

    private fun isCount(text: String): Boolean {
        if (text.isEmpty() || !text[0].isDigit()) return false
        val last = text.substringAfterLast(' ').lowercase()
        return last in listOf("plays", "play", "views", "view", "likes", "like", "subscribers", "audience")
    }
}
