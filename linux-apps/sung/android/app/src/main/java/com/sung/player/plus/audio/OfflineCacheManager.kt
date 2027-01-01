package com.sung.player.plus.audio

import android.content.Context
import com.sung.player.plus.catalog.SungPlayerResolver
import com.sung.player.plus.model.Track
import com.sung.player.plus.model.TrackSource
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.TimeUnit

/**
 * Offline audio storage manager for Sung+ Pixel 10.
 * Handles both explicit downloads (Save Offline / SpotDL) and automatic played-track caching.
 */
object OfflineCacheManager {
    private const val DIR_NAME = "offline_music"
    private const val INDEX_FILE = "index.json"

    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .followRedirects(true)
        .build()

    private fun dir(context: Context): File = File(context.filesDir, DIR_NAME).apply { mkdirs() }
    private fun indexFile(context: Context): File = File(dir(context), INDEX_FILE)

    private fun safeId(videoId: String): String =
        videoId.replace(Regex("[^A-Za-z0-9_-]"), "_").take(80)

    fun localFileFor(context: Context, videoId: String): File? {
        val d = dir(context)
        val prefix = safeId(videoId)
        return d.listFiles()?.firstOrNull {
            it.isFile && it.name.startsWith("$prefix.") && !it.name.endsWith(".tmp") && it.length() > 10_000L
        }
    }

    fun isCached(context: Context, videoId: String): Boolean = localFileFor(context, videoId) != null

    fun totalSizeBytes(context: Context): Long =
        dir(context).listFiles()?.filter { it.isFile && it.name != INDEX_FILE }?.sumOf { it.length() } ?: 0L

    fun formatSizeMb(bytes: Long): String = "%.1f MB".format(bytes / (1024.0 * 1024.0))

    fun listOfflineTracks(context: Context): List<Track> {
        val index = loadIndex(context)
        val out = mutableListOf<Track>()
        val keys = index.keys()
        while (keys.hasNext()) {
            val vid = keys.next()
            val file = localFileFor(context, vid) ?: continue
            val o = index.optJSONObject(vid) ?: continue
            out.add(
                Track(
                    videoId = vid,
                    title = o.optString("title", vid),
                    artist = o.optString("artist"),
                    album = o.optString("album").takeIf { it.isNotBlank() },
                    durationSec = o.optLong("duration_sec").takeIf { it > 0 },
                    artUrl = o.optString("art_url").takeIf { it.startsWith("http") },
                    source = TrackSource.OFFLINE,
                    directUri = file.toURI().toString(),
                    folderPath = file.absolutePath,
                )
            )
        }
        return out.sortedByDescending { File(it.folderPath.orEmpty()).lastModified() }
    }

    suspend fun downloadTrack(
        context: Context,
        track: Track,
        preferredExt: String = "m4a",
        saver: Boolean = false,
        onProgress: ((Float) -> Unit)? = null,
    ): Result<File> = withContext(Dispatchers.IO) {
        runCatching {
            val stream = if (!track.directUri.isNullOrBlank() && track.source in listOf(TrackSource.SUBSONIC, TrackSource.JELLYFIN)) {
                null
            } else {
                SungPlayerResolver.resolve(track.videoId, saver = saver)
            }
            val url = stream?.url ?: track.directUri ?: error("No stream URL")
            val headers = stream?.headers ?: emptyMap()
            val ext = when {
                stream?.mimeType?.contains("opus") == true || preferredExt == "opus" -> "webm"
                else -> "m4a"
            }

            val reqBuilder = Request.Builder().url(url)
            headers.forEach { (k, v) -> reqBuilder.header(k, v) }
            val outFile = File(dir(context), "${safeId(track.videoId)}.$ext")
            val tmpFile = File(dir(context), "${safeId(track.videoId)}.$ext.tmp")

            http.newCall(reqBuilder.build()).execute().use { resp ->
                if (!resp.isSuccessful) error("Download HTTP ${resp.code}")
                val body = resp.body ?: error("Empty response")
                val total = body.contentLength()
                body.byteStream().use { input ->
                    FileOutputStream(tmpFile).use { output ->
                        val buf = ByteArray(16 * 1024)
                        var copied = 0L
                        while (true) {
                            val read = input.read(buf)
                            if (read <= 0) break
                            output.write(buf, 0, read)
                            copied += read
                            if (total > 0) onProgress?.invoke((copied.toFloat() / total.toFloat()).coerceIn(0f, 1f))
                        }
                    }
                }
            }
            if (outFile.exists()) outFile.delete()
            if (!tmpFile.renameTo(outFile)) error("Could not finalize offline file")

            val idx = loadIndex(context)
            idx.put(
                track.videoId,
                JSONObject()
                    .put("title", track.title)
                    .put("artist", track.artist)
                    .put("album", track.album.orEmpty())
                    .put("duration_sec", stream?.durationSec ?: track.durationSec ?: 0L)
                    .put("art_url", track.artUrl.orEmpty())
                    .put("saved_at", System.currentTimeMillis()),
            )
            saveIndex(context, idx)
            onProgress?.invoke(1f)
            outFile
        }
    }

    fun deleteTrack(context: Context, videoId: String) {
        localFileFor(context, videoId)?.delete()
        val idx = loadIndex(context)
        idx.remove(videoId)
        saveIndex(context, idx)
    }

    fun clearAll(context: Context) {
        dir(context).listFiles()?.forEach { it.delete() }
    }

    fun enforceLimit(context: Context, limitMb: Int) {
        val cap = limitMb.toLong() * 1024L * 1024L
        val files = dir(context).listFiles()
            ?.filter { it.isFile && it.name != INDEX_FILE && !it.name.endsWith(".tmp") }
            ?.sortedBy { it.lastModified() }
            ?.toMutableList() ?: return
        var total = files.sumOf { it.length() }
        while (total > cap && files.isNotEmpty()) {
            val oldest = files.removeAt(0)
            total -= oldest.length()
            oldest.delete()
        }
    }

    private fun loadIndex(context: Context): JSONObject {
        val f = indexFile(context)
        if (!f.isFile) return JSONObject()
        return runCatching { JSONObject(f.readText(Charsets.UTF_8)) }.getOrDefault(JSONObject())
    }

    private fun saveIndex(context: Context, json: JSONObject) {
        runCatching { indexFile(context).writeText(json.toString(), Charsets.UTF_8) }
    }
}
