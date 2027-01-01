package com.sung.player.plus.catalog

import android.content.ContentUris
import android.content.Context
import android.net.Uri
import android.provider.MediaStore
import com.sung.player.plus.model.Track
import com.sung.player.plus.model.TrackSource
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Scans Pixel 10 local audio files via Android MediaStore.
 * Ported from Sung's `sung-files` crate.
 */
object LocalMediaScanner {
    suspend fun scanAudio(context: Context): List<Track> = withContext(Dispatchers.IO) {
        val out = mutableListOf<Track>()
        val uri = MediaStore.Audio.Media.EXTERNAL_CONTENT_URI
        val projection = arrayOf(
            MediaStore.Audio.Media._ID,
            MediaStore.Audio.Media.TITLE,
            MediaStore.Audio.Media.ARTIST,
            MediaStore.Audio.Media.ALBUM,
            MediaStore.Audio.Media.ALBUM_ID,
            MediaStore.Audio.Media.DURATION,
            MediaStore.Audio.Media.DATA,
            MediaStore.Audio.Media.YEAR,
        )
        val selection = "${MediaStore.Audio.Media.IS_MUSIC} != 0"
        val sort = "${MediaStore.Audio.Media.TITLE} COLLATE NOCASE ASC"

        runCatching {
            context.contentResolver.query(uri, projection, selection, null, sort)?.use { c ->
                val idIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media._ID)
                val titleIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media.TITLE)
                val artistIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media.ARTIST)
                val albumIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media.ALBUM)
                val albumIdIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media.ALBUM_ID)
                val durIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media.DURATION)
                val dataIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media.DATA)
                val yearIdx = c.getColumnIndexOrThrow(MediaStore.Audio.Media.YEAR)

                while (c.moveToNext()) {
                    val id = c.getLong(idIdx)
                    val title = c.getString(titleIdx).orEmpty().ifBlank { "Untitled" }
                    val artist = c.getString(artistIdx).orEmpty().let { if (it == "<unknown>") "Unknown Artist" else it }
                    val album = c.getString(albumIdx)?.takeIf { it.isNotBlank() && it != "<unknown>" }
                    val albumId = c.getLong(albumIdIdx)
                    val durMs = c.getLong(durIdx)
                    val path = c.getString(dataIdx)
                    val folder = path?.let { File(it).parentFile?.name }
                    val year = c.getInt(yearIdx).takeIf { it > 0 }
                    val contentUri = ContentUris.withAppendedId(uri, id).toString()
                    val artUri = ContentUris.withAppendedId(
                        Uri.parse("content://media/external/audio/albumart"),
                        albumId,
                    ).toString()

                    out.add(
                        Track(
                            videoId = "local:$id",
                            title = title,
                            artist = artist,
                            album = album,
                            durationSec = if (durMs > 0) durMs / 1000L else null,
                            artUrl = artUri,
                            source = TrackSource.LOCAL,
                            directUri = contentUri,
                            folderPath = folder ?: path,
                            year = year,
                        )
                    )
                }
            }
        }
        out
    }

    /** Looks for a matching `.lrc` sidecar file next to a local audio file. */
    fun findSidecarLrc(track: Track): String? {
        if (track.source != TrackSource.LOCAL) return null
        val folder = track.folderPath ?: return null
        val base = File(folder)
        val candidates = listOf(
            File(base, "${track.title}.lrc"),
            File(base, "${track.artist} - ${track.title}.lrc"),
        )
        return candidates.firstOrNull { it.isFile && it.canRead() }
            ?.let { runCatching { it.readText(Charsets.UTF_8) }.getOrNull() }
    }
}
