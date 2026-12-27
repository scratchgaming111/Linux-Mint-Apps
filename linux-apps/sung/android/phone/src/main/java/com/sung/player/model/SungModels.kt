package com.sung.player.model

/**
 * Shared data models ported from Sung's `sung-model` crate.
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

enum class RepeatMode { OFF, ALL, ONE }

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
    val watchSynced: Boolean = false,
    val watchNodeCount: Int = 0,
)
