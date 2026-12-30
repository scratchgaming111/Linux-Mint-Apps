package com.sung.player.plus.lyrics

import com.sung.player.plus.model.LyricLine
import com.sung.player.plus.model.Lyrics
import com.sung.player.plus.model.Track
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.TimeUnit
import kotlin.math.abs

/**
 * Synced lyrics fetcher and LRC parser (LRCLib).
 * Upgraded with relaxed fallback search if strict duration match misses.
 */
object SungLyrics {
    private const val SITE = "https://lrclib.net"
    private const val STRICT_TOLERANCE_SEC = 2.0
    private const val RELAXED_TOLERANCE_SEC = 6.0
    private val STAMP_REGEX = Regex("""\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?]""")
    private val WORD_STAMP_REGEX = Regex("""<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>""")
    private val TAG_REGEX = Regex("""^\[[a-z#]{1,6}:.*]$""")
    private val OFFSET_REGEX = Regex("""^\[offset:\s*([+-]?\d+)\s*]$""", RegexOption.IGNORE_CASE)

    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(8, TimeUnit.SECONDS)
        .build()

    suspend fun find(track: Track): Lyrics? = withContext(Dispatchers.IO) {
        val lengthSec = track.durationSec
        val mainArtist = mainArtist(track.artist)
        if (mainArtist.isBlank()) return@withContext null

        if (lengthSec != null) {
            val exactUrl = buildString {
                append("$SITE/api/get?track_name=${enc(track.title)}")
                append("&artist_name=${enc(mainArtist)}")
                append("&duration=$lengthSec")
                track.album?.takeIf { it.isNotBlank() }?.let { append("&album_name=${enc(it)}") }
            }
            fetchJson(exactUrl)?.let { raw ->
                val obj = runCatching { JSONObject(raw) }.getOrNull()
                if (obj != null && fits(obj, track.title, mainArtist, lengthSec, STRICT_TOLERANCE_SEC)) {
                    toLyrics(obj, lengthSec)?.let { return@withContext it }
                }
            }
        }

        val searchUrl = "$SITE/api/search?track_name=${enc(bareTitle(track.title))}&artist_name=${enc(mainArtist)}"
        val arr = fetchJson(searchUrl)?.let { runCatching { JSONArray(it) }.getOrNull() }
            ?: return@withContext null

        val strict = mutableListOf<JSONObject>()
        val relaxed = mutableListOf<JSONObject>()
        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            if (lengthSec != null && fits(obj, track.title, mainArtist, lengthSec, STRICT_TOLERANCE_SEC)) {
                strict.add(obj)
            } else if (fits(obj, track.title, mainArtist, lengthSec, RELAXED_TOLERANCE_SEC)) {
                relaxed.add(obj)
            }
        }
        val pool = if (strict.isNotEmpty()) strict else relaxed
        pool.sortWith(
            compareBy(
                { it.optString("syncedLyrics").isNullOrBlank() || it.optString("syncedLyrics") == "null" },
                { if (lengthSec != null) abs(it.optDouble("duration", 9999.0) - lengthSec) else 0.0 },
            )
        )
        pool.firstNotNullOfOrNull { toLyrics(it, lengthSec ?: it.optLong("duration", 0L)) }
    }

    private fun fetchJson(url: String): String? = runCatching {
        val req = Request.Builder()
            .url(url)
            .header("User-Agent", "SungPlusAndroid/1.1 (https://github.com/yappologistic/Sung)")
            .build()
        client.newCall(req).execute().use { resp ->
            if (resp.code == 404 || !resp.isSuccessful) null else resp.body?.string()
        }
    }.getOrNull()

    private fun toLyrics(obj: JSONObject, lengthSec: Long): Lyrics? {
        if (obj.optBoolean("instrumental", false)) return null
        val synced = obj.optString("syncedLyrics").takeIf { it.isNotBlank() && it != "null" }
        val plain = obj.optString("plainLyrics").takeIf { it.isNotBlank() && it != "null" }
        if (synced != null) {
            val lines = parseLrc(synced, lengthSec * 1000L)
            if (lines.isNotEmpty()) {
                return Lyrics(lines, synced = lines.any { it.startMs != null }, source = "LRCLib")
            }
        }
        if (plain != null) {
            val lines = parseLrc(plain, lengthSec * 1000L)
            if (lines.isNotEmpty()) {
                return Lyrics(lines, synced = false, source = "LRCLib")
            }
        }
        return null
    }

    fun parseLrc(text: String, lengthMs: Long?): List<LyricLine> {
        val clean = text.removePrefix("\uFEFF")
        val offsetMs = clean.lineSequence()
            .mapNotNull { OFFSET_REGEX.matchEntire(it.trim())?.groupValues?.get(1)?.toLongOrNull() }
            .firstOrNull() ?: 0L

        val timed = mutableListOf<Pair<Long, String>>()
        for (rawLine in clean.lineSequence()) {
            val trimmed = rawLine.trim()
            val matches = STAMP_REGEX.findAll(trimmed).toList()
            if (matches.isEmpty() || matches.first().range.first != 0) continue
            var endIdx = 0
            val stamps = mutableListOf<Long>()
            for (m in matches) {
                if (trimmed.substring(endIdx, m.range.first).isNotBlank()) break
                val min = m.groupValues[1].toLongOrNull() ?: continue
                val sec = m.groupValues[2].toLongOrNull()?.takeIf { it < 60 } ?: continue
                val fracRaw = m.groupValues[3]
                val fracMs = when (fracRaw.length) {
                    0 -> 0L
                    1 -> fracRaw.toLong() * 100L
                    2 -> fracRaw.toLong() * 10L
                    else -> fracRaw.take(3).toLong()
                }
                stamps.add(((min * 60 + sec) * 1000L + fracMs - offsetMs).coerceAtLeast(0L))
                endIdx = m.range.last + 1
            }
            val words = WORD_STAMP_REGEX.replace(trimmed.substring(endIdx), "")
                .replace(Regex("\\s+"), " ").trim()
            for (s in stamps) {
                timed.add(s to words)
            }
        }

        if (timed.isEmpty()) {
            return clean.lineSequence()
                .map { it.trim() }
                .filter { !TAG_REGEX.matches(it) }
                .dropWhile { it.isEmpty() }
                .toList()
                .dropLastWhile { it.isEmpty() }
                .take(4000)
                .map { LyricLine(null, null, it) }
        }

        if (timed.all { it.second.isEmpty() }) return emptyList()
        timed.sortBy { it.first }
        val merged = mutableListOf<Pair<Long, String>>()
        for ((t, w) in timed) {
            val last = merged.lastOrNull()
            if (last != null && last.first == t) {
                val combined = listOf(last.second, w).filter { it.isNotEmpty() }.joinToString("\n")
                merged[merged.lastIndex] = t to combined
            } else {
                merged.add(t to w)
            }
        }
        return merged.mapIndexed { idx, (start, words) ->
            val end = merged.getOrNull(idx + 1)?.first
                ?: maxOf(start + 5000L, lengthMs ?: (start + 5000L))
            LyricLine(start, end, words)
        }
    }

    private fun fits(
        obj: JSONObject,
        title: String,
        artist: String,
        lengthSec: Long?,
        toleranceSec: Double,
    ): Boolean {
        val entryTitle = obj.optString("trackName")
        val entryArtist = obj.optString("artistName")
        val entryDur = obj.optDouble("duration", -1.0)
        val nameOk = fold(bareTitle(entryTitle)) == fold(bareTitle(title)) &&
            fold(mainArtist(entryArtist)) == fold(mainArtist(artist))
        if (!nameOk) return false
        return if (lengthSec == null || entryDur <= 0) true else abs(entryDur - lengthSec) <= toleranceSec
    }

    private fun bareTitle(title: String): String {
        var bare = title.trim()
        for ((open, close) in listOf('(' to ')', '[' to ']')) {
            if (bare.endsWith(close)) {
                val idx = bare.lastIndexOf(open)
                if (idx > 0) {
                    val inside = bare.substring(idx + 1, bare.length - 1).lowercase()
                    if (listOf("feat", "ft.", "ft ", "with ", "prod").any { inside.startsWith(it) }) {
                        bare = bare.substring(0, idx).trimEnd()
                    }
                }
            }
        }
        return bare
    }

    private fun mainArtist(artists: String): String {
        val ends = listOf(", ", " & ", " feat. ", " ft. ")
        val idx = ends.mapNotNull { artists.indexOf(it).takeIf { i -> i >= 0 } }.minOrNull()
        return (if (idx != null) artists.substring(0, idx) else artists).trim()
    }

    private fun fold(text: String): String {
        val out = text.filter { it.isLetterOrDigit() }.lowercase()
        return out.ifEmpty { text.trim() }
    }

    private fun enc(value: String): String = URLEncoder.encode(value, "UTF-8").replace("+", "%20")
}
