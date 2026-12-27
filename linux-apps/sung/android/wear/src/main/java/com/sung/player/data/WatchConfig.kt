package com.sung.player.data

import android.content.Context
import com.sung.player.BuildConfig

class WatchConfig(context: Context) {
    private val prefs = context.getSharedPreferences("sung_watch_prefs", Context.MODE_PRIVATE)

    var sourceMode: SourceMode
        get() = runCatching { SourceMode.valueOf(prefs.getString("source_mode", "AUTO") ?: "AUTO") }
            .getOrDefault(SourceMode.AUTO)
        set(value) = prefs.edit().putString("source_mode", value.name).apply()

    var mintBaseUrl: String
        get() = prefs.getString("mint_url", BuildConfig.DEFAULT_MINT_URL)
            ?.trim()?.trimEnd('/')?.takeIf { it.isNotEmpty() } ?: BuildConfig.DEFAULT_MINT_URL
        set(value) = prefs.edit().putString("mint_url", value.trim().trimEnd('/')).apply()

    fun saveLast(state: WatchNowPlaying) {
        prefs.edit()
            .putString("last_title", state.title)
            .putString("last_artist", state.artist)
            .putString("last_album", state.album)
            .putBoolean("last_playing", state.isPlaying)
            .putLong("last_pos", state.positionMs)
            .putLong("last_dur", state.durationMs)
            .putString("last_source", state.source)
            .putLong("last_updated", state.updatedAt)
            .apply()
    }

    fun loadLast(): WatchNowPlaying = WatchNowPlaying(
        title = prefs.getString("last_title", "").orEmpty(),
        artist = prefs.getString("last_artist", "").orEmpty(),
        album = prefs.getString("last_album", "").orEmpty(),
        isPlaying = prefs.getBoolean("last_playing", false),
        positionMs = prefs.getLong("last_pos", 0L),
        durationMs = prefs.getLong("last_dur", 0L),
        source = prefs.getString("last_source", "none").orEmpty(),
        updatedAt = prefs.getLong("last_updated", 0L),
    )
}
