package com.sung.player.data

enum class SourceMode(val label: String) {
    AUTO("AUTO"),
    PHONE("PHONE"),
    LINUX_MINT("MINT"),
}

data class WatchNowPlaying(
    val title: String = "",
    val artist: String = "",
    val album: String = "",
    val isPlaying: Boolean = false,
    val positionMs: Long = 0L,
    val durationMs: Long = 0L,
    val source: String = "none", // "android", "linux_mint", "none"
    val updatedAt: Long = 0L,
    val artBytes: ByteArray? = null,
) {
    val hasTrack: Boolean get() = title.isNotBlank()

    val sourceBadge: String
        get() = when (source) {
            "android" -> "PHONE"
            "linux_mint" -> "MINT"
            else -> "IDLE"
        }

    val progress: Float
        get() = if (durationMs > 0) (positionMs.toFloat() / durationMs.toFloat()).coerceIn(0f, 1f) else 0f

    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is WatchNowPlaying) return false
        return title == other.title &&
            artist == other.artist &&
            album == other.album &&
            isPlaying == other.isPlaying &&
            positionMs == other.positionMs &&
            durationMs == other.durationMs &&
            source == other.source &&
            updatedAt == other.updatedAt &&
            (artBytes?.contentEquals(other.artBytes) ?: (other.artBytes == null))
    }

    override fun hashCode(): Int =
        listOf(title, artist, album, isPlaying, positionMs, durationMs, source, updatedAt).hashCode()
}
