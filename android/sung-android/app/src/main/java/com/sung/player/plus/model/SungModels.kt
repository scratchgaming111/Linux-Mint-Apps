package com.sung.player.plus.model

/**
 * Shared data models for Sung+ Android (ported & upgraded from Sung's `sung-model`).
 */
data class Track(
    val videoId: String,
    val title: String,
    val artist: String,
    val artistId: String? = null,
    val album: String? = null,
    val albumId: String? = null,
    val durationSec: Long? = null,
    val artUrl: String? = null,
    val isVideo: Boolean = false,
) {
    val durationLabel: String
        get() {
            val sec = durationSec ?: return ""
            val h = sec / 3600
            val m = (sec % 3600) / 60
            val s = sec % 60
            return if (h > 0) "%d:%02d:%02d".format(h, m, s) else "%d:%02d".format(m, s)
        }

    val subtitle: String
        get() = listOfNotNull(
            artist.takeIf { it.isNotBlank() },
            album?.takeIf { it.isNotBlank() },
        ).joinToString(" • ")

    val shareUrl: String
        get() = "https://music.youtube.com/watch?v=$videoId"
}

enum class CollectionKind(val label: String) {
    ALBUM("Album"),
    PLAYLIST("Playlist"),
    ARTIST("Artist"),
    LOCAL_PLAYLIST("Playlist"),
}

data class CollectionItem(
    val id: String,
    val kind: CollectionKind,
    val title: String,
    val subtitle: String,
    val artUrl: String? = null,
)

data class Shelf(
    val title: String,
    val tracks: List<Track> = emptyList(),
    val collections: List<CollectionItem> = emptyList(),
)

enum class SearchFilter(val label: String, val params: String?) {
    ALL("All", null),
    SONGS("Songs", "EgWKAQIIAWoMEA4QChADEAQQCRAF"),
    ALBUMS("Albums", "EgWKAQIYAWoMEA4QChADEAQQCRAF"),
    ARTISTS("Artists", "EgWKAQIgAWoMEA4QChADEAQQCRAF"),
    PLAYLISTS("Playlists", "Eg-KAQwIABAAGAAgACgBMABqChAEEAMQCRAFEAo%3D"),
    VIDEOS("Videos", "EgWKAQIQAWoMEA4QChADEAQQCRAF"),
}

data class SearchResult(
    val tracks: List<Track> = emptyList(),
    val collections: List<CollectionItem> = emptyList(),
)

data class CollectionDetail(
    val item: CollectionItem,
    val tracks: List<Track> = emptyList(),
    val description: String? = null,
)

data class LyricLine(
    val startMs: Long?,
    val endMs: Long?,
    val text: String,
)

data class Lyrics(
    val lines: List<LyricLine>,
    val synced: Boolean,
    val source: String,
)

data class StreamInfo(
    val url: String,
    val mimeType: String,
    val headers: Map<String, String>,
    val durationSec: Long?,
    val loudnessLufs: Float?,
    val bitrateBps: Long,
    val clientUsed: String = "VISIONOS",
)

data class LocalPlaylist(
    val id: Long,
    val name: String,
    val trackCount: Int,
    val artUrl: String? = null,
)

data class TopTrackStat(
    val track: Track,
    val playCount: Int,
    val lastPlayedMs: Long,
)

data class RatingResult(
    val videoId: String,
    val canonical: Double?,
    val historyCount: Int,
    val removed: Boolean,
)

data class RatingTierPlaylist(
    val rating: Double,
    val label: String,
    val tracks: List<Track>,
)

data class RatedTrackInfo(
    val track: Track,
    val rating: Double,
    val historyCount: Int,
    val lastRatedMs: Long,
)

enum class RepeatMode { OFF, ALL, ONE }

enum class SleepTimerOption(val label: String, val minutes: Int?) {
    OFF("Off", null),
    MIN_15("15m", 15),
    MIN_30("30m", 30),
    MIN_45("45m", 45),
    MIN_60("60m", 60),
    END_OF_TRACK("End of song", -1),
}

enum class DiscordMode(val key: String, val label: String) {
    RELAY("relay", "PC Relay"),
    GATEWAY("gateway", "Direct Gateway"),
    BOTH("both", "Both");

    companion object {
        fun fromKey(key: String?): DiscordMode =
            entries.firstOrNull { it.key == key?.lowercase() } ?: RELAY
    }
}

enum class DiscordDisplayStyle(val key: String, val label: String, val apiValue: Int) {
    APP("app", "App", 0),
    ARTIST("artist", "Artist", 1),
    TITLE("title", "Title", 2);

    companion object {
        fun fromKey(key: String?): DiscordDisplayStyle =
            entries.firstOrNull { it.key == key?.lowercase() } ?: APP
    }
}

data class DiscordSettings(
    val enabled: Boolean = false,
    val mode: DiscordMode = DiscordMode.RELAY,
    val relayUrl: String = "",
    val applicationId: String = "",
    val gatewayToken: String = "",
    val displayStyle: DiscordDisplayStyle = DiscordDisplayStyle.APP,
    val showTimestamps: Boolean = true,
    val showWhenPaused: Boolean = false,
    val showArtwork: Boolean = true,
)

enum class DiscordStateKind { OFF, CONNECTING, CONNECTED, ERROR }

data class DiscordStatus(
    val state: DiscordStateKind = DiscordStateKind.OFF,
    val message: String = "Disabled",
    val relayOk: Boolean = false,
    val gatewayOk: Boolean = false,
    val lastTrack: String = "",
    val updatedAtMs: Long = 0L,
)

data class PlaybackSnapshot(
    val current: Track? = null,
    val queue: List<Track> = emptyList(),
    val currentIndex: Int = -1,
    val isPlaying: Boolean = false,
    val isBuffering: Boolean = false,
    val positionMs: Long = 0L,
    val durationMs: Long = 0L,
    val shuffle: Boolean = false,
    val repeatMode: RepeatMode = RepeatMode.OFF,
    val error: String? = null,
    val streamInfo: StreamInfo? = null,
    val sleepTimerOption: SleepTimerOption = SleepTimerOption.OFF,
    val sleepRemainingMs: Long? = null,
    val discordStatus: DiscordStatus = DiscordStatus(),
)
