package com.sung.player.store

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.sung.player.model.LocalPlaylist
import com.sung.player.model.TopTrackStat
import com.sung.player.model.Track

/**
 * Local SQLite library mirroring Sung's `sung-store` crate:
 * likes, custom playlists, listening history, play statistics, search history, and settings.
 */
class SungLibraryStore(context: Context) : SQLiteOpenHelper(context, "sung_library.db", null, 1) {

    private val prefs = context.getSharedPreferences("sung_settings", Context.MODE_PRIVATE)

    var audioSaver: Boolean
        get() = prefs.getBoolean("audio_saver", false)
        set(value) = prefs.edit().putBoolean("audio_saver", value).apply()

    var loudnessNormalize: Boolean
        get() = prefs.getBoolean("loudness_normalize", true)
        set(value) = prefs.edit().putBoolean("loudness_normalize", value).apply()

    var autoRadio: Boolean
        get() = prefs.getBoolean("auto_radio", true)
        set(value) = prefs.edit().putBoolean("auto_radio", value).apply()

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
        db.execSQL(
            """
            CREATE TABLE likes (
                video_id TEXT PRIMARY KEY,
                liked_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id TEXT NOT NULL,
                played_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE playlist_tracks (
                playlist_id INTEGER NOT NULL,
                video_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                PRIMARY KEY (playlist_id, video_id)
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE search_history (
                query TEXT PRIMARY KEY,
                searched_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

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

    fun isLiked(videoId: String): Boolean {
        readableDatabase.rawQuery("SELECT 1 FROM likes WHERE video_id=?", arrayOf(videoId)).use {
            return it.moveToFirst()
        }
    }

    fun toggleLike(track: Track): Boolean {
        val db = writableDatabase
        upsertTrack(db, track)
        return if (isLiked(track.videoId)) {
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

    fun recordPlay(track: Track) {
        val db = writableDatabase
        upsertTrack(db, track)
        val cv = ContentValues().apply {
            put("video_id", track.videoId)
            put("played_at", System.currentTimeMillis())
        }
        db.insert("history", null, cv)
        // Bound history rows so DB stays compact
        db.execSQL(
            "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY played_at DESC LIMIT 2000)"
        )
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
            while (c.moveToNext()) {
                out.add(TopTrackStat(readTrack(c), c.getInt(9), c.getLong(10)))
            }
        }
        return out
    }

    fun totalPlays(): Int {
        readableDatabase.rawQuery("SELECT COUNT(*) FROM history", null).use {
            return if (it.moveToFirst()) it.getInt(0) else 0
        }
    }

    fun createPlaylist(name: String): Long {
        val trimmed = name.trim()
        require(trimmed.isNotEmpty()) { "Playlist name cannot be empty" }
        val cv = ContentValues().apply {
            put("name", trimmed)
            put("created_at", System.currentTimeMillis())
        }
        return writableDatabase.insert("playlists", null, cv)
    }

    fun deletePlaylist(id: Long) {
        val db = writableDatabase
        db.delete("playlist_tracks", "playlist_id=?", arrayOf(id.toString()))
        db.delete("playlists", "id=?", arrayOf(id.toString()))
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
    }

    fun removeTrackFromPlaylist(playlistId: Long, videoId: String) {
        writableDatabase.delete(
            "playlist_tracks",
            "playlist_id=? AND video_id=?",
            arrayOf(playlistId.toString(), videoId),
        )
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
            while (c.moveToNext()) {
                out.add(LocalPlaylist(c.getLong(0), c.getString(1), c.getInt(2), c.getString(3)))
            }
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

    fun saveSearch(query: String) {
        val q = query.trim()
        if (q.isEmpty()) return
        val cv = ContentValues().apply {
            put("query", q)
            put("searched_at", System.currentTimeMillis())
        }
        writableDatabase.insertWithOnConflict("search_history", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
        writableDatabase.execSQL(
            "DELETE FROM search_history WHERE query NOT IN (SELECT query FROM search_history ORDER BY searched_at DESC LIMIT 20)"
        )
    }

    fun searchHistory(): List<String> {
        val out = mutableListOf<String>()
        readableDatabase.rawQuery(
            "SELECT query FROM search_history ORDER BY searched_at DESC LIMIT 12",
            null,
        ).use { c ->
            while (c.moveToNext()) out.add(c.getString(0))
        }
        return out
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
}
