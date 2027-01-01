package com.sung.player.plus.lyrics

import com.sung.player.plus.catalog.LocalMediaScanner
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
 * Synced lyrics fetcher, local `.lrc` reader, LRC parser, and offline Romanization/transliteration.
 * Ported from Sung's `sung-lyrics` crate (`lrclib.rs`, `lrc.rs`, `latin.rs`).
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
        // 1) Local sidecar .lrc for local files on Pixel 10
        LocalMediaScanner.findSidecarLrc(track)?.let { lrc ->
            val lines = parseLrc(lrc, track.durationSec?.times(1000L))
            if (lines.isNotEmpty()) {
                return@withContext Lyrics(lines, lines.any { it.startMs != null }, source = "Local .lrc")
            }
        }

        // 2) LRCLib online synced/plain lyrics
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
            .header("User-Agent", "SungPlusPixel10/2.0 (https://github.com/yappologistic/Sung)")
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
            if (lines.isNotEmpty()) return Lyrics(lines, synced = lines.any { it.startMs != null }, source = "LRCLib")
        }
        if (plain != null) {
            val lines = parseLrc(plain, lengthSec * 1000L)
            if (lines.isNotEmpty()) return Lyrics(lines, synced = false, source = "LRCLib")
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
            for (s in stamps) timed.add(s to words)
        }

        if (timed.isEmpty()) {
            return clean.lineSequence()
                .map { it.trim() }
                .filter { !TAG_REGEX.matches(it) }
                .dropWhile { it.isEmpty() }
                .toList()
                .dropLastWhile { it.isEmpty() }
                .take(4000)
                .map { LyricLine(null, null, it, romanizeIfNonLatin(it)) }
        }

        if (timed.all { it.second.isEmpty() }) return emptyList()
        timed.sortBy { it.first }
        val merged = mutableListOf<Pair<Long, String>>()
        for ((t, w) in timed) {
            val last = merged.lastOrNull()
            if (last != null && last.first == t) {
                merged[merged.lastIndex] = t to listOf(last.second, w).filter { it.isNotEmpty() }.joinToString("\n")
            } else {
                merged.add(t to w)
            }
        }
        return merged.mapIndexed { idx, (start, words) ->
            val end = merged.getOrNull(idx + 1)?.first ?: maxOf(start + 5000L, lengthMs ?: (start + 5000L))
            LyricLine(start, end, words, romanizeIfNonLatin(words))
        }
    }

    /** Offline Latin transliteration for Hangul, Hiragana/Katakana, Cyrillic & Greek scripts. */
    private fun romanizeIfNonLatin(text: String): String? {
        if (text.none { it.code in 0x0370..0x04FF || it.code in 0x3040..0x30FF || it.code in 0xAC00..0xD7A3 }) {
            return null
        }
        val sb = StringBuilder()
        var changed = false
        for (ch in text) {
            val c = ch.code
            val mapped = when {
                c in 0xAC00..0xD7A3 -> {
                    changed = true
                    hangulToLatin(c)
                }
                c in 0x3040..0x309F -> {
                    val r = KANA_MAP[ch] ?: ch.toString()
                    if (r != ch.toString()) changed = true
                    r
                }
                c in 0x30A0..0x30FF -> {
                    val hira = (c - 0x60).toChar()
                    val r = KANA_MAP[hira] ?: ch.toString()
                    if (r != ch.toString()) changed = true
                    r
                }
                CYRILLIC_MAP.containsKey(ch) -> {
                    changed = true
                    CYRILLIC_MAP[ch]!!
                }
                GREEK_MAP.containsKey(ch) -> {
                    changed = true
                    GREEK_MAP[ch]!!
                }
                else -> ch.toString()
            }
            sb.append(mapped)
        }
        return if (changed) sb.toString().trim() else null
    }

    private fun hangulToLatin(code: Int): String {
        val base = code - 0xAC00
        val l = base / 588
        val v = (base % 588) / 28
        val t = base % 28
        return HANGUL_L[l] + HANGUL_V[v] + HANGUL_T[t]
    }

    private val HANGUL_L = arrayOf("g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h")
    private val HANGUL_V = arrayOf("a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i")
    private val HANGUL_T = arrayOf("", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "p", "l", "l", "p", "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "h")

    private val KANA_MAP = mapOf(
        'あ' to "a", 'い' to "i", 'う' to "u", 'え' to "e", 'お' to "o",
        'か' to "ka", 'き' to "ki", 'く' to "ku", 'け' to "ke", 'こ' to "ko",
        'さ' to "sa", 'し' to "shi", 'す' to "su", 'せ' to "se", 'そ' to "so",
        'た' to "ta", 'ち' to "chi", 'つ' to "tsu", 'て' to "te", 'と' to "to",
        'な' to "na", 'に' to "ni", 'ぬ' to "nu", 'ね' to "ne", 'の' to "no",
        'は' to "ha", 'ひ' to "hi", 'ふ' to "fu", 'へ' to "he", 'ほ' to "ho",
        'ま' to "ma", 'み' to "mi", 'む' to "mu", 'め' to "me", 'も' to "mo",
        'や' to "ya", 'ゆ' to "yu", 'よ' to "yo",
        'ら' to "ra", 'り' to "ri", 'る' to "ru", 'れ' to "re", 'ろ' to "ro",
        'わ' to "wa", 'を' to "wo", 'ん' to "n",
        'が' to "ga", 'ぎ' to "gi", 'ぐ' to "gu", 'げ' to "ge", 'ご' to "go",
        'ざ' to "za", 'じ' to "ji", 'ず' to "zu", 'ぜ' to "ze", 'ぞ' to "zo",
        'だ' to "da", 'ぢ' to "ji", 'づ' to "zu", 'で' to "de", 'ど' to "do",
        'ば' to "ba", 'び' to "bi", 'ぶ' to "bu", 'べ' to "be", 'ぼ' to "bo",
        'ぱ' to "pa", 'ぴ' to "pi", 'ぷ' to "pu", 'ぺ' to "pe", 'ぽ' to "po",
        'っ' to "", 'ー' to "-",
    )

    private val CYRILLIC_MAP = mapOf(
        'а' to "a", 'б' to "b", 'в' to "v", 'г' to "g", 'д' to "d", 'е' to "e", 'ё' to "yo", 'ж' to "zh", 'з' to "z", 'и' to "i",
        'й' to "y", 'к' to "k", 'л' to "l", 'м' to "m", 'н' to "n", 'о' to "o", 'п' to "p", 'р' to "r", 'с' to "s", 'т' to "t",
        'у' to "u", 'ф' to "f", 'х' to "kh", 'ц' to "ts", 'ч' to "ch", 'ш' to "sh", 'щ' to "shch", 'ъ' to "", 'ы' to "y", 'ь' to "",
        'э' to "e", 'ю' to "yu", 'я' to "ya",
        'А' to "A", 'Б' to "B", 'В' to "V", 'Г' to "G", 'Д' to "D", 'Е' to "E", 'Ё' to "Yo", 'Ж' to "Zh", 'З' to "Z", 'И' to "I",
        'Й' to "Y", 'К' to "K", 'Л' to "L", 'М' to "M", 'Н' to "N", 'О' to "O", 'П' to "P", 'Р' to "R", 'С' to "S", 'Т' to "T",
        'У' to "U", 'Ф' to "F", 'Х' to "Kh", 'Ц' to "Ts", 'Ч' to "Ch", 'Ш' to "Sh", 'Щ' to "Shch", 'Ъ' to "", 'Ы' to "Y", 'Ь' to "",
        'Э' to "E", 'Ю' to "Yu", 'Я' to "Ya",
    )

    private val GREEK_MAP = mapOf(
        'α' to "a", 'β' to "v", 'γ' to "g", 'δ' to "d", 'ε' to "e", 'ζ' to "z", 'η' to "i", 'θ' to "th", 'ι' to "i", 'κ' to "k",
        'λ' to "l", 'μ' to "m", 'ν' to "n", 'ξ' to "x", 'ο' to "o", 'π' to "p", 'ρ' to "r", 'σ' to "s", 'ς' to "s", 'τ' to "t",
        'υ' to "y", 'φ' to "f", 'χ' to "ch", 'ψ' to "ps", 'ω' to "o",
        'Α' to "A", 'Β' to "V", 'Γ' to "G", 'Δ' to "D", 'Ε' to "E", 'Ζ' to "Z", 'Η' to "I", 'Θ' to "Th", 'Ι' to "I", 'Κ' to "K",
        'Λ' to "L", 'Μ' to "M", 'Ν' to "N", 'Ξ' to "X", 'Ο' to "O", 'Π' to "P", 'Ρ' to "R", 'Σ' to "S", 'Τ' to "T", 'Υ' to "Y",
        'Φ' to "F", 'Χ' to "Ch", 'Ψ' to "Ps", 'Ω' to "O",
    )

    private fun fits(obj: JSONObject, title: String, artist: String, lengthSec: Long?, toleranceSec: Double): Boolean {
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

    private fun fold(text: String): String = text.filter { it.isLetterOrDigit() }.lowercase().ifEmpty { text.trim() }
    private fun enc(value: String): String = URLEncoder.encode(value, "UTF-8").replace("+", "%20")
}
