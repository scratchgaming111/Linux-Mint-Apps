package com.sung.player.plus.model

/**
 * Unified data models for Sung+ Pixel 10 (Android 17 / API 37).
 * Ports models from Sung desktop (`sung-model`), `0001-inline-five-stars`,
 * and `0002-spotdl-integration`.
 */

enum class TrackSource(val key: String, val badge: String) {
    YOUTUBE("youtube", "YTM"),
    LOCAL("local", "Local"),
    OFFLINE("offline", "Offline"),
    SUBSONIC("subsonic", "Subsonic"),
    JELLYFIN("jellyfin", "Jellyfin");

    companion object {
        fun fromKey(key: String?): TrackSource =
            entries.firstOrNull { it.key == key?.lowercase() } ?: YOUTUBE
    }
}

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
    val source: TrackSource = TrackSource.YOUTUBE,
    val directUri: String? = null,
    val folderPath: String? = null,
    val genre: String? = null,
    val year: Int? = null,
    val explicit: Boolean = false,
    val serverId: String? = null,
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
        get() = when (source) {
            TrackSource.YOUTUBE -> "https://music.youtube.com/watch?v=$videoId"
            else -> "$title — $artist"
        }
}

enum class CollectionKind(val label: String) {
    ALBUM("Album"),
    PLAYLIST("Playlist"),
    ARTIST("Artist"),
    LOCAL_PLAYLIST("Playlist"),
    PODCAST("Podcast"),
    SMART_PLAYLIST("Smart Playlist"),
    FOLDER("Folder"),
    SERVER_ALBUM("Server Album"),
    SERVER_PLAYLIST("Server Playlist"),
}

data class CollectionItem(
    val id: String,
    val kind: CollectionKind,
    val title: String,
    val subtitle: String,
    val artUrl: String? = null,
    val params: String? = null,
    val serverId: String? = null,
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
    PODCASTS("Podcasts", "EgWKAQJQAWoQEAMQBBAJEAoQBRAREBAQFQ%3D%3D"),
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
    val subCollections: List<CollectionItem> = emptyList(),
)

data class CountryOption(val code: String, val name: String)

data class MoodTile(
    val title: String,
    val browseId: String,
    val params: String,
    val colorHex: Long,
)

data class DiscoverData(
    val newReleases: List<CollectionItem> = emptyList(),
    val charts: List<Shelf> = emptyList(),
    val moods: List<MoodTile> = emptyList(),
    val podcasts: List<CollectionItem> = emptyList(),
    val countryCode: String = "US",
)

data class LyricLine(
    val startMs: Long?,
    val endMs: Long?,
    val text: String,
    val romanized: String? = null,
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

data class PlaylistFolder(
    val id: Long,
    val name: String,
    val playlistCount: Int = 0,
)

data class LocalPlaylist(
    val id: Long,
    val name: String,
    val trackCount: Int,
    val artUrl: String? = null,
    val folderId: Long? = null,
)

enum class SmartSort(val key: String, val label: String) {
    RECENT("recent", "Recently Played"),
    TOP_PLAYED("plays", "Most Played"),
    HIGHEST_RATED("rated", "Highest Rated"),
    TITLE("title", "Title A–Z"),
    RANDOM("random", "Shuffle");

    companion object {
        fun fromKey(k: String?): SmartSort = entries.firstOrNull { it.key == k } ?: HIGHEST_RATED
    }
}

data class SmartPlaylist(
    val id: Long,
    val name: String,
    val minRating: Double? = null,
    val maxRating: Double? = null,
    val likedOnly: Boolean = false,
    val minPlays: Int = 0,
    val sourceFilter: TrackSource? = null,
    val limitCount: Int = 50,
    val sortBy: SmartSort = SmartSort.HIGHEST_RATED,
)

data class SavedSession(
    val id: Long,
    val name: String,
    val trackCount: Int,
    val currentIndex: Int,
    val savedAtMs: Long,
)

data class PinnedItem(
    val itemId: String,
    val kind: CollectionKind,
    val title: String,
    val subtitle: String,
    val artUrl: String?,
)

data class TopTrackStat(
    val track: Track,
    val playCount: Int,
    val lastPlayedMs: Long,
)

data class TopArtistStat(
    val artist: String,
    val playCount: Int,
    val trackCount: Int,
    val artUrl: String?,
)

data class ListeningSummary(
    val totalPlays: Int,
    val uniqueTracks: Int,
    val totalDurationSec: Long,
    val likedCount: Int,
    val ratedCount: Int,
    val ratingDistribution: Map<Int, Int>,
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

// ---- Stages, Visuals & Theme (ported from sung-app/src/stage & sung-theme) ----

enum class StageStyle(val key: String, val label: String) {
    COVER("cover", "Cover"),
    RECORDS("records", "Records"),
    HORIZON("horizon", "Horizon"),
    WORDS("words", "Words"),
    VISUALIZER("visualizer", "Visualizer");

    companion object {
        fun fromKey(k: String?): StageStyle = entries.firstOrNull { it.key == k } ?: COVER
    }
}

enum class SeasonEffect(val key: String, val label: String) {
    OFF("off", "Off"),
    SNOW("snow", "Snow"),
    PETALS("petals", "Petals"),
    LEAVES("leaves", "Leaves"),
    FIREFLIES("fireflies", "Fireflies");

    companion object {
        fun fromKey(k: String?): SeasonEffect = entries.firstOrNull { it.key == k } ?: OFF
    }
}

enum class ThemePreset(val key: String, val label: String) {
    TOKYO_NIGHT("tokyo", "TokyoNight"),
    AMOLED("amoled", "AMOLED Black"),
    SLATE("slate", "Midnight Slate");

    companion object {
        fun fromKey(k: String?): ThemePreset = entries.firstOrNull { it.key == k } ?: TOKYO_NIGHT
    }
}

enum class AccentPreset(val key: String, val label: String, val hex: Long) {
    SAPPHIRE("sapphire", "Sapphire", 0xFF7AA2F7),
    CYAN("cyan", "Cyan", 0xFF7DCFFF),
    EMERALD("emerald", "Emerald", 0xFF4ADE80),
    VIOLET("violet", "Violet", 0xFFBB9AF7),
    ROSE("rose", "Rose", 0xFFF7768E),
    AMBER("amber", "Amber", 0xFFE0AF68),
    COVER("cover", "Cover Art", 0xFF7AA2F7);

    companion object {
        fun fromKey(k: String?): AccentPreset = entries.firstOrNull { it.key == k } ?: SAPPHIRE
    }
}

data class AppearanceSettings(
    val themePreset: ThemePreset = ThemePreset.TOKYO_NIGHT,
    val accentPreset: AccentPreset = AccentPreset.SAPPHIRE,
    val stageStyle: StageStyle = StageStyle.COVER,
    val seasonEffect: SeasonEffect = SeasonEffect.OFF,
    val dynamicBackdrop: Boolean = true,
    val backdropIntensity: Float = 0.45f,
    val compactRows: Boolean = false,
    val showRomanization: Boolean = true,
    val starsInBar: Boolean = true,
    val starsInRows: Boolean = false,
)

// ---- Sound / DSP Engine (ported from sung-audio) ----

enum class EqualizerPreset(val key: String, val label: String, val bandsDb: List<Int>) {
    FLAT("flat", "Flat", listOf(0, 0, 0, 0, 0)),
    BASS_BOOST("bass", "Bass Boost", listOf(6, 4, 0, -1, 1)),
    VOCAL("vocal", "Vocal", listOf(-2, 0, 4, 3, 1)),
    ROCK("rock", "Rock", listOf(4, 2, -1, 2, 4)),
    ELECTRONIC("electronic", "Electronic", listOf(5, 3, 0, 2, 5)),
    LATE_NIGHT("night", "Late Night", listOf(3, 1, 2, 0, -2)),
    CUSTOM("custom", "Custom", listOf(0, 0, 0, 0, 0));

    companion object {
        fun fromKey(k: String?): EqualizerPreset = entries.firstOrNull { it.key == k } ?: FLAT
    }
}

data class AudioEffectsSettings(
    val speed: Float = 1.0f,
    val pitch: Float = 1.0f,
    val eqEnabled: Boolean = false,
    val eqPreset: EqualizerPreset = EqualizerPreset.FLAT,
    val eqBandsDb: List<Int> = listOf(0, 0, 0, 0, 0),
    val bassBoost: Int = 0, // 0..1000
    val virtualizer: Int = 0, // 0..1000
    val crossfadeSec: Int = 0, // 0..12
    val loudnessNormalize: Boolean = true,
    val audioSaver: Boolean = false,
    val keepPlayedOffline: Boolean = false,
    val offlineLimitMb: Int = 1024,
)

// ---- Music Servers (Subsonic / Navidrome & Jellyfin) ----

enum class ServerType(val key: String, val label: String) {
    SUBSONIC("subsonic", "Subsonic / Navidrome"),
    JELLYFIN("jellyfin", "Jellyfin");

    companion object {
        fun fromKey(k: String?): ServerType = entries.firstOrNull { it.key == k } ?: SUBSONIC
    }
}

data class MusicServerConfig(
    val id: String,
    val name: String,
    val type: ServerType,
    val url: String,
    val username: String,
    val passwordOrToken: String,
    val enabled: Boolean = true,
)

// ---- SpotDL Integration (ported from 0002-spotdl-integration.patch) ----

enum class SpotdlFormat(val key: String, val label: String, val ext: String) {
    M4A("m4a", "M4A / AAC", "m4a"),
    OPUS("opus", "Opus", "opus"),
    MP3("mp3", "MP3 (PC Relay)", "mp3");

    companion object {
        fun fromKey(k: String?): SpotdlFormat = entries.firstOrNull { it.key == k } ?: M4A
    }
}

enum class SpotdlPreset(val key: String, val label: String) {
    HIGH("high", "Best Quality"),
    BALANCED("balanced", "Balanced"),
    SAVER("saver", "Data Saver");

    companion object {
        fun fromKey(k: String?): SpotdlPreset = entries.firstOrNull { it.key == k } ?: HIGH
    }
}

enum class SpotdlMode(val key: String, val label: String) {
    ON_DEVICE("device", "On Pixel 10"),
    PC_RELAY("relay", "PC spotDL Relay");

    companion object {
        fun fromKey(k: String?): SpotdlMode = entries.firstOrNull { it.key == k } ?: ON_DEVICE
    }
}

enum class SpotdlJobState(val label: String) {
    QUEUED("Queued"),
    RESOLVING("Matching"),
    DOWNLOADING("Downloading"),
    DONE("Saved Offline"),
    FAILED("Failed"),
    CANCELLED("Cancelled"),
}

data class SpotdlJob(
    val id: String,
    val sourceUrl: String,
    val title: String,
    val artist: String = "",
    val album: String? = null,
    val artUrl: String? = null,
    val matchedVideoId: String? = null,
    val state: SpotdlJobState = SpotdlJobState.QUEUED,
    val progress: Float = 0f,
    val message: String = "",
    val savedPath: String? = null,
)

data class SpotdlSettings(
    val mode: SpotdlMode = SpotdlMode.ON_DEVICE,
    val format: SpotdlFormat = SpotdlFormat.M4A,
    val preset: SpotdlPreset = SpotdlPreset.HIGH,
    val saveLyrics: Boolean = true,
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
    val stopAtTimeLabel: String? = null,
    val audioEffects: AudioEffectsSettings = AudioEffectsSettings(),
    val visualizerBands: List<Float> = List(24) { 0.08f },
)
