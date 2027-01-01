package com.sung.player.plus.store

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.sung.player.plus.BuildConfig
import com.sung.player.plus.model.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.random.Random

/**
 * Unified SQLite v3 library & settings store for Sung+ Pixel 10 (Android 17).
 * Preserves full compatibility with v2 (`sung_plus_library.db`) and adds:
 *   - Playlist Folders & Smart Playlists
 *   - Taste / "Not for me" blocklist
 *   - Pinned items & Followed artists/podcasts
 *   - Saved Queue Sessions
 *   - Music Servers (Subsonic / Navidrome & Jellyfin)
 *   - Appearance / Stages / Season / Inline Stars / Audio Effects / SpotDL settings
 *   - Top Artists & Rating Distribution Statistics
 *   - Atomic ADB Wireless Debugging bidirectional sync snapshots
 */
class SungLibraryStore(context: Context) : SQLiteOpenHelper(context, "sung_plus_library.db", null, 3) {

    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences("sung_plus_settings", Context.MODE_PRIVATE)
    private val snapshotFile = File(appContext.filesDir, "sung_sync_snapshot.json")
    private val snapshotTmpFile = File(appContext.filesDir, "sung_sync_snapshot.tmp")
    private val incomingFile = File(appContext.filesDir, "sung_sync_incoming.json")
    private val writingSnapshot = AtomicBoolean(false)

    // ---- Core Playback & Ratings Prefs ----

    var audioSaver: Boolean
        get() = prefs.getBoolean("audio_saver", false)
        set(v) = prefs.edit().putBoolean("audio_saver", v).apply()

    var loudnessNormalize: Boolean
        get() = prefs.getBoolean("loudness_normalize", true)
        set(v) = prefs.edit().putBoolean("loudness_normalize", v).apply()

    var autoRadio: Boolean
        get() = prefs.getBoolean("auto_radio", true)
        set(v) = prefs.edit().putBoolean("auto_radio", v).apply()

    var halfStarsEnabled: Boolean
        get() = prefs.getBoolean("rating_half_stars", true)
        set(v) = prefs.edit().putBoolean("rating_half_stars", v).apply()

    var ratingAveragingEnabled: Boolean
        get() = prefs.getBoolean("rating_averaging", true)
        set(v) = prefs.edit().putBoolean("rating_averaging", v).apply()

    var chartCountry: String
        get() = prefs.getString("chart_country", "US").orEmpty().ifBlank { "US" }
        set(v) = prefs.edit().putString("chart_country", v).apply()

    var lastSyncSummary: String
        get() = prefs.getString("last_sync_summary", "Waiting for wireless ADB sync…").orEmpty()
        set(v) = prefs.edit().putString("last_sync_summary", v).apply()

    var lastSyncAtMs: Long
        get() = prefs.getLong("last_sync_at_ms", 0L)
        set(v) = prefs.edit().putLong("last_sync_at_ms", v).apply()

    var appearanceSettings: AppearanceSettings
        get() = AppearanceSettings(
            themePreset = ThemePreset.fromKey(prefs.getString("theme_preset", ThemePreset.TOKYO_NIGHT.key)),
            accentPreset = AccentPreset.fromKey(prefs.getString("accent_preset", AccentPreset.SAPPHIRE.key)),
            stageStyle = StageStyle.fromKey(prefs.getString("stage_style", StageStyle.COVER.key)),
            seasonEffect = SeasonEffect.fromKey(prefs.getString("season_effect", SeasonEffect.OFF.key)),
            dynamicBackdrop = prefs.getBoolean("dynamic_backdrop", true),
            backdropIntensity = prefs.getFloat("backdrop_intensity", 0.45f),
            compactRows = prefs.getBoolean("compact_rows", false),
            showRomanization = prefs.getBoolean("show_romanization", true),
            starsInBar = prefs.getBoolean("stars_in_bar", true),
            starsInRows = prefs.getBoolean("stars_in_rows", false),
        )
        set(v) = prefs.edit()
            .putString("theme_preset", v.themePreset.key)
            .putString("accent_preset", v.accentPreset.key)
            .putString("stage_style", v.stageStyle.key)
            .putString("season_effect", v.seasonEffect.key)
            .putBoolean("dynamic_backdrop", v.dynamicBackdrop)
            .putFloat("backdrop_intensity", v.backdropIntensity)
            .putBoolean("compact_rows", v.compactRows)
            .putBoolean("show_romanization", v.showRomanization)
            .putBoolean("stars_in_bar", v.starsInBar)
            .putBoolean("stars_in_rows", v.starsInRows)
            .apply()

    var audioEffectsSettings: AudioEffectsSettings
        get() {
            val bandStr = prefs.getString("eq_bands", "0,0,0,0,0").orEmpty()
            val bands = bandStr.split(",").mapNotNull { it.toIntOrNull() }.take(5)
                .let { if (it.size == 5) it else listOf(0, 0, 0, 0, 0) }
            return AudioEffectsSettings(
                speed = prefs.getFloat("fx_speed", 1.0f).coerceIn(0.5f, 2.0f),
                pitch = prefs.getFloat("fx_pitch", 1.0f).coerceIn(0.75f, 1.5f),
                eqEnabled = prefs.getBoolean("eq_enabled", false),
                eqPreset = EqualizerPreset.fromKey(prefs.getString("eq_preset", EqualizerPreset.FLAT.key)),
                eqBandsDb = bands,
                bassBoost = prefs.getInt("fx_bass_boost", 0).coerceIn(0, 1000),
                virtualizer = prefs.getInt("fx_virtualizer", 0).coerceIn(0, 1000),
                crossfadeSec = prefs.getInt("fx_crossfade_sec", 0).coerceIn(0, 12),
                loudnessNormalize = loudnessNormalize,
                audioSaver = audioSaver,
                keepPlayedOffline = prefs.getBoolean("keep_played_offline", false),
                offlineLimitMb = prefs.getInt("offline_limit_mb", 1024).coerceIn(128, 8192),
            )
        }
        set(v) {
            loudnessNormalize = v.loudnessNormalize
            audioSaver = v.audioSaver
            prefs.edit()
                .putFloat("fx_speed", v.speed)
                .putFloat("fx_pitch", v.pitch)
                .putBoolean("eq_enabled", v.eqEnabled)
                .putString("eq_preset", v.eqPreset.key)
                .putString("eq_bands", v.eqBandsDb.joinToString(","))
                .putInt("fx_bass_boost", v.bassBoost)
                .putInt("fx_virtualizer", v.virtualizer)
                .putInt("fx_crossfade_sec", v.crossfadeSec)
                .putBoolean("keep_played_offline", v.keepPlayedOffline)
                .putInt("offline_limit_mb", v.offlineLimitMb)
                .apply()
        }

    var spotdlSettings: SpotdlSettings
        get() = SpotdlSettings(
            mode = SpotdlMode.fromKey(prefs.getString("spotdl_mode", SpotdlMode.ON_DEVICE.key)),
            format = SpotdlFormat.fromKey(prefs.getString("spotdl_format", SpotdlFormat.M4A.key)),
            preset = SpotdlPreset.fromKey(prefs.getString("spotdl_preset", SpotdlPreset.HIGH.key)),
            saveLyrics = prefs.getBoolean("spotdl_save_lyrics", true),
        )
        set(v) = prefs.edit()
            .putString("spotdl_mode", v.mode.key)
            .putString("spotdl_format", v.format.key)
            .putString("spotdl_preset", v.preset.key)
            .putBoolean("spotdl_save_lyrics", v.saveLyrics)
            .apply()

    var pcSyncUrl: String
        get() = prefs.getString("pc_sync_url", BuildConfig.DEFAULT_PC_SYNC_URL)
            .orEmpty().ifBlank { BuildConfig.DEFAULT_PC_SYNC_URL }
        set(v) = prefs.edit().putString("pc_sync_url", v.trim()).apply()

    // ---- Music Servers (stored as JSON in SharedPreferences) ----

    fun musicServers(): List<MusicServerConfig> {
        val raw = prefs.getString("music_servers_json", "[]").orEmpty()
        return runCatching {
            val arr = JSONArray(raw)
            (0 until arr.length()).mapNotNull { i ->
                val o = arr.optJSONObject(i) ?: return@mapNotNull null
                MusicServerConfig(
                    id = o.optString("id"),
                    name = o.optString("name"),
                    type = ServerType.fromKey(o.optString("type")),
                    url = o.optString("url"),
                    username = o.optString("username"),
                    passwordOrToken = o.optString("secret"),
                    enabled = o.optBoolean("enabled", true),
                )
            }
        }.getOrDefault(emptyList())
    }

    fun saveMusicServer(cfg: MusicServerConfig) {
        val list = musicServers().filterNot { it.id == cfg.id } + cfg
        saveMusicServersList(list)
    }

    fun deleteMusicServer(id: String) {
        saveMusicServersList(musicServers().filterNot { it.id == id })
    }

    private fun saveMusicServersList(list: List<MusicServerConfig>) {
        val arr = JSONArray()
        list.forEach { s ->
            arr.put(
                JSONObject()
                    .put("id", s.id)
                    .put("name", s.name)
                    .put("type", s.type.key)
                    .put("url", s.url)
                    .put("username", s.username)
                    .put("secret", s.passwordOrToken)
                    .put("enabled", s.enabled)
            )
        }
        prefs.edit().putString("music_servers_json", arr.toString()).apply()
    }

    // ---- SQLite Schema ----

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
                is_video INTEGER DEFAULT 0,
                source TEXT DEFAULT 'youtube',
                direct_uri TEXT,
                genre TEXT,
                year INTEGER
            )
            """.trimIndent()
        )
        db.execSQL("CREATE TABLE likes (video_id TEXT PRIMARY KEY, liked_at INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL, played_at INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE playlists (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at INTEGER NOT NULL, folder_id INTEGER)")
        db.execSQL("CREATE TABLE playlist_tracks (playlist_id INTEGER NOT NULL, video_id TEXT NOT NULL, position INTEGER NOT NULL, PRIMARY KEY (playlist_id, video_id))")
        db.execSQL("CREATE TABLE search_history (query TEXT PRIMARY KEY, searched_at INTEGER NOT NULL)")
        createRatingTables(db)
        createV3Tables(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) createRatingTables(db)
        if (oldVersion < 3) {
            runCatching { db.execSQL("ALTER TABLE tracks ADD COLUMN source TEXT DEFAULT 'youtube'") }
            runCatching { db.execSQL("ALTER TABLE tracks ADD COLUMN direct_uri TEXT") }
            runCatching { db.execSQL("ALTER TABLE tracks ADD COLUMN genre TEXT") }
            runCatching { db.execSQL("ALTER TABLE tracks ADD COLUMN year INTEGER") }
            runCatching { db.execSQL("ALTER TABLE playlists ADD COLUMN folder_id INTEGER") }
            createV3Tables(db)
        }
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

    private fun createV3Tables(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE IF NOT EXISTS playlist_folders (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at INTEGER NOT NULL)")
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS smart_playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                min_rating REAL,
                max_rating REAL,
                liked_only INTEGER DEFAULT 0,
                min_plays INTEGER DEFAULT 0,
                source_filter TEXT,
                limit_count INTEGER DEFAULT 50,
                sort_by TEXT DEFAULT 'rated'
            )
            """.trimIndent()
        )
        db.execSQL("CREATE TABLE IF NOT EXISTS blocked_tracks (video_id TEXT PRIMARY KEY, blocked_at INTEGER NOT NULL)")
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS pinned_items (
                item_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                subtitle TEXT NOT NULL,
                art_url TEXT,
                pinned_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS followed_items (
                item_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                subtitle TEXT NOT NULL,
                art_url TEXT,
                followed_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS saved_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                current_index INTEGER DEFAULT 0,
                tracks_json TEXT NOT NULL,
                saved_at INTEGER NOT NULL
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
            put("source", track.source.key)
            put("direct_uri", track.directUri)
            put("genre", track.genre)
            put("year", track.year)
        }
        db.insertWithOnConflict("tracks", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    private val trackCols = "t.video_id, t.title, t.artist, t.artist_id, t.album, t.album_id, t.duration_sec, t.art_url, t.is_video, t.source, t.direct_uri, t.genre, t.year"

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
        source = if (c.columnCount > 9 && !c.isNull(9)) TrackSource.fromKey(c.getString(9)) else TrackSource.YOUTUBE,
        directUri = if (c.columnCount > 10) c.getString(10) else null,
        genre = if (c.columnCount > 11) c.getString(11) else null,
        year = if (c.columnCount > 12 && !c.isNull(12)) c.getInt(12) else null,
    )

    // ---- Likes ----

    fun isLiked(videoId: String): Boolean =
        readableDatabase.rawQuery("SELECT 1 FROM likes WHERE video_id=?", arrayOf(videoId)).use { it.moveToFirst() }

    fun toggleLike(track: Track): Boolean {
        val db = writableDatabase
        upsertTrack(db, track)
        val liked = if (isLiked(track.videoId)) {
            db.delete("likes", "video_id=?", arrayOf(track.videoId))
            false
        } else {
            db.insertWithOnConflict("likes", null, ContentValues().apply {
                put("video_id", track.videoId)
                put("liked_at", System.currentTimeMillis())
            }, SQLiteDatabase.CONFLICT_REPLACE)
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
        readableDatabase.rawQuery("SELECT $trackCols FROM likes l JOIN tracks t ON t.video_id = l.video_id ORDER BY l.liked_at DESC", null)
            .use { c -> while (c.moveToNext()) out.add(readTrack(c)) }
        return out
    }

    // ---- Taste / "Not for me" Blocklist ----

    fun isBlocked(videoId: String): Boolean =
        readableDatabase.rawQuery("SELECT 1 FROM blocked_tracks WHERE video_id=?", arrayOf(videoId)).use { it.moveToFirst() }

    fun toggleBlock(track: Track): Boolean {
        val db = writableDatabase
        upsertTrack(db, track)
        return if (isBlocked(track.videoId)) {
            db.delete("blocked_tracks", "video_id=?", arrayOf(track.videoId))
            false
        } else {
            db.insertWithOnConflict("blocked_tracks", null, ContentValues().apply {
                put("video_id", track.videoId)
                put("blocked_at", System.currentTimeMillis())
            }, SQLiteDatabase.CONFLICT_REPLACE)
            true
        }
    }

    fun blockedIds(): Set<String> {
        val ids = mutableSetOf<String>()
        readableDatabase.rawQuery("SELECT video_id FROM blocked_tracks", null).use { c ->
            while (c.moveToNext()) ids.add(c.getString(0))
        }
        return ids
    }

    fun blockedTracks(): List<Track> {
        val out = mutableListOf<Track>()
        readableDatabase.rawQuery("SELECT $trackCols FROM blocked_tracks b JOIN tracks t ON t.video_id = b.video_id ORDER BY b.blocked_at DESC", null)
            .use { c -> while (c.moveToNext()) out.add(readTrack(c)) }
        return out
    }

    // ---- History & Rich Statistics ----

    fun recordPlay(track: Track) {
        val db = writableDatabase
        upsertTrack(db, track)
        db.insert("history", null, ContentValues().apply {
            put("video_id", track.videoId)
            put("played_at", System.currentTimeMillis())
        })
        db.execSQL("DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY played_at DESC LIMIT 3000)")
        writeSyncSnapshot()
    }

    fun recentTracks(limit: Int = 50): List<Track> {
        val out = mutableListOf<Track>()
        readableDatabase.rawQuery(
            "SELECT $trackCols, MAX(h.played_at) AS lp FROM history h JOIN tracks t ON t.video_id = h.video_id GROUP BY t.video_id ORDER BY lp DESC LIMIT ?",
            arrayOf(limit.toString()),
        ).use { c -> while (c.moveToNext()) out.add(readTrack(c)) }
        return out
    }

    fun topStats(limit: Int = 25): List<TopTrackStat> {
        val out = mutableListOf<TopTrackStat>()
        readableDatabase.rawQuery(
            "SELECT $trackCols, COUNT(*) AS cnt, MAX(h.played_at) AS lp FROM history h JOIN tracks t ON t.video_id = h.video_id GROUP BY t.video_id ORDER BY cnt DESC, lp DESC LIMIT ?",
            arrayOf(limit.toString()),
        ).use { c -> while (c.moveToNext()) out.add(TopTrackStat(readTrack(c), c.getInt(13), c.getLong(14))) }
        return out
    }

    fun topArtists(limit: Int = 20): List<TopArtistStat> {
        val out = mutableListOf<TopArtistStat>()
        readableDatabase.rawQuery(
            """
            SELECT t.artist, COUNT(*) AS plays, COUNT(DISTINCT t.video_id) AS tracks, MAX(t.art_url) AS art
            FROM history h JOIN tracks t ON t.video_id = h.video_id
            WHERE t.artist != ''
            GROUP BY t.artist
            ORDER BY plays DESC
            LIMIT ?
            """.trimIndent(),
            arrayOf(limit.toString()),
        ).use { c ->
            while (c.moveToNext()) out.add(TopArtistStat(c.getString(0), c.getInt(1), c.getInt(2), c.getString(3)))
        }
        return out
    }

    fun totalPlays(): Int =
        readableDatabase.rawQuery("SELECT COUNT(*) FROM history", null).use { if (it.moveToFirst()) it.getInt(0) else 0 }

    fun listeningSummary(): ListeningSummary {
        val totalPlays = totalPlays()
        var unique = 0
        var totalDur = 0L
        readableDatabase.rawQuery(
            "SELECT COUNT(DISTINCT h.video_id), COALESCE(SUM(COALESCE(t.duration_sec, 0)), 0) FROM history h JOIN tracks t ON t.video_id = h.video_id",
            null,
        ).use { c ->
            if (c.moveToFirst()) {
                unique = c.getInt(0)
                totalDur = c.getLong(1)
            }
        }
        val ratings = allRatingsMap()
        val dist = mutableMapOf(0 to 0, 1 to 0, 2 to 0, 3 to 0, 4 to 0, 5 to 0)
        ratings.values.forEach { r ->
            val bucket = r.roundToInt().coerceIn(0, 5)
            dist[bucket] = (dist[bucket] ?: 0) + 1
        }
        return ListeningSummary(
            totalPlays = totalPlays,
            uniqueTracks = unique,
            totalDurationSec = totalDur,
            likedCount = likedIds().size,
            ratedCount = ratings.size,
            ratingDistribution = dist,
        )
    }

    // ---- Playlist Folders ----

    fun createFolder(name: String): Long =
        writableDatabase.insert("playlist_folders", null, ContentValues().apply {
            put("name", name.trim())
            put("created_at", System.currentTimeMillis())
        })

    fun deleteFolder(id: Long) {
        val db = writableDatabase
        db.execSQL("UPDATE playlists SET folder_id = NULL WHERE folder_id = ?", arrayOf(id.toString()))
        db.delete("playlist_folders", "id=?", arrayOf(id.toString()))
    }

    fun folders(): List<PlaylistFolder> {
        val out = mutableListOf<PlaylistFolder>()
        readableDatabase.rawQuery(
            "SELECT f.id, f.name, COUNT(p.id) FROM playlist_folders f LEFT JOIN playlists p ON p.folder_id = f.id GROUP BY f.id ORDER BY f.name ASC",
            null,
        ).use { c -> while (c.moveToNext()) out.add(PlaylistFolder(c.getLong(0), c.getString(1), c.getInt(2))) }
        return out
    }

    fun movePlaylistToFolder(playlistId: Long, folderId: Long?) {
        val cv = ContentValues().apply {
            if (folderId == null) putNull("folder_id") else put("folder_id", folderId)
        }
        writableDatabase.update("playlists", cv, "id=?", arrayOf(playlistId.toString()))
    }

    // ---- Local Playlists ----

    fun createPlaylist(name: String, folderId: Long? = null): Long {
        val trimmed = name.trim()
        require(trimmed.isNotEmpty()) { "Playlist name cannot be empty" }
        val cv = ContentValues().apply {
            put("name", trimmed)
            put("created_at", System.currentTimeMillis())
            if (folderId != null) put("folder_id", folderId)
        }
        val id = writableDatabase.insert("playlists", null, cv)
        writeSyncSnapshot()
        return id
    }

    fun renamePlaylist(id: Long, newName: String) {
        val trimmed = newName.trim()
        if (trimmed.isEmpty()) return
        writableDatabase.update("playlists", ContentValues().apply { put("name", trimmed) }, "id=?", arrayOf(id.toString()))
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
        db.insertWithOnConflict("playlist_tracks", null, ContentValues().apply {
            put("playlist_id", playlistId)
            put("video_id", track.videoId)
            put("position", pos)
        }, SQLiteDatabase.CONFLICT_IGNORE)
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
                    WHERE pt2.playlist_id = p.id ORDER BY pt2.position ASC LIMIT 1) AS art,
                   p.folder_id
            FROM playlists p LEFT JOIN playlist_tracks pt ON p.id = pt.playlist_id
            GROUP BY p.id
            ORDER BY p.created_at DESC
            """.trimIndent(),
            null,
        ).use { c ->
            while (c.moveToNext()) {
                out.add(LocalPlaylist(c.getLong(0), c.getString(1), c.getInt(2), c.getString(3), if (c.isNull(4)) null else c.getLong(4)))
            }
        }
        return out
    }

    fun playlistTracks(playlistId: Long): List<Track> {
        val out = mutableListOf<Track>()
        readableDatabase.rawQuery(
            "SELECT $trackCols FROM playlist_tracks pt JOIN tracks t ON t.video_id = pt.video_id WHERE pt.playlist_id = ? ORDER BY pt.position ASC",
            arrayOf(playlistId.toString()),
        ).use { c -> while (c.moveToNext()) out.add(readTrack(c)) }
        return out
    }

    // ---- Smart Playlists ----

    fun createSmartPlaylist(sp: SmartPlaylist): Long =
        writableDatabase.insert("smart_playlists", null, ContentValues().apply {
            put("name", sp.name.trim())
            if (sp.minRating != null) put("min_rating", sp.minRating) else putNull("min_rating")
            if (sp.maxRating != null) put("max_rating", sp.maxRating) else putNull("max_rating")
            put("liked_only", if (sp.likedOnly) 1 else 0)
            put("min_plays", sp.minPlays)
            if (sp.sourceFilter != null) put("source_filter", sp.sourceFilter.key) else putNull("source_filter")
            put("limit_count", sp.limitCount.coerceIn(5, 200))
            put("sort_by", sp.sortBy.key)
        })

    fun deleteSmartPlaylist(id: Long) {
        writableDatabase.delete("smart_playlists", "id=?", arrayOf(id.toString()))
    }

    fun smartPlaylists(): List<SmartPlaylist> {
        val out = mutableListOf<SmartPlaylist>()
        readableDatabase.rawQuery("SELECT id, name, min_rating, max_rating, liked_only, min_plays, source_filter, limit_count, sort_by FROM smart_playlists ORDER BY name ASC", null)
            .use { c ->
                while (c.moveToNext()) {
                    out.add(
                        SmartPlaylist(
                            id = c.getLong(0),
                            name = c.getString(1),
                            minRating = if (c.isNull(2)) null else c.getDouble(2),
                            maxRating = if (c.isNull(3)) null else c.getDouble(3),
                            likedOnly = c.getInt(4) != 0,
                            minPlays = c.getInt(5),
                            sourceFilter = if (c.isNull(6)) null else TrackSource.fromKey(c.getString(6)),
                            limitCount = c.getInt(7),
                            sortBy = SmartSort.fromKey(c.getString(8)),
                        )
                    )
                }
            }
        return out
    }

    fun evaluateSmartPlaylist(sp: SmartPlaylist): List<Track> {
        val blocked = blockedIds()
        val liked = likedIds()
        val ratings = allRatingsMap()
        val plays = mutableMapOf<String, Pair<Int, Long>>()
        readableDatabase.rawQuery("SELECT video_id, COUNT(*), MAX(played_at) FROM history GROUP BY video_id", null)
            .use { c -> while (c.moveToNext()) plays[c.getString(0)] = c.getInt(1) to c.getLong(2) }

        val all = mutableListOf<Track>()
        readableDatabase.rawQuery("SELECT $trackCols FROM tracks t", null).use { c ->
            while (c.moveToNext()) all.add(readTrack(c))
        }
        val filtered = all.filter { t ->
            if (t.videoId in blocked) return@filter false
            if (sp.likedOnly && t.videoId !in liked) return@filter false
            if (sp.sourceFilter != null && t.source != sp.sourceFilter) return@filter false
            val p = plays[t.videoId]?.first ?: 0
            if (p < sp.minPlays) return@filter false
            val r = ratings[t.videoId]
            if (sp.minRating != null && (r == null || r < sp.minRating)) return@filter false
            if (sp.maxRating != null && (r == null || r > sp.maxRating)) return@filter false
            true
        }
        val sorted = when (sp.sortBy) {
            SmartSort.RECENT -> filtered.sortedByDescending { plays[it.videoId]?.second ?: 0L }
            SmartSort.TOP_PLAYED -> filtered.sortedByDescending { plays[it.videoId]?.first ?: 0 }
            SmartSort.HIGHEST_RATED -> filtered.sortedByDescending { ratings[it.videoId] ?: -1.0 }
            SmartSort.TITLE -> filtered.sortedBy { it.title.lowercase() }
            SmartSort.RANDOM -> filtered.shuffled()
        }
        return sorted.take(sp.limitCount)
    }

    // ---- Pinned & Followed ----

    fun isPinned(itemId: String): Boolean =
        readableDatabase.rawQuery("SELECT 1 FROM pinned_items WHERE item_id=?", arrayOf(itemId)).use { it.moveToFirst() }

    fun togglePin(item: CollectionItem): Boolean {
        val db = writableDatabase
        return if (isPinned(item.id)) {
            db.delete("pinned_items", "item_id=?", arrayOf(item.id))
            false
        } else {
            db.insertWithOnConflict("pinned_items", null, ContentValues().apply {
                put("item_id", item.id)
                put("kind", item.kind.name)
                put("title", item.title)
                put("subtitle", item.subtitle)
                put("art_url", item.artUrl)
                put("pinned_at", System.currentTimeMillis())
            }, SQLiteDatabase.CONFLICT_REPLACE)
            true
        }
    }

    fun pinnedItems(): List<PinnedItem> {
        val out = mutableListOf<PinnedItem>()
        readableDatabase.rawQuery("SELECT item_id, kind, title, subtitle, art_url FROM pinned_items ORDER BY pinned_at DESC", null)
            .use { c ->
                while (c.moveToNext()) {
                    val kind = runCatching { CollectionKind.valueOf(c.getString(1)) }.getOrDefault(CollectionKind.PLAYLIST)
                    out.add(PinnedItem(c.getString(0), kind, c.getString(2), c.getString(3), c.getString(4)))
                }
            }
        return out
    }

    fun isFollowed(itemId: String): Boolean =
        readableDatabase.rawQuery("SELECT 1 FROM followed_items WHERE item_id=?", arrayOf(itemId)).use { it.moveToFirst() }

    fun toggleFollow(item: CollectionItem): Boolean {
        val db = writableDatabase
        return if (isFollowed(item.id)) {
            db.delete("followed_items", "item_id=?", arrayOf(item.id))
            false
        } else {
            db.insertWithOnConflict("followed_items", null, ContentValues().apply {
                put("item_id", item.id)
                put("kind", item.kind.name)
                put("title", item.title)
                put("subtitle", item.subtitle)
                put("art_url", item.artUrl)
                put("followed_at", System.currentTimeMillis())
            }, SQLiteDatabase.CONFLICT_REPLACE)
            true
        }
    }

    fun followedItems(): List<CollectionItem> {
        val out = mutableListOf<CollectionItem>()
        readableDatabase.rawQuery("SELECT item_id, kind, title, subtitle, art_url FROM followed_items ORDER BY followed_at DESC", null)
            .use { c ->
                while (c.moveToNext()) {
                    val kind = runCatching { CollectionKind.valueOf(c.getString(1)) }.getOrDefault(CollectionKind.ARTIST)
                    out.add(CollectionItem(c.getString(0), kind, c.getString(2), c.getString(3), c.getString(4)))
                }
            }
        return out
    }

    // ---- Saved Queue Sessions ----

    fun saveSession(name: String, tracks: List<Track>, currentIndex: Int): Long {
        val arr = JSONArray()
        tracks.forEach { arr.put(trackToJson(it)) }
        return writableDatabase.insert("saved_sessions", null, ContentValues().apply {
            put("name", name.trim().ifBlank { "Queue (${tracks.size})" })
            put("current_index", currentIndex.coerceAtLeast(0))
            put("tracks_json", arr.toString())
            put("saved_at", System.currentTimeMillis())
        })
    }

    fun savedSessions(): List<SavedSession> {
        val out = mutableListOf<SavedSession>()
        readableDatabase.rawQuery("SELECT id, name, current_index, tracks_json, saved_at FROM saved_sessions ORDER BY saved_at DESC", null)
            .use { c ->
                while (c.moveToNext()) {
                    val count = runCatching { JSONArray(c.getString(3)).length() }.getOrDefault(0)
                    out.add(SavedSession(c.getLong(0), c.getString(1), count, c.getInt(2), c.getLong(4)))
                }
            }
        return out
    }

    fun loadSessionTracks(id: Long): Pair<List<Track>, Int> {
        readableDatabase.rawQuery("SELECT current_index, tracks_json FROM saved_sessions WHERE id=?", arrayOf(id.toString()))
            .use { c ->
                if (!c.moveToFirst()) return emptyList<Track>() to 0
                val idx = c.getInt(0)
                val arr = runCatching { JSONArray(c.getString(1)) }.getOrDefault(JSONArray())
                val tracks = (0 until arr.length()).mapNotNull { jsonToTrack(arr.optJSONObject(it)) }
                return tracks to idx
            }
    }

    fun deleteSession(id: Long) {
        writableDatabase.delete("saved_sessions", "id=?", arrayOf(id.toString()))
    }

    // ---- Search History ----

    fun saveSearch(query: String) {
        val q = query.trim()
        if (q.isEmpty()) return
        writableDatabase.insertWithOnConflict("search_history", null, ContentValues().apply {
            put("query", q)
            put("searched_at", System.currentTimeMillis())
        }, SQLiteDatabase.CONFLICT_REPLACE)
        writableDatabase.execSQL("DELETE FROM search_history WHERE query NOT IN (SELECT query FROM search_history ORDER BY searched_at DESC LIMIT 20)")
        writeSyncSnapshot()
    }

    fun clearSearchHistory() {
        writableDatabase.delete("search_history", null, null)
        writeSyncSnapshot()
    }

    fun searchHistory(): List<String> {
        val out = mutableListOf<String>()
        readableDatabase.rawQuery("SELECT query FROM search_history ORDER BY searched_at DESC LIMIT 12", null)
            .use { c -> while (c.moveToNext()) out.add(c.getString(0)) }
        return out
    }

    // ---- Star Ratings (brimell/spicetify-star-ratings exact port) ----

    private data class HistEntry(val rating: Double, val timeMs: Long)

    private fun normalizeEntries(entries: List<HistEntry>): List<HistEntry> {
        if (entries.isEmpty()) return emptyList()
        val sorted = entries.sortedBy { it.timeMs }
        val out = mutableListOf<HistEntry>()
        for (e in sorted) {
            val r = (e.rating.coerceIn(0.0, 5.0) * 2.0).roundToInt() / 2.0
            val clean = HistEntry(r, e.timeMs)
            val prev = out.lastOrNull()
            if (prev == null) { out.add(clean); continue }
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
        db.rawQuery("SELECT rating, time_ms FROM rating_history WHERE video_id=? ORDER BY time_ms ASC", arrayOf(videoId))
            .use { c -> while (c.moveToNext()) list.add(HistEntry(c.getDouble(0), c.getLong(1))) }
        return list
    }

    private fun writeNormalizedHistory(db: SQLiteDatabase, videoId: String, entries: List<HistEntry>) {
        db.delete("rating_history", "video_id=?", arrayOf(videoId))
        for (e in entries) {
            db.insertWithOnConflict("rating_history", null, ContentValues().apply {
                put("video_id", videoId)
                put("rating", e.rating)
                put("time_ms", e.timeMs)
            }, SQLiteDatabase.CONFLICT_REPLACE)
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
            while (c.moveToNext()) byId.getOrPut(c.getString(0)) { mutableListOf() }.add(HistEntry(c.getDouble(1), c.getLong(2)))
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
            "SELECT $trackCols, r.rating, r.time_ms FROM rating_history r JOIN tracks t ON t.video_id = r.video_id",
            null,
        ).use { c ->
            while (c.moveToNext()) {
                val track = readTrack(c)
                tracksById[track.videoId] = track
                byId.getOrPut(track.videoId) { mutableListOf() }.add(HistEntry(c.getDouble(13), c.getLong(14)))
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
        val blocked = blockedIds()
        val pool = ratingFolderPlaylists()
            .filter { it.rating >= minRating }
            .flatMap { tier ->
                val weight = if (exponential) 2.0.pow(tier.rating) else (tier.rating + 0.5)
                tier.tracks.filter { it.videoId !in blocked }.map { it to weight }
            }.toMutableList()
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

    // ---- Sync JSON ----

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
        .put("source", t.source.key)
        .put("direct_uri", t.directUri.orEmpty())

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
            source = TrackSource.fromKey(obj.optString("source")),
            directUri = obj.optString("direct_uri").takeIf { it.isNotBlank() },
        )
    }

    fun exportRatingsJson(): JSONObject {
        val byId = mutableMapOf<String, MutableList<HistEntry>>()
        val tracksById = mutableMapOf<String, Track>()
        readableDatabase.rawQuery(
            "SELECT $trackCols, r.rating, r.time_ms FROM rating_history r JOIN tracks t ON t.video_id = r.video_id",
            null,
        ).use { c ->
            while (c.moveToNext()) {
                val t = readTrack(c)
                tracksById[t.videoId] = t
                byId.getOrPut(t.videoId) { mutableListOf() }.add(HistEntry(c.getDouble(13), c.getLong(14)))
            }
        }
        val tracksObj = JSONObject()
        for ((vid, entries) in byId) {
            val t = tracksById[vid] ?: continue
            val hist = JSONArray()
            normalizeEntries(entries).forEach { e -> hist.put(JSONObject().put("rating", e.rating).put("time_ms", e.timeMs)) }
            tracksObj.put(vid, JSONObject()
                .put("id", vid)
                .put("title", t.title)
                .put("artist", t.artist)
                .put("album", t.album.orEmpty())
                .put("art_url", t.artUrl.orEmpty())
                .put("duration_s", (t.durationSec ?: 0L).toDouble())
                .put("history", hist))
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
        readableDatabase.rawQuery("SELECT $trackCols, l.liked_at FROM likes l JOIN tracks t ON t.video_id = l.video_id ORDER BY l.liked_at DESC", null)
            .use { c -> while (c.moveToNext()) { val t = readTrack(c); likesArr.put(JSONObject().put("video_id", t.videoId).put("liked_at", c.getLong(13)).put("track", trackToJson(t))) } }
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
        readableDatabase.rawQuery("SELECT $trackCols, h.played_at FROM history h JOIN tracks t ON t.video_id = h.video_id ORDER BY h.played_at DESC LIMIT 500", null)
            .use { c -> while (c.moveToNext()) { val t = readTrack(c); histArr.put(JSONObject().put("video_id", t.videoId).put("played_at", c.getLong(13)).put("track", trackToJson(t))) } }
        root.put("history", histArr)

        val searchArr = JSONArray()
        readableDatabase.rawQuery("SELECT query, searched_at FROM search_history ORDER BY searched_at DESC LIMIT 30", null)
            .use { c -> while (c.moveToNext()) searchArr.put(JSONObject().put("query", c.getString(0)).put("searched_at", c.getLong(1))) }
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
                if (t > 0 && seen.add(t to r)) { existing.add(HistEntry(r, t)); changed = true }
            }
            if (changed) { writeNormalizedHistory(db, vid, normalizeEntries(existing)); merged++ }
        }
        return merged
    }

    fun importFullSyncJson(root: JSONObject): Int {
        val db = writableDatabase
        var changes = 0
        root.optJSONObject("ratings")?.let { changes += mergeRemoteRatingsJson(it) }

        val likesArr = root.optJSONArray("likes") ?: JSONArray()
        val existingLikes = likedIds()
        for (i in 0 until likesArr.length()) {
            val item = likesArr.optJSONObject(i) ?: continue
            val track = jsonToTrack(item.optJSONObject("track")) ?: continue
            upsertTrack(db, track)
            if (track.videoId !in existingLikes) {
                db.insertWithOnConflict("likes", null, ContentValues().apply {
                    put("video_id", track.videoId)
                    put("liked_at", item.optLong("liked_at", System.currentTimeMillis()))
                }, SQLiteDatabase.CONFLICT_IGNORE)
                changes++
            }
        }

        val plArr = root.optJSONArray("playlists") ?: JSONArray()
        val existingPlaylists = playlists().associateBy { it.name.trim().lowercase() }.toMutableMap()
        for (i in 0 until plArr.length()) {
            val plObj = plArr.optJSONObject(i) ?: continue
            val name = plObj.optString("name").trim()
            if (name.isEmpty()) continue
            val key = name.lowercase()
            var plId = existingPlaylists[key]?.id
            if (plId == null) {
                plId = db.insert("playlists", null, ContentValues().apply {
                    put("name", name)
                    put("created_at", plObj.optLong("created_at", System.currentTimeMillis()))
                })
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
                db.insertWithOnConflict("playlist_tracks", null, ContentValues().apply {
                    put("playlist_id", plId)
                    put("video_id", track.videoId)
                    put("position", pos++)
                }, SQLiteDatabase.CONFLICT_IGNORE)
                existingIds.add(track.videoId)
                changes++
            }
        }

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
            db.insert("history", null, ContentValues().apply {
                put("video_id", track.videoId)
                put("played_at", playedAt)
            })
            changes++
        }

        val existingQueries = searchHistory().map { it.lowercase() }.toMutableSet()
        val searchArr = root.optJSONArray("search_history") ?: JSONArray()
        for (i in 0 until searchArr.length()) {
            val item = searchArr.optJSONObject(i) ?: continue
            val q = item.optString("query").trim()
            if (q.isEmpty() || q.lowercase() in existingQueries) continue
            db.insertWithOnConflict("search_history", null, ContentValues().apply {
                put("query", q)
                put("searched_at", item.optLong("searched_at", System.currentTimeMillis()))
            }, SQLiteDatabase.CONFLICT_IGNORE)
            existingQueries.add(q.lowercase())
            changes++
        }
        return changes
    }

    fun writeSyncSnapshot() {
        if (!writingSnapshot.compareAndSet(false, true)) return
        try {
            snapshotTmpFile.writeText(exportFullSyncJson().toString(), Charsets.UTF_8)
            snapshotTmpFile.renameTo(snapshotFile)
        } catch (_: Exception) {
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
            val changed = importFullSyncJson(JSONObject(raw))
            lastSyncAtMs = System.currentTimeMillis()
            lastSyncSummary = if (changed > 0) "Synced $changed new item(s) from Linux Mint" else "Up to date with Linux Mint"
            writeSyncSnapshot()
            true to changed
        } catch (_: Exception) {
            false to 0
        }
    }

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
