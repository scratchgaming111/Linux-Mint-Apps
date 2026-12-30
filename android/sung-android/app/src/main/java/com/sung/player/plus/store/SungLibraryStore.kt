package com.sung.player.plus.store

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.sung.player.plus.BuildConfig
import com.sung.player.plus.model.DiscordDisplayStyle
import com.sung.player.plus.model.DiscordMode
import com.sung.player.plus.model.DiscordSettings
import com.sung.player.plus.model.LocalPlaylist
import com.sung.player.plus.model.RatedTrackInfo
import com.sung.player.plus.model.RatingResult
import com.sung.player.plus.model.RatingTierPlaylist
import com.sung.player.plus.model.TopTrackStat
import com.sung.player.plus.model.Track
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.random.Random

/**
 * Local SQLite library + settings store for Sung+.
 * Includes likes, playlists, history, stats, search history, Discord RPC settings,
 * full spicetify-star-ratings engine, and atomic ADB Wireless Debugging bidirectional sync
 * snapshots (`files/sung_sync_snapshot.json` <-> `files/sung_sync_incoming.json`).
 */
class SungLibraryStore(context: Context) : SQLiteOpenHelper(context, "sung_plus_library.db", null, 2) {

    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences("sung_plus_settings", Context.MODE_PRIVATE)
    private val snapshotFile = File(appContext.filesDir, "sung_sync_snapshot.json")
    private val snapshotTmpFile = File(appContext.filesDir, "sung_sync_snapshot.tmp")
    private val incomingFile = File(appContext.filesDir, "sung_sync_incoming.json")
    private val writingSnapshot = AtomicBoolean(false)

    var audioSaver: Boolean
        get() = prefs.getBoolean("audio_saver", false)
        set(value) = prefs.edit().putBoolean("audio_saver", value).apply()

    var loudnessNormalize: Boolean
        get() = prefs.getBoolean("loudness_normalize", true)
        set(value) = prefs.edit().putBoolean("loudness_normalize", value).apply()

    var autoRadio: Boolean
        get() = prefs.getBoolean("auto_radio", true)
        set(value) = prefs.edit().putBoolean("auto_radio", value).apply()

    var halfStarsEnabled: Boolean
        get() = prefs.getBoolean("rating_half_stars", true)
        set(value) = prefs.edit().putBoolean("rating_half_stars", value).apply()

    var ratingAveragingEnabled: Boolean
        get() = prefs.getBoolean("rating_averaging", true)
        set(value) = prefs.edit().putBoolean("rating_averaging", value).apply()

    var lastSyncSummary: String
        get() = prefs.getString("last_sync_summary", "Waiting for wireless ADB sync…").orEmpty()
        set(value) = prefs.edit().putString("last_sync_summary", value).apply()

    var lastSyncAtMs: Long
        get() = prefs.getLong("last_sync_at_ms", 0L)
        set(value) = prefs.edit().putLong("last_sync_at_ms", value).apply()

    var discordSettings: DiscordSettings
        get() = DiscordSettings(
            enabled = prefs.getBoolean("discord_enabled", false),
            mode = DiscordMode.fromKey(prefs.getString("discord_mode", DiscordMode.RELAY.key)),
            relayUrl = prefs.getString("discord_relay_url", BuildConfig.DEFAULT_DISCORD_RELAY_URL)
                .orEmpty().ifBlank { BuildConfig.DEFAULT_DISCORD_RELAY_URL },
            applicationId = prefs.getString("discord_app_id", "").orEmpty(),
            gatewayToken = prefs.getString("discord_gateway_token", "").orEmpty(),
            displayStyle = DiscordDisplayStyle.fromKey(
                prefs.getString("discord_display_style", DiscordDisplayStyle.APP.key)
            ),
            showTimestamps = prefs.getBoolean("discord_timestamps", true),
            showWhenPaused = prefs.getBoolean("discord_show_paused", false),
            showArtwork = prefs.getBoolean("discord_show_artwork", true),
        )
        set(value) {
            prefs.edit()
                .putBoolean("discord_enabled", value.enabled)
                .putString("discord_mode", value.mode.key)
                .putString("discord_relay_url", value.relayUrl.trim())
                .putString("discord_app_id", value.applicationId.trim())
                .putString("discord_gateway_token", value.gatewayToken.trim())
                .putString("discord_display_style", value.displayStyle.key)
                .putBoolean("discord_timestamps", value.showTimestamps)
                .putBoolean("discord_show_paused", value.showWhenPaused)
                .putBoolean("discord_show_artwork", value.showArtwork)
                .apply()
        }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE tracks (
                video_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                artist TEXT NOT NULL,
                artist_id TEXT,
                album TEXT,
                album_id TEXT,
                duration_sec INTEGER,
                art_url TEXT,
                is_video INTEGER DEFAULT 0
            )
            """.trimIndent()
        )
        db.execSQL("CREATE TABLE likes (video_id TEXT PRIMARY KEY, liked_at INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL, played_at INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE playlists (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE playlist_tracks (playlist_id INTEGER NOT NULL, video_id TEXT NOT NULL, position INTEGER NOT NULL, PRIMARY KEY (playlist_id, video_id))")
        db.execSQL("CREATE TABLE search_history (query TEXT PRIMARY KEY, searched_at INTEGER NOT NULL)")
        createRatingTables(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) createRatingTables(db)
    }

    private fun createRatingTables(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS rating_history (
                video_id TEXT NOT NULL,
                rating REAL NOT NULL,
                time_ms INTEGER NOT NULL,
                PRIMARY KEY (video_id, time_ms)
            )
            """.trimIndent()
        )
    }

    private fun upsertTrack(db: SQLiteDatabase, track: Track) {
        val cv = ContentValues().apply {
            put("video_id", track.videoId)
            put("title", track.title)
            put("artist", track.artist)
            put("artist_id", track.artistId)
            put("album", track.album)
            put("album_id", track.albumId)
            put("duration_sec", track.durationSec)
            put("art_url", track.artUrl)
            put("is_video", if (track.isVideo) 1 else 0)
        }
        db.insertWithOnConflict("tracks", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    // ---- Likes ----

    fun isLiked(videoId: String): Boolean {
        readableDatabase.rawQuery("SELECT 1 FROM likes WHERE video_id=?", arrayOf(videoId)).use {
            return it.moveToFirst()
        }
    }

    fun toggleLike(track: Track): Boolean {
        val db = writableDatabase
        upsertTrack(db, track)
        val liked = if (isLiked(track.videoId)) {
            db.delete("likes", "video_id=?", arrayOf(track.videoId))
            false
        } else {
            val cv = ContentValues().apply {
                put("video_id", track.videoId)
                put("liked_at", System.currentTimeMillis())
            }
            db.insertWithOnConflict("likes", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
            true
        }
        writeSyncSnapshot()
        return liked
    }

    fun likedIds(): Set<String> {
        val ids = mutableSetOf<String>()
        readableDatabase.rawQuery("SELECT video_id FROM likes", null).use { c ->
            while (c.moveToNext()) ids.add(c.getString(0))
        }
        return ids
    }

    fun likedTracks(): List<Track> {
        val out = mutableListOf<Track>()
        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video
            FROM likes l JOIN tracks t ON t.video_id = l.video_id
            ORDER BY l.liked_at DESC
            """.trimIndent(),
            null,
        ).use { c ->
            while (c.moveToNext()) out.add(readTrack(c))
        }
        return out
    }

    // ---- History & Stats ----

    fun recordPlay(track: Track) {
        val db = writableDatabase
        upsertTrack(db, track)
        val cv = ContentValues().apply {
            put("video_id", track.videoId)
            put("played_at", System.currentTimeMillis())
        }
        db.insert("history", null, cv)
        db.execSQL("DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY played_at DESC LIMIT 2000)")
        writeSyncSnapshot()
    }

    fun recentTracks(limit: Int = 50): List<Track> {
        val out = mutableListOf<Track>()
        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video, MAX(h.played_at) AS lp
            FROM history h JOIN tracks t ON t.video_id = h.video_id
            GROUP BY t.video_id
            ORDER BY lp DESC
            LIMIT ?
            """.trimIndent(),
            arrayOf(limit.toString()),
        ).use { c ->
            while (c.moveToNext()) out.add(readTrack(c))
        }
        return out
    }

    fun topStats(limit: Int = 25): List<TopTrackStat> {
        val out = mutableListOf<TopTrackStat>()
        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video, COUNT(*) AS cnt, MAX(h.played_at) AS lp
            FROM history h JOIN tracks t ON t.video_id = h.video_id
            GROUP BY t.video_id
            ORDER BY cnt DESC, lp DESC
            LIMIT ?
            """.trimIndent(),
            arrayOf(limit.toString()),
        ).use { c ->
            while (c.moveToNext()) out.add(TopTrackStat(readTrack(c), c.getInt(9), c.getLong(10)))
        }
        return out
    }

    fun totalPlays(): Int {
        readableDatabase.rawQuery("SELECT COUNT(*) FROM history", null).use {
            return if (it.moveToFirst()) it.getInt(0) else 0
        }
    }

    // ---- Local Playlists ----

    fun createPlaylist(name: String): Long {
        val trimmed = name.trim()
        require(trimmed.isNotEmpty()) { "Playlist name cannot be empty" }
        val cv = ContentValues().apply {
            put("name", trimmed)
            put("created_at", System.currentTimeMillis())
        }
        val id = writableDatabase.insert("playlists", null, cv)
        writeSyncSnapshot()
        return id
    }

    fun renamePlaylist(id: Long, newName: String) {
        val trimmed = newName.trim()
        if (trimmed.isEmpty()) return
        val cv = ContentValues().apply { put("name", trimmed) }
        writableDatabase.update("playlists", cv, "id=?", arrayOf(id.toString()))
        writeSyncSnapshot()
    }

    fun deletePlaylist(id: Long) {
        val db = writableDatabase
        db.delete("playlist_tracks", "playlist_id=?", arrayOf(id.toString()))
        db.delete("playlists", "id=?", arrayOf(id.toString()))
        writeSyncSnapshot()
    }

    fun addTrackToPlaylist(playlistId: Long, track: Track) {
        val db = writableDatabase
        upsertTrack(db, track)
        val pos = db.rawQuery(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM playlist_tracks WHERE playlist_id=?",
            arrayOf(playlistId.toString()),
        ).use { if (it.moveToFirst()) it.getInt(0) else 0 }
        val cv = ContentValues().apply {
            put("playlist_id", playlistId)
            put("video_id", track.videoId)
            put("position", pos)
        }
        db.insertWithOnConflict("playlist_tracks", null, cv, SQLiteDatabase.CONFLICT_IGNORE)
        writeSyncSnapshot()
    }

    fun removeTrackFromPlaylist(playlistId: Long, videoId: String) {
        writableDatabase.delete("playlist_tracks", "playlist_id=? AND video_id=?", arrayOf(playlistId.toString(), videoId))
        writeSyncSnapshot()
    }

    fun playlists(): List<LocalPlaylist> {
        val out = mutableListOf<LocalPlaylist>()
        readableDatabase.rawQuery(
            """
            SELECT p.id, p.name, COUNT(pt.video_id) AS cnt,
                   (SELECT t.art_url FROM playlist_tracks pt2 JOIN tracks t ON t.video_id = pt2.video_id
                    WHERE pt2.playlist_id = p.id ORDER BY pt2.position ASC LIMIT 1) AS art
            FROM playlists p LEFT JOIN playlist_tracks pt ON p.id = pt.playlist_id
            GROUP BY p.id
            ORDER BY p.created_at DESC
            """.trimIndent(),
            null,
        ).use { c ->
            while (c.moveToNext()) out.add(LocalPlaylist(c.getLong(0), c.getString(1), c.getInt(2), c.getString(3)))
        }
        return out
    }

    fun playlistTracks(playlistId: Long): List<Track> {
        val out = mutableListOf<Track>()
        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video
            FROM playlist_tracks pt JOIN tracks t ON t.video_id = pt.video_id
            WHERE pt.playlist_id = ?
            ORDER BY pt.position ASC
            """.trimIndent(),
            arrayOf(playlistId.toString()),
        ).use { c ->
            while (c.moveToNext()) out.add(readTrack(c))
        }
        return out
    }

    // ---- Search History ----

    fun saveSearch(query: String) {
        val q = query.trim()
        if (q.isEmpty()) return
        val cv = ContentValues().apply {
            put("query", q)
            put("searched_at", System.currentTimeMillis())
        }
        writableDatabase.insertWithOnConflict("search_history", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
        writableDatabase.execSQL("DELETE FROM search_history WHERE query NOT IN (SELECT query FROM search_history ORDER BY searched_at DESC LIMIT 20)")
        writeSyncSnapshot()
    }

    fun clearSearchHistory() {
        writableDatabase.delete("search_history", null, null)
        writeSyncSnapshot()
    }

    fun searchHistory(): List<String> {
        val out = mutableListOf<String>()
        readableDatabase.rawQuery("SELECT query FROM search_history ORDER BY searched_at DESC LIMIT 12", null).use { c ->
            while (c.moveToNext()) out.add(c.getString(0))
        }
        return out
    }

    // ---- Star Ratings (brimell/spicetify-star-ratings port) ----

    private data class HistEntry(val rating: Double, val timeMs: Long)

    private fun normalizeEntries(entries: List<HistEntry>): List<HistEntry> {
        if (entries.isEmpty()) return emptyList()
        val sorted = entries.sortedBy { it.timeMs }
        val out = mutableListOf<HistEntry>()
        for (e in sorted) {
            val r = (e.rating.coerceIn(0.0, 5.0) * 2.0).roundToInt() / 2.0
            val clean = HistEntry(r, e.timeMs)
            val prev = out.lastOrNull()
            if (prev == null) {
                out.add(clean)
                continue
            }
            if ((clean.timeMs - prev.timeMs) <= FIVE_MIN_MS) {
                if (clean.rating == prev.rating) out.removeAt(out.lastIndex) else out[out.lastIndex] = clean
                continue
            }
            out.add(clean)
        }
        return out.sortedByDescending { it.timeMs }
    }

    private fun canonicalRating(entries: List<HistEntry>, useAveraging: Boolean): Double? {
        val norm = normalizeEntries(entries)
        if (norm.isEmpty()) return null
        if (!useAveraging || norm.size == 1) return norm.first().rating
        val now = System.currentTimeMillis()
        val halfLifeMs = 180.0 * 24.0 * 60.0 * 60.0 * 1000.0
        var wSum = 0.0
        var wTotal = 0.0
        for (e in norm) {
            val age = (now - e.timeMs).coerceAtLeast(0L).toDouble()
            val w = 0.5.pow(age / halfLifeMs)
            wSum += e.rating * w
            wTotal += w
        }
        val avg = if (wTotal > 0.0) wSum / wTotal else norm.first().rating
        return (avg.coerceIn(0.0, 5.0) * 2.0).roundToInt() / 2.0
    }

    private fun rawHistoryFor(db: SQLiteDatabase, videoId: String): List<HistEntry> {
        val list = mutableListOf<HistEntry>()
        db.rawQuery(
            "SELECT rating, time_ms FROM rating_history WHERE video_id=? ORDER BY time_ms ASC",
            arrayOf(videoId),
        ).use { c ->
            while (c.moveToNext()) list.add(HistEntry(c.getDouble(0), c.getLong(1)))
        }
        return list
    }

    private fun writeNormalizedHistory(db: SQLiteDatabase, videoId: String, entries: List<HistEntry>) {
        db.delete("rating_history", "video_id=?", arrayOf(videoId))
        for (e in entries) {
            val cv = ContentValues().apply {
                put("video_id", videoId)
                put("rating", e.rating)
                put("time_ms", e.timeMs)
            }
            db.insertWithOnConflict("rating_history", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    fun rateTrack(track: Track, rawRating: Double, timeMs: Long = System.currentTimeMillis()): RatingResult {
        val r = if (halfStarsEnabled) (rawRating.coerceIn(0.0, 5.0) * 2.0).roundToInt() / 2.0
        else rawRating.coerceIn(0.0, 5.0).roundToInt().toDouble()
        val db = writableDatabase
        upsertTrack(db, track)
        val norm = normalizeEntries(rawHistoryFor(db, track.videoId) + HistEntry(r, timeMs))
        writeNormalizedHistory(db, track.videoId, norm)
        val canon = canonicalRating(norm, ratingAveragingEnabled)
        writeSyncSnapshot()
        return RatingResult(track.videoId, canon, norm.size, canon == null)
    }

    fun clearRating(videoId: String) {
        writableDatabase.delete("rating_history", "video_id=?", arrayOf(videoId))
        writeSyncSnapshot()
    }

    fun ratingForTrack(videoId: String): Pair<Double, Int>? {
        val norm = normalizeEntries(rawHistoryFor(readableDatabase, videoId))
        val canon = canonicalRating(norm, ratingAveragingEnabled) ?: return null
        return canon to norm.size
    }

    fun allRatingsMap(): Map<String, Double> {
        val byId = mutableMapOf<String, MutableList<HistEntry>>()
        readableDatabase.rawQuery("SELECT video_id, rating, time_ms FROM rating_history", null).use { c ->
            while (c.moveToNext()) {
                byId.getOrPut(c.getString(0)) { mutableListOf() }.add(HistEntry(c.getDouble(1), c.getLong(2)))
            }
        }
        val out = mutableMapOf<String, Double>()
        for ((vid, entries) in byId) {
            canonicalRating(entries, ratingAveragingEnabled)?.let { r ->
                out[vid] = if (halfStarsEnabled) r else r.roundToInt().toDouble()
            }
        }
        return out
    }

    fun ratingFolderPlaylists(): List<RatingTierPlaylist> {
        val tiers = if (halfStarsEnabled) ALL_TIERS else WHOLE_TIERS
        val buckets = tiers.associateWith { mutableListOf<RatedTrackInfo>() }
        val byId = mutableMapOf<String, MutableList<HistEntry>>()
        val tracksById = mutableMapOf<String, Track>()

        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video,
                   r.rating, r.time_ms
            FROM rating_history r JOIN tracks t ON t.video_id = r.video_id
            """.trimIndent(),
            null,
        ).use { c ->
            while (c.moveToNext()) {
                val track = readTrack(c)
                tracksById[track.videoId] = track
                byId.getOrPut(track.videoId) { mutableListOf() }.add(HistEntry(c.getDouble(9), c.getLong(10)))
            }
        }

        for ((vid, entries) in byId) {
            val norm = normalizeEntries(entries)
            val canon = canonicalRating(norm, ratingAveragingEnabled) ?: continue
            val bucketKey = if (halfStarsEnabled) canon else canon.roundToInt().toDouble()
            val track = tracksById[vid] ?: continue
            buckets[bucketKey]?.add(RatedTrackInfo(track, bucketKey, norm.size, norm.firstOrNull()?.timeMs ?: 0L))
        }

        return tiers.reversed().map { tier ->
            val items = buckets[tier].orEmpty().sortedByDescending { it.lastRatedMs }.map { it.track }
            RatingTierPlaylist(tier, formatTierLabel(tier), items)
        }
    }

    fun buildWeightedMix(count: Int = 25, exponential: Boolean = true, minRating: Double = 0.0): List<Track> {
        val pool = ratingFolderPlaylists()
            .filter { it.rating >= minRating }
            .flatMap { tier ->
                val weight = if (exponential) 2.0.pow(tier.rating) else (tier.rating + 0.5)
                tier.tracks.map { it to weight }
            }
            .toMutableList()
        if (pool.isEmpty()) return emptyList()
        val out = mutableListOf<Track>()
        repeat(count.coerceIn(1, pool.size)) {
            val total = pool.sumOf { it.second }
            var pick = Random.nextDouble() * total
            var idx = 0
            for (i in pool.indices) {
                pick -= pool[i].second
                if (pick <= 0.0) { idx = i; break }
            }
            out.add(pool.removeAt(idx).first)
        }
        return out
    }

    // ---- Full Bidirectional Sync Snapshot (ADB Wireless Debugging + LAN) ----

    private fun trackToJson(t: Track): JSONObject = JSONObject()
        .put("video_id", t.videoId)
        .put("title", t.title)
        .put("artist", t.artist)
        .put("artist_id", t.artistId.orEmpty())
        .put("album", t.album.orEmpty())
        .put("album_id", t.albumId.orEmpty())
        .put("duration_s", (t.durationSec ?: 0L).toDouble())
        .put("art_url", t.artUrl.orEmpty())
        .put("is_video", t.isVideo)

    private fun jsonToTrack(obj: JSONObject?): Track? {
        if (obj == null) return null
        val vid = obj.optString("video_id").ifBlank { obj.optString("id") }
        val title = obj.optString("title")
        if (vid.isBlank() || title.isBlank()) return null
        return Track(
            videoId = vid,
            title = title,
            artist = obj.optString("artist"),
            artistId = obj.optString("artist_id").takeIf { it.isNotBlank() },
            album = obj.optString("album").takeIf { it.isNotBlank() },
            albumId = obj.optString("album_id").takeIf { it.isNotBlank() },
            durationSec = obj.optDouble("duration_s", 0.0).toLong().takeIf { it > 0 },
            artUrl = obj.optString("art_url").takeIf { it.startsWith("http") },
            isVideo = obj.optBoolean("is_video", false),
        )
    }

    fun exportRatingsJson(): JSONObject {
        val byId = mutableMapOf<String, MutableList<HistEntry>>()
        val tracksById = mutableMapOf<String, Track>()
        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video,
                   r.rating, r.time_ms
            FROM rating_history r JOIN tracks t ON t.video_id = r.video_id
            """.trimIndent(),
            null,
        ).use { c ->
            while (c.moveToNext()) {
                val t = readTrack(c)
                tracksById[t.videoId] = t
                byId.getOrPut(t.videoId) { mutableListOf() }.add(HistEntry(c.getDouble(9), c.getLong(10)))
            }
        }
        val tracksObj = JSONObject()
        for ((vid, entries) in byId) {
            val t = tracksById[vid] ?: continue
            val hist = JSONArray()
            normalizeEntries(entries).forEach { e ->
                hist.put(JSONObject().put("rating", e.rating).put("time_ms", e.timeMs))
            }
            tracksObj.put(
                vid,
                JSONObject()
                    .put("id", vid)
                    .put("title", t.title)
                    .put("artist", t.artist)
                    .put("album", t.album.orEmpty())
                    .put("art_url", t.artUrl.orEmpty())
                    .put("duration_s", (t.durationSec ?: 0L).toDouble())
                    .put("history", hist),
            )
        }
        return JSONObject().put("tracks", tracksObj)
    }

    fun exportFullSyncJson(): JSONObject {
        val root = JSONObject()
            .put("version", 1)
            .put("source", "android")
            .put("updated_at", System.currentTimeMillis())
            .put("ratings", exportRatingsJson().optJSONObject("tracks") ?: JSONObject())

        val likesArr = JSONArray()
        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video, l.liked_at
            FROM likes l JOIN tracks t ON t.video_id = l.video_id
            ORDER BY l.liked_at DESC
            """.trimIndent(),
            null,
        ).use { c ->
            while (c.moveToNext()) {
                val t = readTrack(c)
                likesArr.put(JSONObject().put("video_id", t.videoId).put("liked_at", c.getLong(9)).put("track", trackToJson(t)))
            }
        }
        root.put("likes", likesArr)

        val playlistsArr = JSONArray()
        readableDatabase.rawQuery("SELECT id, name, created_at FROM playlists ORDER BY created_at DESC", null).use { c ->
            while (c.moveToNext()) {
                val pid = c.getLong(0)
                val plTracks = JSONArray()
                playlistTracks(pid).forEach { plTracks.put(trackToJson(it)) }
                playlistsArr.put(JSONObject().put("name", c.getString(1)).put("created_at", c.getLong(2)).put("tracks", plTracks))
            }
        }
        root.put("playlists", playlistsArr)

        val histArr = JSONArray()
        readableDatabase.rawQuery(
            """
            SELECT t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video, h.played_at
            FROM history h JOIN tracks t ON t.video_id = h.video_id
            ORDER BY h.played_at DESC
            LIMIT 500
            """.trimIndent(),
            null,
        ).use { c ->
            while (c.moveToNext()) {
                val t = readTrack(c)
                histArr.put(JSONObject().put("video_id", t.videoId).put("played_at", c.getLong(9)).put("track", trackToJson(t)))
            }
        }
        root.put("history", histArr)

        val searchArr = JSONArray()
        readableDatabase.rawQuery("SELECT query, searched_at FROM search_history ORDER BY searched_at DESC LIMIT 30", null).use { c ->
            while (c.moveToNext()) {
                searchArr.put(JSONObject().put("query", c.getString(0)).put("searched_at", c.getLong(1)))
            }
        }
        root.put("search_history", searchArr)

        return root
    }

    fun mergeRemoteRatingsJson(tracksObj: JSONObject): Int {
        val db = writableDatabase
        var merged = 0
        val keys = tracksObj.keys()
        while (keys.hasNext()) {
            val vid = keys.next()
            val rec = tracksObj.optJSONObject(vid) ?: continue
            val title = rec.optString("title")
            if (title.isBlank()) continue
            val track = Track(
                videoId = vid,
                title = title,
                artist = rec.optString("artist"),
                album = rec.optString("album").takeIf { it.isNotBlank() },
                durationSec = rec.optDouble("duration_s", 0.0).toLong().takeIf { it > 0 },
                artUrl = rec.optString("art_url").takeIf { it.startsWith("http") },
            )
            upsertTrack(db, track)
            val existing = rawHistoryFor(db, vid).toMutableList()
            val seen = existing.map { it.timeMs to it.rating }.toMutableSet()
            val hist = rec.optJSONArray("history") ?: continue
            var changed = false
            for (i in 0 until hist.length()) {
                val e = hist.optJSONObject(i) ?: continue
                val r = (e.optDouble("rating", 0.0) * 2.0).roundToInt() / 2.0
                val t = e.optLong("time_ms", 0L)
                if (t > 0 && seen.add(t to r)) {
                    existing.add(HistEntry(r, t))
                    changed = true
                }
            }
            if (changed) {
                writeNormalizedHistory(db, vid, normalizeEntries(existing))
                merged++
            }
        }
        return merged
    }

    fun importFullSyncJson(root: JSONObject): Int {
        val db = writableDatabase
        var changes = 0

        // 1) Ratings
        root.optJSONObject("ratings")?.let { changes += mergeRemoteRatingsJson(it) }

        // 2) Likes (union by video_id)
        val likesArr = root.optJSONArray("likes") ?: JSONArray()
        val existingLikes = likedIds()
        for (i in 0 until likesArr.length()) {
            val item = likesArr.optJSONObject(i) ?: continue
            val track = jsonToTrack(item.optJSONObject("track")) ?: continue
            upsertTrack(db, track)
            if (track.videoId !in existingLikes) {
                val cv = ContentValues().apply {
                    put("video_id", track.videoId)
                    put("liked_at", item.optLong("liked_at", System.currentTimeMillis()))
                }
                db.insertWithOnConflict("likes", null, cv, SQLiteDatabase.CONFLICT_IGNORE)
                changes++
            }
        }

        // 3) Custom Playlists (union by case-insensitive name, skipping Rating tier playlists)
        val plArr = root.optJSONArray("playlists") ?: JSONArray()
        val existingPlaylists = playlists().associateBy { it.name.trim().lowercase() }.toMutableMap()
        for (i in 0 until plArr.length()) {
            val plObj = plArr.optJSONObject(i) ?: continue
            val name = plObj.optString("name").trim()
            if (name.isEmpty()) continue
            val key = name.lowercase()
            var plId = existingPlaylists[key]?.id
            if (plId == null) {
                val cv = ContentValues().apply {
                    put("name", name)
                    put("created_at", plObj.optLong("created_at", System.currentTimeMillis()))
                }
                plId = db.insert("playlists", null, cv)
                existingPlaylists[key] = LocalPlaylist(plId, name, 0, null)
                changes++
            }
            val existingIds = playlistTracks(plId).map { it.videoId }.toMutableSet()
            var pos = existingIds.size
            val tracksArr = plObj.optJSONArray("tracks") ?: JSONArray()
            for (j in 0 until tracksArr.length()) {
                val track = jsonToTrack(tracksArr.optJSONObject(j)) ?: continue
                if (track.videoId in existingIds) continue
                upsertTrack(db, track)
                val cv = ContentValues().apply {
                    put("playlist_id", plId)
                    put("video_id", track.videoId)
                    put("position", pos++)
                }
                db.insertWithOnConflict("playlist_tracks", null, cv, SQLiteDatabase.CONFLICT_IGNORE)
                existingIds.add(track.videoId)
                changes++
            }
        }

        // 4) Listening History (union by video_id + played_at)
        val existingPlays = mutableSetOf<Pair<String, Long>>()
        db.rawQuery("SELECT video_id, played_at FROM history", null).use { c ->
            while (c.moveToNext()) existingPlays.add(c.getString(0) to c.getLong(1))
        }
        val histArr = root.optJSONArray("history") ?: JSONArray()
        for (i in 0 until histArr.length()) {
            val item = histArr.optJSONObject(i) ?: continue
            val track = jsonToTrack(item.optJSONObject("track")) ?: continue
            val playedAt = item.optLong("played_at", 0L)
            if (playedAt <= 0L || !existingPlays.add(track.videoId to playedAt)) continue
            upsertTrack(db, track)
            val cv = ContentValues().apply {
                put("video_id", track.videoId)
                put("played_at", playedAt)
            }
            db.insert("history", null, cv)
            changes++
        }

        // 5) Search History (union by query)
        val existingQueries = searchHistory().map { it.lowercase() }.toMutableSet()
        val searchArr = root.optJSONArray("search_history") ?: JSONArray()
        for (i in 0 until searchArr.length()) {
            val item = searchArr.optJSONObject(i) ?: continue
            val q = item.optString("query").trim()
            if (q.isEmpty() || q.lowercase() in existingQueries) continue
            val cv = ContentValues().apply {
                put("query", q)
                put("searched_at", item.optLong("searched_at", System.currentTimeMillis()))
            }
            db.insertWithOnConflict("search_history", null, cv, SQLiteDatabase.CONFLICT_IGNORE)
            existingQueries.add(q.lowercase())
            changes++
        }

        return changes
    }

    fun writeSyncSnapshot() {
        if (!writingSnapshot.compareAndSet(false, true)) return
        try {
            val json = exportFullSyncJson().toString()
            snapshotTmpFile.writeText(json, Charsets.UTF_8)
            snapshotTmpFile.renameTo(snapshotFile)
        } catch (_: Exception) {
            // Best-effort snapshot export
        } finally {
            writingSnapshot.set(false)
        }
    }

    fun consumeIncomingSync(): Pair<Boolean, Int> {
        if (!incomingFile.isFile) return false to 0
        return try {
            val raw = incomingFile.readText(Charsets.UTF_8)
            incomingFile.delete()
            if (raw.isBlank()) return false to 0
            val json = JSONObject(raw)
            val changed = importFullSyncJson(json)
            lastSyncAtMs = System.currentTimeMillis()
            lastSyncSummary = if (changed > 0) "Synced $changed new item(s) from Linux Mint" else "Up to date with Linux Mint"
            writeSyncSnapshot()
            true to changed
        } catch (_: Exception) {
            false to 0
        }
    }

    private fun readTrack(c: android.database.Cursor): Track = Track(
        videoId = c.getString(0),
        title = c.getString(1),
        artist = c.getString(2),
        artistId = c.getString(3),
        album = c.getString(4),
        albumId = c.getString(5),
        durationSec = if (c.isNull(6)) null else c.getLong(6),
        artUrl = c.getString(7),
        isVideo = c.getInt(8) != 0,
    )

    companion object {
        const val FIVE_MIN_MS = 5L * 60L * 1000L
        val ALL_TIERS = listOf(0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0)
        val WHOLE_TIERS = listOf(0.0, 1.0, 2.0, 3.0, 4.0, 5.0)

        fun formatTierLabel(rating: Double): String {
            val rounded = (rating * 2.0).roundToInt() / 2.0
            return if (rounded == rounded.toInt().toDouble()) rounded.toInt().toString()
            else "%.1f".format(rounded)
        }
    }
}
