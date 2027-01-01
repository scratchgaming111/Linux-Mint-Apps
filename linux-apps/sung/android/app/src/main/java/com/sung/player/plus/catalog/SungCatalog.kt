package com.sung.player.plus.catalog

import com.sung.player.plus.model.CollectionDetail
import com.sung.player.plus.model.CollectionItem
import com.sung.player.plus.model.CollectionKind
import com.sung.player.plus.model.CountryOption
import com.sung.player.plus.model.DiscoverData
import com.sung.player.plus.model.MoodTile
import com.sung.player.plus.model.SearchFilter
import com.sung.player.plus.model.SearchResult
import com.sung.player.plus.model.Shelf
import com.sung.player.plus.model.Track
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
 * Ported from Sung's `sung-catalog` crate (`site.rs`, `pages.rs`, `explore.rs`, `podcasts.rs`,
 * `answers.rs`, `rows.rs`). Needs no account, no Python, no ytmusicapi.
 */
object SungCatalog {
    private const val SITE = "https://music.youtube.com"
    private const val BROWSER =
        "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
    private const val COOKIE = "SOCS=CAI"
    private const val DOT = " \u2022 "
    private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()

    val CHART_COUNTRIES: List<CountryOption> = listOf(
        CountryOption("ZZ", "Global"), CountryOption("US", "United States"),
        CountryOption("GB", "United Kingdom"), CountryOption("CA", "Canada"),
        CountryOption("AU", "Australia"), CountryOption("DE", "Germany"),
        CountryOption("FR", "France"), CountryOption("JP", "Japan"),
        CountryOption("KR", "South Korea"), CountryOption("BR", "Brazil"),
        CountryOption("MX", "Mexico"), CountryOption("ES", "Spain"),
        CountryOption("IT", "Italy"), CountryOption("NL", "Netherlands"),
        CountryOption("SE", "Sweden"), CountryOption("NO", "Norway"),
        CountryOption("DK", "Denmark"), CountryOption("FI", "Finland"),
        CountryOption("PL", "Poland"), CountryOption("PT", "Portugal"),
        CountryOption("CH", "Switzerland"), CountryOption("AT", "Austria"),
        CountryOption("BE", "Belgium"), CountryOption("IE", "Ireland"),
        CountryOption("NZ", "New Zealand"), CountryOption("IN", "India"),
        CountryOption("ID", "Indonesia"), CountryOption("PH", "Philippines"),
        CountryOption("TH", "Thailand"), CountryOption("VN", "Vietnam"),
        CountryOption("MY", "Malaysia"), CountryOption("SG", "Singapore"),
        CountryOption("TW", "Taiwan"), CountryOption("HK", "Hong Kong"),
        CountryOption("AR", "Argentina"), CountryOption("CL", "Chile"),
        CountryOption("CO", "Colombia"), CountryOption("PE", "Peru"),
        CountryOption("EC", "Ecuador"), CountryOption("UY", "Uruguay"),
        CountryOption("ZA", "South Africa"), CountryOption("NG", "Nigeria"),
        CountryOption("KE", "Kenya"), CountryOption("EG", "Egypt"),
        CountryOption("TR", "Turkey"), CountryOption("SA", "Saudi Arabia"),
        CountryOption("AE", "United Arab Emirates"), CountryOption("IL", "Israel"),
        CountryOption("CZ", "Czechia"), CountryOption("HU", "Hungary"),
        CountryOption("RO", "Romania"), CountryOption("GR", "Greece"),
        CountryOption("UA", "Ukraine"), CountryOption("BG", "Bulgaria"),
        CountryOption("HR", "Croatia"), CountryOption("RS", "Serbia"),
        CountryOption("SK", "Slovakia"), CountryOption("SI", "Slovenia"),
        CountryOption("LT", "Lithuania"), CountryOption("LV", "Latvia"),
        CountryOption("EE", "Estonia"), CountryOption("IS", "Iceland"),
        CountryOption("LU", "Luxembourg"), CountryOption("CR", "Costa Rica"),
        CountryOption("GT", "Guatemala"), CountryOption("PA", "Panama"),
        CountryOption("DO", "Dominican Republic"), CountryOption("BO", "Bolivia"),
    )

    private val client = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(12, TimeUnit.SECONDS)
        .build()

    private val visitorId = AtomicReference<String?>(null)

    private fun webRemixVersion(): String {
        val cal = Calendar.getInstance(TimeZone.getTimeZone("UTC"))
        return "1.%04d%02d%02d.01.00".format(
            cal.get(Calendar.YEAR),
            cal.get(Calendar.MONTH) + 1,
            cal.get(Calendar.DAY_OF_MONTH),
        )
    }

    private fun ask(endpoint: String, body: JSONObject, countryCode: String = "US"): JSONObject {
        val ctx = JSONObject()
            .put(
                "client",
                JSONObject()
                    .put("clientName", "WEB_REMIX")
                    .put("clientVersion", webRemixVersion())
                    .put("hl", "en")
                    .put("gl", if (countryCode == "ZZ") "US" else countryCode),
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
            val json = JSONObject(resp.body?.string().orEmpty())
            if (visitorId.get() == null) {
                val vd = json.optJSONObject("responseContext")?.optString("visitorData")
                if (!vd.isNullOrBlank()) visitorId.compareAndSet(null, vd)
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
        while (!next.isNullOrBlank() && shelves.size < 10 && pages < 5) {
            val cont = ask("browse", JSONObject().put("continuation", next))
            val step = parseHome(cont)
            if (step.first.isEmpty()) break
            shelves.addAll(step.first)
            next = step.second
            pages++
        }
        shelves.filter { it.tracks.isNotEmpty() || it.collections.isNotEmpty() }
    }

    suspend fun discover(countryCode: String = "US"): DiscoverData = withContext(Dispatchers.IO) {
        val newReleases = runCatching { fetchNewReleases() }.getOrDefault(emptyList())
        val charts = runCatching { fetchCharts(countryCode) }.getOrDefault(emptyList())
        val moods = runCatching { fetchMoods() }.getOrDefault(emptyList())
        val podcasts = runCatching { fetchPodcasts() }.getOrDefault(emptyList())
        DiscoverData(
            newReleases = newReleases,
            charts = charts,
            moods = moods,
            podcasts = podcasts,
            countryCode = countryCode,
        )
    }

    suspend fun fetchCharts(countryCode: String = "US"): List<Shelf> = withContext(Dispatchers.IO) {
        val json = ask(
            "browse",
            JSONObject()
                .put("browseId", "FEmusic_charts")
                .put("formData", JSONObject().put("selectedValues", JSONArray().put(countryCode))),
            countryCode = countryCode,
        )
        parseHome(json).first.filter { it.tracks.isNotEmpty() || it.collections.isNotEmpty() }
    }

    private fun fetchNewReleases(): List<CollectionItem> {
        val json = ask("browse", JSONObject().put("browseId", "FEmusic_new_releases_albums"))
        val out = mutableListOf<CollectionItem>()
        val sections = sectionListContents(json)
        for (i in 0 until sections.length()) {
            val sec = sections.optJSONObject(i) ?: continue
            val grid = sec.optJSONObject("gridRenderer")?.optJSONArray("items")
                ?: sec.optJSONObject("musicCarouselShelfRenderer")?.optJSONArray("contents")
                ?: continue
            for (j in 0 until grid.length()) {
                val tile = grid.optJSONObject(j)?.optJSONObject("musicTwoRowItemRenderer") ?: continue
                parseTileCollection(tile)?.let(out::add)
            }
        }
        return out
    }

    private fun fetchMoods(): List<MoodTile> {
        val json = ask("browse", JSONObject().put("browseId", "FEmusic_moods_and_genres"))
        val out = mutableListOf<MoodTile>()
        val sections = sectionListContents(json)
        for (i in 0 until sections.length()) {
            val items = sections.optJSONObject(i)?.optJSONObject("gridRenderer")?.optJSONArray("items")
                ?: continue
            for (j in 0 until items.length()) {
                val btn = items.optJSONObject(j)?.optJSONObject("musicNavigationButtonRenderer") ?: continue
                val title = runsText(btn.optJSONObject("buttonText"))
                val endpoint = btn.optJSONObject("clickCommand")?.optJSONObject("browseEndpoint") ?: continue
                val browseId = endpoint.optString("browseId")
                val params = endpoint.optString("params")
                val stripe = btn.optJSONObject("solid")?.optLong("leftStripeColor", 0xFF7AA2F7L) ?: 0xFF7AA2F7L
                if (title.isNotBlank() && browseId.isNotBlank()) {
                    out.add(MoodTile(title, browseId, params, stripe))
                }
            }
        }
        return out
    }

    suspend fun moodDetail(tile: MoodTile): CollectionDetail = withContext(Dispatchers.IO) {
        val body = JSONObject().put("browseId", tile.browseId)
        if (tile.params.isNotBlank()) body.put("params", tile.params)
        val json = ask("browse", body)
        val collections = mutableListOf<CollectionItem>()
        val tracks = mutableListOf<Track>()
        val sections = sectionListContents(json)
        for (i in 0 until sections.length()) {
            val sec = sections.optJSONObject(i) ?: continue
            val items = sec.optJSONObject("gridRenderer")?.optJSONArray("items")
                ?: sec.optJSONObject("musicCarouselShelfRenderer")?.optJSONArray("contents")
                ?: sec.optJSONObject("musicShelfRenderer")?.optJSONArray("contents")
                ?: continue
            for (j in 0 until items.length()) {
                val obj = items.optJSONObject(j) ?: continue
                obj.optJSONObject("musicTwoRowItemRenderer")?.let { parseTileCollection(it)?.let(collections::add) }
                obj.optJSONObject("musicResponsiveListItemRenderer")?.let { parseListTrack(it)?.let(tracks::add) }
            }
        }
        CollectionDetail(
            item = CollectionItem(tile.browseId, CollectionKind.PLAYLIST, tile.title, "${collections.size} playlists", collections.firstOrNull()?.artUrl),
            tracks = tracks,
            subCollections = collections,
        )
    }

    private fun fetchPodcasts(): List<CollectionItem> {
        val res = runCatching {
            ask("search", JSONObject().put("query", "music podcast").put("params", SearchFilter.PODCASTS.params))
        }.getOrNull() ?: return emptyList()
        return parseSearch(res, SearchFilter.PODCASTS).collections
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
            val row = contents.optJSONObject(i)?.optJSONObject("musicResponsiveListItemRenderer") ?: continue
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
        val browseId = if (cleanId.startsWith("MPSP")) cleanId else "VL$cleanId"
        val json = ask("browse", JSONObject().put("browseId", browseId))
        val header = findHeader(json)
        val title = runsText(header?.optJSONObject("title")).ifBlank { "Playlist" }
        val subtitle = runsText(header?.optJSONObject("subtitle"))
        val art = bestThumb(
            header?.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
        )
        val tracks = mutableListOf<Track>()
        val contents = extractShelfContents(json)
        for (i in 0 until contents.length()) {
            val row = contents.optJSONObject(i)?.optJSONObject("musicResponsiveListItemRenderer") ?: continue
            parseListTrack(row, fallbackArt = art)?.let(tracks::add)
        }
        CollectionDetail(
            item = CollectionItem(cleanId, if (cleanId.startsWith("MPSP")) CollectionKind.PODCAST else CollectionKind.PLAYLIST, title, subtitle.ifBlank { "${tracks.size} items" }, art ?: tracks.firstOrNull()?.artUrl),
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
        val subCollections = mutableListOf<CollectionItem>()
        val sections = sectionListContents(json)
        for (i in 0 until sections.length()) {
            val sec = sections.optJSONObject(i) ?: continue
            sec.optJSONObject("musicShelfRenderer")?.optJSONArray("contents")?.let { items ->
                for (j in 0 until items.length()) {
                    val row = items.optJSONObject(j)?.optJSONObject("musicResponsiveListItemRenderer") ?: continue
                    parseListTrack(row, fallbackArtist = title, fallbackArt = art)?.let(tracks::add)
                }
            }
            sec.optJSONObject("musicCarouselShelfRenderer")?.optJSONArray("contents")?.let { items ->
                for (j in 0 until items.length()) {
                    val tile = items.optJSONObject(j)?.optJSONObject("musicTwoRowItemRenderer") ?: continue
                    parseTileCollection(tile)?.let(subCollections::add)
                }
            }
        }
        CollectionDetail(
            item = CollectionItem(channelId, CollectionKind.ARTIST, title, "${tracks.size} popular songs", art),
            tracks = tracks,
            description = desc,
            subCollections = subCollections,
        )
    }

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
                val r = panelContents.optJSONObject(i)?.optJSONObject("playlistPanelVideoRenderer") ?: continue
                val vid = r.optString("videoId").takeIf { it.isNotBlank() } ?: continue
                val title = runsText(r.optJSONObject("title"))
                if (title.isBlank()) continue
                val byline = r.optJSONObject("longBylineText")?.optJSONArray("runs")
                    ?: r.optJSONObject("shortBylineText")?.optJSONArray("runs")
                val (artist, artistId, album, albumId) = parseByline(byline)
                val dur = parseDuration(runsText(r.optJSONObject("lengthText")))
                val art = bestThumb(r.optJSONObject("thumbnail")?.optJSONArray("thumbnails"))
                result.add(Track(vid, title, artist, artistId, album, albumId, dur, art))
            }
            result
        }

    private fun sectionListContents(json: JSONObject): JSONArray =
        json.optJSONObject("contents")
            ?.optJSONObject("singleColumnBrowseResultsRenderer")
            ?.optJSONArray("tabs")
            ?.optJSONObject(0)
            ?.optJSONObject("tabRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("sectionListRenderer")
            ?.optJSONArray("contents") ?: JSONArray()

    private fun parseTileCollection(tile: JSONObject): CollectionItem? {
        val nav = tile.optJSONObject("navigationEndpoint")
        val browseId = nav?.optJSONObject("browseEndpoint")?.optString("browseId")?.takeIf { it.isNotBlank() } ?: return null
        val kind = kindForBrowseId(browseId) ?: return null
        val title = runsText(tile.optJSONObject("title"))
        if (title.isBlank()) return null
        val sub = runsText(tile.optJSONObject("subtitle"))
        val art = bestThumb(
            tile.optJSONObject("thumbnailRenderer")?.optJSONObject("musicThumbnailRenderer")
                ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
        )
        return CollectionItem(browseId, kind, title, sub, art)
    }

    private fun parseHome(json: JSONObject): Pair<List<Shelf>, String?> {
        val sectionList = json.optJSONObject("contents")
            ?.optJSONObject("singleColumnBrowseResultsRenderer")
            ?.optJSONArray("tabs")
            ?.optJSONObject(0)
            ?.optJSONObject("tabRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("sectionListRenderer")
            ?: json.optJSONObject("continuationContents")?.optJSONObject("sectionListContinuation")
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
                obj.optJSONObject("musicResponsiveListItemRenderer")?.let { parseListTrack(it)?.let(tracks::add) }
                obj.optJSONObject("musicTwoRowItemRenderer")?.let { tile ->
                    val nav = tile.optJSONObject("navigationEndpoint")
                    val vid = nav?.optJSONObject("watchEndpoint")?.optString("videoId")?.takeIf { it.isNotBlank() }
                    val tileTitle = runsText(tile.optJSONObject("title"))
                    val tileSub = runsText(tile.optJSONObject("subtitle"))
                    val art = bestThumb(
                        tile.optJSONObject("thumbnailRenderer")?.optJSONObject("musicThumbnailRenderer")
                            ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
                    )
                    if (tileTitle.isNotBlank()) {
                        if (vid != null) {
                            tracks.add(Track(vid, tileTitle, extractArtistFromSubtitle(tileSub), artUrl = art))
                        } else {
                            parseTileCollection(tile)?.let(collections::add)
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
            sec.optJSONObject("musicCardShelfRenderer")?.let { card ->
                val nav = card.optJSONObject("title")?.optJSONArray("runs")?.optJSONObject(0)?.optJSONObject("navigationEndpoint")
                val vid = nav?.optJSONObject("watchEndpoint")?.optString("videoId")?.takeIf { it.isNotBlank() }
                val bid = nav?.optJSONObject("browseEndpoint")?.optString("browseId")?.takeIf { it.isNotBlank() }
                val title = runsText(card.optJSONObject("title"))
                val sub = runsText(card.optJSONObject("subtitle"))
                val art = bestThumb(
                    card.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                        ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
                )
                if (vid != null && title.isNotBlank()) {
                    tracks.add(Track(vid, title, extractArtistFromSubtitle(sub), artUrl = art))
                } else if (bid != null && title.isNotBlank()) {
                    kindForBrowseId(bid)?.let { collections.add(CollectionItem(bid, it, title, sub, art)) }
                }
            }
            val items = sec.optJSONObject("musicShelfRenderer")?.optJSONArray("contents") ?: continue
            for (j in 0 until items.length()) {
                val row = items.optJSONObject(j)?.optJSONObject("musicResponsiveListItemRenderer") ?: continue
                val vid = extractVideoId(row)
                if (vid != null && filter in listOf(SearchFilter.ALL, SearchFilter.SONGS, SearchFilter.VIDEOS)) {
                    parseListTrack(row, explicitVideoId = vid)?.let(tracks::add)
                } else {
                    val bid = row.optJSONObject("navigationEndpoint")?.optJSONObject("browseEndpoint")?.optString("browseId")
                        ?.takeIf { it.isNotBlank() } ?: continue
                    val kind = kindForBrowseId(bid) ?: continue
                    val flex = row.optJSONArray("flexColumns")
                    val title = flexColumnText(flex, 0)
                    val sub = flexColumnText(flex, 1)
                    val art = bestThumb(
                        row.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                            ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
                    )
                    if (title.isNotBlank()) collections.add(CollectionItem(bid, kind, title, sub, art))
                }
            }
        }
        return SearchResult(tracks, collections)
    }

    private fun parseListTrack(
        row: JSONObject,
        explicitVideoId: String? = null,
        fallbackArt: String? = null,
        fallbackArtist: String? = null,
        fallbackAlbum: String? = null,
        fallbackAlbumId: String? = null,
    ): Track? {
        val vid = explicitVideoId ?: extractVideoId(row) ?: return null
        val flex = row.optJSONArray("flexColumns")
        val title = flexColumnText(flex, 0)
        if (title.isBlank()) return null
        val secondRuns = flexColumnRuns(flex, 1)
        val parsed = parseSubtitleRuns(secondRuns, isMixed = true)
        val thirdRuns = flexColumnRuns(flex, 2)
        val thirdParsed = if (thirdRuns != null) parseSubtitleRuns(thirdRuns, isMixed = true) else null
        val fixed = row.optJSONArray("fixedColumns")
        val dur = fixed?.optJSONObject(0)
            ?.optJSONObject("musicResponsiveListItemFixedColumnRenderer")
            ?.optJSONObject("text")
            ?.let { parseDuration(runsText(it)) } ?: parsed.durationSec
        val art = bestThumb(
            row.optJSONObject("thumbnail")?.optJSONObject("musicThumbnailRenderer")
                ?.optJSONObject("thumbnail")?.optJSONArray("thumbnails")
        ) ?: fallbackArt
        val explicit = row.optJSONArray("badges")?.let { arr ->
            (0 until arr.length()).any {
                arr.optJSONObject(it)?.optJSONObject("musicInlineBadgeRenderer")
                    ?.optJSONObject("icon")?.optString("iconType") == "MUSIC_EXPLICIT_BADGE"
            }
        } ?: false
        return Track(
            videoId = vid,
            title = title,
            artist = parsed.artist.ifBlank { fallbackArtist.orEmpty() },
            artistId = parsed.artistId,
            album = parsed.album ?: thirdParsed?.album ?: fallbackAlbum,
            albumId = parsed.albumId ?: thirdParsed?.albumId ?: fallbackAlbumId,
            durationSec = dur,
            artUrl = art,
            explicit = explicit,
        )
    }

    private fun extractVideoId(row: JSONObject): String? {
        row.optJSONObject("playlistItemData")?.optString("videoId")?.takeIf { it.isNotBlank() }?.let { return it }
        row.optJSONObject("overlay")
            ?.optJSONObject("musicItemThumbnailOverlayRenderer")
            ?.optJSONObject("content")
            ?.optJSONObject("musicPlayButtonRenderer")
            ?.optJSONObject("playNavigationEndpoint")
            ?.optJSONObject("watchEndpoint")
            ?.optString("videoId")?.takeIf { it.isNotBlank() }?.let { return it }
        row.optJSONArray("flexColumns")?.optJSONObject(0)
            ?.optJSONObject("musicResponsiveListItemFlexColumnRenderer")
            ?.optJSONObject("text")?.optJSONArray("runs")?.optJSONObject(0)
            ?.optJSONObject("navigationEndpoint")?.optJSONObject("watchEndpoint")
            ?.optString("videoId")?.takeIf { it.isNotBlank() }?.let { return it }
        return null
    }

    private fun findHeader(json: JSONObject): JSONObject? {
        val h = json.optJSONObject("header")
        h?.optJSONObject("musicDetailHeaderRenderer")?.let { return it }
        h?.optJSONObject("musicEditablePlaylistDetailHeaderRenderer")?.optJSONObject("header")
            ?.optJSONObject("musicDetailHeaderRenderer")?.let { return it }
        val twoCol = json.optJSONObject("contents")?.optJSONObject("twoColumnBrowseResultsRenderer")
        twoCol?.optJSONArray("tabs")?.optJSONObject(0)?.optJSONObject("tabRenderer")
            ?.optJSONObject("content")?.optJSONObject("sectionListRenderer")
            ?.optJSONArray("contents")?.optJSONObject(0)?.optJSONObject("musicResponsiveHeaderRenderer")
            ?.let { return it }
        return null
    }

    private fun extractShelfContents(json: JSONObject): JSONArray {
        val twoCol = json.optJSONObject("contents")?.optJSONObject("twoColumnBrowseResultsRenderer")
        twoCol?.optJSONObject("secondaryContents")?.optJSONObject("sectionListRenderer")
            ?.optJSONArray("contents")?.let { arr ->
                for (i in 0 until arr.length()) {
                    val s = arr.optJSONObject(i) ?: continue
                    s.optJSONObject("musicPlaylistShelfRenderer")?.optJSONArray("contents")?.let { return it }
                    s.optJSONObject("musicShelfRenderer")?.optJSONArray("contents")?.let { return it }
                }
            }
        val sections = sectionListContents(json)
        for (i in 0 until sections.length()) {
            val s = sections.optJSONObject(i) ?: continue
            s.optJSONObject("musicPlaylistShelfRenderer")?.optJSONArray("contents")?.let { return it }
            s.optJSONObject("musicShelfRenderer")?.optJSONArray("contents")?.let { return it }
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
        var dur: Long? = null
        for (i in 0 until runs.length()) {
            val run = runs.optJSONObject(i) ?: continue
            val text = run.optString("text").trim()
            if (text.isEmpty() || text == DOT.trim() || text == "&" || text == ",") continue
            val bid = run.optJSONObject("navigationEndpoint")?.optJSONObject("browseEndpoint")?.optString("browseId")
            when {
                bid != null && bid.startsWith("MPRE") -> { album = text; albumId = bid }
                bid != null && (bid.startsWith("UC") || bid.startsWith("FEmusic_library")) -> {
                    artists.add(text)
                    if (artistId == null) artistId = bid
                }
                parseDuration(text) != null -> dur = parseDuration(text)
                isMixed && artists.isEmpty() && !isYear(text) && !isCount(text) &&
                    text.lowercase() !in listOf("song", "video", "album", "single", "ep", "episode", "podcast") -> {
                    artists.add(text)
                }
            }
        }
        return ParsedMeta(artists.joinToString(", "), artistId, album, albumId, dur)
    }

    private fun parseByline(runs: JSONArray?): ParsedMeta = parseSubtitleRuns(runs, isMixed = false)

    private fun extractArtistFromSubtitle(subtitle: String): String {
        val parts = subtitle.split(DOT, " • ").map { it.trim() }.filter { it.isNotEmpty() }
        return parts.firstOrNull {
            it.lowercase() !in listOf("song", "video", "album", "single", "ep", "playlist", "podcast") &&
                !isYear(it) && !isCount(it)
        }.orEmpty()
    }

    private fun kindForBrowseId(id: String): CollectionKind? = when {
        id.startsWith("MPRE") -> CollectionKind.ALBUM
        id.startsWith("MPSP") -> CollectionKind.PODCAST
        id.startsWith("VL") || id.startsWith("PL") || id.startsWith("RD") || id.startsWith("OLAK") -> CollectionKind.PLAYLIST
        id.startsWith("UC") -> CollectionKind.ARTIST
        else -> null
    }

    private fun flexColumnRuns(flex: JSONArray?, index: Int): JSONArray? =
        flex?.optJSONObject(index)?.optJSONObject("musicResponsiveListItemFlexColumnRenderer")
            ?.optJSONObject("text")?.optJSONArray("runs")

    private fun flexColumnText(flex: JSONArray?, index: Int): String = runsArrayText(flexColumnRuns(flex, index))
    private fun runsText(obj: JSONObject?): String = runsArrayText(obj?.optJSONArray("runs"))

    private fun runsArrayText(runs: JSONArray?): String {
        if (runs == null) return ""
        return buildString {
            for (i in 0 until runs.length()) append(runs.optJSONObject(i)?.optString("text").orEmpty())
        }.trim()
    }

    private fun bestThumb(thumbs: JSONArray?): String? {
        if (thumbs == null || thumbs.length() == 0) return null
        var bestUrl: String? = null
        var bestW = -1
        for (i in 0 until thumbs.length()) {
            val t = thumbs.optJSONObject(i) ?: continue
            val w = t.optInt("width", 0)
            val u = t.optString("url")
            if (u.startsWith("http") && w >= bestW) { bestW = w; bestUrl = u }
        }
        return bestUrl
    }

    private fun parseDuration(text: String): Long? {
        val parts = text.trim().split(":")
        if (parts.size !in 2..3 || !parts.all { it.isNotEmpty() && it.all(Char::isDigit) }) return null
        val nums = parts.map { it.toLong() }
        return if (nums.size == 2) nums[0] * 60 + nums[1] else nums[0] * 3600 + nums[1] * 60 + nums[2]
    }

    private fun isYear(text: String): Boolean = text.length == 4 && text.all { it.isDigit() }
    private fun isCount(text: String): Boolean {
        val low = text.lowercase()
        return low.contains("views") || low.contains("plays") || low.contains("songs") || low.contains("listeners")
    }
}
