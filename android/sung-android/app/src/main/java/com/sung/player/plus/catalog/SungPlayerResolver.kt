package com.sung.player.plus.catalog

import com.sung.player.plus.model.StreamInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * Direct audio stream resolver with multi-client fallback:
 * 1) Primary: `VISIONOS` (`101` / `1.02`) — direct Opus/AAC URLs without JS runtime.
 * 2) Fallback: `ANDROID_VR` (`28` / `1.60.19`) — reliable direct AAC/Opus fallback if VISIONOS fails.
 */
object SungPlayerResolver {
    private const val SITE = "https://www.youtube.com"
    private const val LOUDNESS_OF_ZERO = -14.0f
    private const val SAVING_BPS = 80_000L
    private const val BROWSER =
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
    private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
    private val VISITOR_REGEX = Regex(""""VISITOR_DATA"\s*:\s*"([^"]+)"""")
    private val VISITOR_ALT_REGEX = Regex(""""visitorData"\s*:\s*"([^"]+)"""")
    private val SAFE_ID = Regex("^[A-Za-z0-9_-]+$")

    private data class ClientProfile(
        val name: String,
        val headerId: String,
        val version: String,
        val userAgent: String,
        val deviceMake: String,
        val deviceModel: String,
        val osName: String,
        val osVersion: String,
        val androidSdk: Int? = null,
    )

    private val profiles = listOf(
        ClientProfile(
            name = "VISIONOS",
            headerId = "101",
            version = "1.02",
            userAgent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
            deviceMake = "Apple",
            deviceModel = "RealityDevice17,1",
            osName = "visionOS",
            osVersion = "26.5.23O471",
        ),
        ClientProfile(
            name = "ANDROID_VR",
            headerId = "28",
            version = "1.60.19",
            userAgent = "com.google.android.apps.youtube.vr.oculus/1.60.19 (Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip",
            deviceMake = "Oculus",
            deviceModel = "Quest 3",
            osName = "Android",
            osVersion = "12L",
            androidSdk = 32,
        ),
    )

    private val client = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .build()

    @Volatile
    private var cachedVisitor: String? = null
    private val songsInSession = AtomicInteger(0)

    suspend fun resolve(videoId: String, saver: Boolean = false): StreamInfo =
        withContext(Dispatchers.IO) {
            require(SAFE_ID.matches(videoId)) { "Invalid video ID" }
            if (songsInSession.get() >= 50) {
                cachedVisitor = null
                songsInSession.set(0)
            }
            var visitor = cachedVisitor ?: fetchVisitorData(videoId).also { cachedVisitor = it }
            var lastError: Exception? = null

            for (attempt in 0..1) {
                if (attempt == 1) {
                    visitor = fetchVisitorData(videoId)
                    cachedVisitor = visitor
                    songsInSession.set(0)
                }
                for (profile in profiles) {
                    try {
                        val stream = fetchStream(videoId, visitor, saver, profile)
                        songsInSession.incrementAndGet()
                        return@withContext stream
                    } catch (e: Exception) {
                        lastError = e
                    }
                }
            }
            throw lastError ?: IllegalStateException("Could not resolve playable stream")
        }

    private fun fetchVisitorData(videoId: String): String {
        val url = "$SITE/watch?v=$videoId&bpctr=9999999999&has_verified=1"
        val req = Request.Builder()
            .url(url)
            .header("User-Agent", BROWSER)
            .header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
            .header("Accept-Language", "en-us,en;q=0.5")
            .header("Sec-Fetch-Mode", "navigate")
            .header("Cookie", "PREF=hl=en&tz=UTC; SOCS=CAI")
            .build()

        client.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("Watch page HTTP ${resp.code}")
            }
            val source = resp.body?.byteStream() ?: throw IllegalStateException("Empty watch page")
            val buffer = ByteArray(64 * 1024)
            val sb = StringBuilder()
            var total = 0
            while (total < 600 * 1024) {
                val read = source.read(buffer)
                if (read <= 0) break
                total += read
                sb.append(String(buffer, 0, read, Charsets.UTF_8))
                val match = VISITOR_REGEX.find(sb) ?: VISITOR_ALT_REGEX.find(sb)
                if (match != null) {
                    return unescapeJson(match.groupValues[1])
                }
            }
            throw IllegalStateException("Could not find visitor token for stream")
        }
    }

    private fun fetchStream(
        videoId: String,
        visitor: String,
        saver: Boolean,
        profile: ClientProfile,
    ): StreamInfo {
        val clientObj = JSONObject()
            .put("clientName", profile.name)
            .put("clientVersion", profile.version)
            .put("deviceMake", profile.deviceMake)
            .put("deviceModel", profile.deviceModel)
            .put("userAgent", profile.userAgent)
            .put("osName", profile.osName)
            .put("osVersion", profile.osVersion)
            .put("hl", "en")
            .put("timeZone", "UTC")
            .put("utcOffsetMinutes", 0)
        profile.androidSdk?.let { clientObj.put("androidSdkVersion", it) }

        val body = JSONObject()
            .put("context", JSONObject().put("client", clientObj))
            .put("videoId", videoId)
            .put(
                "playbackContext",
                JSONObject().put(
                    "contentPlaybackContext",
                    JSONObject().put("html5Preference", "HTML5_PREF_WANTS"),
                ),
            )
            .put("contentCheckOk", true)
            .put("racyCheckOk", true)

        val req = Request.Builder()
            .url("$SITE/youtubei/v1/player?prettyPrint=false")
            .post(body.toString().toRequestBody(JSON_TYPE))
            .header("User-Agent", profile.userAgent)
            .header("Content-Type", "application/json")
            .header("X-YouTube-Client-Name", profile.headerId)
            .header("X-YouTube-Client-Version", profile.version)
            .header("Origin", SITE)
            .header("X-Goog-Visitor-Id", visitor)
            .header("Cookie", "PREF=hl=en&tz=UTC; SOCS=CAI")
            .header("Accept-Language", "en-us,en;q=0.5")
            .build()

        client.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("${profile.name} HTTP ${resp.code}")
            }
            val json = JSONObject(resp.body?.string().orEmpty())
            val status = json.optJSONObject("playabilityStatus")?.optString("status")
            if (status != "OK") {
                val reason = json.optJSONObject("playabilityStatus")?.optString("reason").orEmpty()
                throw IllegalStateException(reason.ifBlank { "Track unavailable ($status)" })
            }
            val details = json.optJSONObject("videoDetails")
                ?: throw IllegalStateException("Missing video details")
            if (details.optString("videoId") != videoId) {
                throw IllegalStateException("Mismatched track response")
            }
            val durationSec = details.optString("lengthSeconds").toLongOrNull()
            val formats = json.optJSONObject("streamingData")?.optJSONArray("adaptiveFormats")
                ?: throw IllegalStateException("No audio streams available")

            val candidates = mutableListOf<Candidate>()
            var loudnessDb: Float? = null
            for (i in 0 until formats.length()) {
                val f = formats.optJSONObject(i) ?: continue
                if (loudnessDb == null && f.has("loudnessDb") && !f.isNull("loudnessDb")) {
                    loudnessDb = f.optDouble("loudnessDb").toFloat().takeIf { it.isFinite() }
                }
                val mime = f.optString("mimeType")
                val url = f.optString("url")
                if (!mime.startsWith("audio/") || !url.startsWith("http")) continue
                if (f.has("drmFamilies") || f.optString("type") == "FORMAT_STREAM_TYPE_OTF") continue
                if (f.has("targetDurationSec")) continue
                if (url.contains("?n=") || url.contains("&n=")) continue

                val bitrate = f.optLong("averageBitrate", f.optLong("bitrate", 0L))
                val quality = when (f.optString("audioQuality")) {
                    "AUDIO_QUALITY_HIGH" -> 8
                    "AUDIO_QUALITY_MEDIUM" -> 6
                    "AUDIO_QUALITY_LOW" -> 4
                    "AUDIO_QUALITY_ULTRALOW" -> 2
                    else -> 0
                } - (if (f.optBoolean("isDrc", false)) 1 else 0)
                val isOpus = mime.contains("opus")
                val isMp4 = mime.startsWith("audio/mp4")
                val trackObj = f.optJSONObject("audioTrack")
                val voiceScore = when {
                    trackObj == null -> -1
                    trackObj.optString("displayName").lowercase().contains("descriptive") -> -10
                    trackObj.optString("displayName").lowercase().contains("original") -> 10
                    trackObj.optBoolean("audioIsDefault", false) -> 5
                    else -> -1
                }
                val lengthOk = durationSec == null || run {
                    val approxMs = f.optString("approxDurationMs").toLongOrNull() ?: return@run true
                    approxMs >= durationSec * 500L
                }
                candidates.add(
                    Candidate(
                        url = url,
                        mime = mime,
                        bitrate = bitrate,
                        quality = quality,
                        isOpus = isOpus,
                        isMp4 = isMp4,
                        voiceScore = voiceScore,
                        lengthOk = lengthOk,
                    )
                )
            }

            val best = candidates.sortedWith(
                compareBy<Candidate>(
                    { if (saver && it.bitrate > SAVING_BPS) 1 else 0 },
                    { if (it.lengthOk) 0 else 1 },
                    { -it.voiceScore },
                    { -it.quality },
                    { if (it.isOpus) 0 else if (it.isMp4) 1 else 2 },
                    { -it.bitrate },
                )
            ).firstOrNull() ?: throw IllegalStateException("No playable plain audio stream found")

            return StreamInfo(
                url = best.url,
                mimeType = best.mime,
                headers = mapOf(
                    "User-Agent" to if (profile.name == "VISIONOS") BROWSER else profile.userAgent,
                    "Accept" to "*/*",
                    "Accept-Language" to "en-us,en;q=0.5",
                ),
                durationSec = durationSec,
                loudnessLufs = loudnessDb?.let { it + LOUDNESS_OF_ZERO }?.takeIf { it.isFinite() },
                bitrateBps = best.bitrate,
                clientUsed = profile.name,
            )
        }
    }

    private fun unescapeJson(raw: String): String =
        raw.replace("\\u003d", "=")
            .replace("\\u0026", "&")
            .replace("\\u002F", "/")
            .replace("\\/", "/")

    private data class Candidate(
        val url: String,
        val mime: String,
        val bitrate: Long,
        val quality: Int,
        val isOpus: Boolean,
        val isMp4: Boolean,
        val voiceScore: Int,
        val lengthOk: Boolean,
    )
}
