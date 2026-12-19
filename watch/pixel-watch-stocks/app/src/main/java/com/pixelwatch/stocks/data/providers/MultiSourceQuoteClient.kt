package com.pixelwatch.stocks.data.providers

import com.pixelwatch.stocks.data.MarketStatus
import com.pixelwatch.stocks.data.ProviderConfig
import com.pixelwatch.stocks.data.ProviderHealthState
import com.pixelwatch.stocks.data.ProviderId
import com.pixelwatch.stocks.data.ProviderStatus
import com.pixelwatch.stocks.data.StockQuote
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

class MultiSourceQuoteClient(
    private val config: ProviderConfig,
    private val httpClient: OkHttpClient = defaultOkHttpClient(),
    private val baseUrls: Map<ProviderId, String> = emptyMap(),
    private val clockMs: () -> Long = { System.currentTimeMillis() }
) {
    private val healthMap = ConcurrentHashMap<ProviderId, ProviderHealthState>()
    @Volatile
    private var cachedHolidayJson: String? = null
    @Volatile
    private var cachedHolidayFetchedAtMs: Long = 0L

    init {
        ProviderId.ordered.forEach { id ->
            val hasKey = config.hasKeyOrKeyless(id)
            val initialStatus = when {
                id.requiresApiKey && !hasKey -> ProviderStatus.NO_KEY
                !id.requiresApiKey && !config.enablePublicKeylessFallback -> ProviderStatus.DISABLED
                else -> ProviderStatus.STANDBY
            }
            healthMap[id] = ProviderHealthState(
                provider = id,
                hasApiKey = if (id.requiresApiKey) hasKey else true,
                status = initialStatus
            )
        }
    }

    fun snapshotHealth(): List<ProviderHealthState> =
        ProviderId.ordered.mapNotNull { healthMap[it] }

    suspend fun fetchQuoteWithFailover(
        symbol: String,
        existingSparkline: List<Double> = emptyList()
    ): Result<StockQuote> = withContext(Dispatchers.IO) {
        val cleanSymbol = symbol.trim().uppercase()
        var lastError: String? = null
        val now = clockMs()

        for (provider in ProviderId.ordered) {
            if (!isProviderEligible(provider, now)) continue

            val apiKey = config.keyFor(provider)
            val url = StockProviderParsers.buildQuoteUrl(provider, cleanSymbol, apiKey, baseUrls)
            val start = clockMs()

            val outcome = executeRequest(provider, cleanSymbol, url, start)
            when (outcome) {
                is ParseResult.Success -> {
                    val latency = (clockMs() - start).coerceAtLeast(1L)
                    markSuccess(provider, latency, clockMs())
                    val sparkline = when {
                        outcome.quote.sparkline.isNotEmpty() -> outcome.quote.sparkline
                        existingSparkline.isNotEmpty() -> existingSparkline
                        config.enablePublicKeylessFallback && provider != ProviderId.YAHOO_FINANCE ->
                            fetchSparklineBestEffort(cleanSymbol)
                        else -> emptyList()
                    }
                    return@withContext Result.success(outcome.quote.copy(sparkline = sparkline))
                }
                is ParseResult.RateLimited -> {
                    markCooldown(provider, ProviderStatus.RATE_LIMITED, outcome.message, 60_000L)
                    lastError = "${provider.shortBadge}: ${outcome.message}"
                }
                is ParseResult.AuthError -> {
                    markCooldown(provider, ProviderStatus.AUTH_ERROR, outcome.message, 600_000L)
                    lastError = "${provider.shortBadge}: ${outcome.message}"
                }
                is ParseResult.Failure -> {
                    markFailure(provider, outcome.message)
                    lastError = "${provider.shortBadge}: ${outcome.message}"
                }
            }
        }

        // If all non-cooldown providers failed (or were in cooldown), try keyless Yahoo directly as last resort
        if (config.enablePublicKeylessFallback) {
            val yahooUrl = StockProviderParsers.buildQuoteUrl(ProviderId.YAHOO_FINANCE, cleanSymbol, "", baseUrls)
            val fallbackOutcome = executeRequest(ProviderId.YAHOO_FINANCE, cleanSymbol, yahooUrl, clockMs())
            if (fallbackOutcome is ParseResult.Success) {
                markSuccess(ProviderId.YAHOO_FINANCE, 1L, clockMs())
                return@withContext Result.success(fallbackOutcome.quote)
            }
        }

        Result.failure(IOException(lastError ?: "All stock providers failed for $cleanSymbol"))
    }

    suspend fun fetchMarketStatus(): MarketStatus? = withContext(Dispatchers.IO) {
        val now = clockMs()
        val finnhubKey = config.keyFor(ProviderId.FINNHUB)
        if (finnhubKey.isNotBlank()) {
            val base = baseUrls[ProviderId.FINNHUB] ?: "https://finnhub.io"
            val encKey = StockProviderParsers.encode(finnhubKey)
            val statusBody = fetchRawText("$base/api/v1/stock/market-status?exchange=US&token=$encKey", isYahoo = false)
            if (!statusBody.isNullOrBlank()) {
                if (cachedHolidayJson == null || now - cachedHolidayFetchedAtMs > 3_600_000L) {
                    val holidayBody = fetchRawText("$base/api/v1/stock/market-holiday?exchange=US&token=$encKey", isYahoo = false)
                    if (!holidayBody.isNullOrBlank()) {
                        cachedHolidayJson = holidayBody
                        cachedHolidayFetchedAtMs = now
                    }
                }
                val parsed = StockProviderParsers.parseFinnhubMarketStatus(statusBody, cachedHolidayJson, now)
                if (parsed != null) return@withContext parsed
            }
        }

        if (config.enablePublicKeylessFallback) {
            val yahooUrl = StockProviderParsers.buildQuoteUrl(ProviderId.YAHOO_FINANCE, "SPY", "", baseUrls)
            val yahooBody = fetchRawText(yahooUrl, isYahoo = true)
            if (!yahooBody.isNullOrBlank()) {
                val parsed = StockProviderParsers.parseYahooMarketStatus(yahooBody, now)
                if (parsed != null) return@withContext parsed
            }
        }
        null
    }

    private fun fetchRawText(url: String, isYahoo: Boolean): String? {
        val req = Request.Builder()
            .url(url)
            .header("Accept", "application/json, */*")
            .header(
                "User-Agent",
                if (isYahoo) "Mozilla/5.0 (Linux; Android 14; Pixel Watch) AppleWebKit/537.36"
                else "PixelWatchStocks/1.0 (WearOS; Android)"
            )
            .build()
        return runCatching {
            httpClient.newCall(req).execute().use { resp ->
                if (resp.isSuccessful) resp.body?.string() else null
            }
        }.getOrNull()
    }

    private fun isProviderEligible(provider: ProviderId, nowMs: Long): Boolean {
        if (!config.hasKeyOrKeyless(provider)) return false
        val state = healthMap[provider] ?: return true
        return state.cooldownUntilMs <= nowMs
    }

    private fun fetchSparklineBestEffort(symbol: String): List<Double> {
        val url = StockProviderParsers.buildQuoteUrl(ProviderId.YAHOO_FINANCE, symbol, "", baseUrls)
        val result = executeRequest(ProviderId.YAHOO_FINANCE, symbol, url, clockMs())
        return (result as? ParseResult.Success)?.quote?.sparkline ?: emptyList()
    }

    private fun executeRequest(
        provider: ProviderId,
        symbol: String,
        url: String,
        nowMs: Long
    ): ParseResult {
        val reqBuilder = Request.Builder()
            .url(url)
            .header("Accept", "application/json, text/csv, */*")
            .header("User-Agent", "PixelWatchStocks/1.0 (WearOS; Android)")

        if (provider == ProviderId.YAHOO_FINANCE) {
            reqBuilder.header(
                "User-Agent",
                "Mozilla/5.0 (Linux; Android 14; Pixel Watch) AppleWebKit/537.36"
            )
        }

        return try {
            httpClient.newCall(reqBuilder.build()).execute().use { response ->
                val code = response.code
                val body = response.body?.string().orEmpty()
                when (code) {
                    in 200..299 -> StockProviderParsers.parseResponse(provider, symbol, body, nowMs)
                    401, 403 -> ParseResult.AuthError("HTTP $code unauthorized")
                    429 -> ParseResult.RateLimited("HTTP 429 rate limited")
                    else -> ParseResult.Failure("HTTP $code")
                }
            }
        } catch (e: IOException) {
            ParseResult.Failure(e.message ?: "Network error")
        }
    }

    private fun markSuccess(provider: ProviderId, latencyMs: Long, nowMs: Long) {
        val current = healthMap[provider] ?: return
        healthMap[provider] = current.copy(
            status = ProviderStatus.ACTIVE,
            lastLatencyMs = latencyMs,
            lastError = null,
            lastSuccessMs = nowMs,
            cooldownUntilMs = 0L
        )
    }

    private fun markCooldown(
        provider: ProviderId,
        status: ProviderStatus,
        error: String,
        cooldownMs: Long
    ) {
        val current = healthMap[provider] ?: return
        healthMap[provider] = current.copy(
            status = status,
            lastError = error.take(80),
            cooldownUntilMs = clockMs() + cooldownMs
        )
    }

    private fun markFailure(provider: ProviderId, error: String) {
        val current = healthMap[provider] ?: return
        healthMap[provider] = current.copy(
            status = ProviderStatus.ERROR,
            lastError = error.take(80)
        )
    }

    companion object {
        fun defaultOkHttpClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(10, TimeUnit.SECONDS)
            .writeTimeout(8, TimeUnit.SECONDS)
            .build()
    }
}
