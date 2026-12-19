package com.pixelwatch.pcstats

import android.content.Context
import android.os.SystemClock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

class StatsPrefs(context: Context) {
    private val prefs = context.getSharedPreferences("pc_stats_prefs", Context.MODE_PRIVATE)

    var host: String
        get() = normalizeHost(prefs.getString(KEY_HOST, DEFAULT_HOST) ?: DEFAULT_HOST)
        set(value) {
            prefs.edit().putString(KEY_HOST, normalizeHost(value)).apply()
        }

    var intervalSeconds: Int
        get() = prefs.getInt(KEY_INTERVAL, DEFAULT_INTERVAL_SECONDS).coerceIn(1, 30)
        set(value) {
            prefs.edit().putInt(KEY_INTERVAL, value.coerceIn(1, 30)).apply()
        }

    var keepScreenOn: Boolean
        get() = prefs.getBoolean(KEY_KEEP_SCREEN_ON, false)
        set(value) {
            prefs.edit().putBoolean(KEY_KEEP_SCREEN_ON, value).apply()
        }

    companion object {
        private const val KEY_HOST = "server_host"
        private const val KEY_INTERVAL = "poll_interval_seconds"
        private const val KEY_KEEP_SCREEN_ON = "keep_screen_on"
    }
}

class StatsRepository {
    suspend fun fetchStats(host: String): Result<FetchResult> = withContext(Dispatchers.IO) {
        val urlString = buildStatsUrl(host)
        var conn: HttpURLConnection? = null
        val startMs = SystemClock.elapsedRealtime()
        try {
            val url = URL(urlString)
            conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 2_500
                readTimeout = 2_500
                useCaches = false
                setRequestProperty("Accept", "application/json")
            }
            val code = conn.responseCode
            if (code !in 200..299) {
                return@withContext Result.failure(IOException("HTTP $code"))
            }
            val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val elapsed = (SystemClock.elapsedRealtime() - startMs).coerceAtLeast(1L)
            Result.success(FetchResult(PcStats.fromJson(body), elapsed))
        } catch (e: Exception) {
            Result.failure(e)
        } finally {
            conn?.disconnect()
        }
    }
}
