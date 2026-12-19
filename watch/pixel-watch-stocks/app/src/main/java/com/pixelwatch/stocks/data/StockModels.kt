package com.pixelwatch.stocks.data

import com.pixelwatch.stocks.BuildConfig

enum class ProviderId(
    val displayName: String,
    val shortBadge: String,
    val requiresApiKey: Boolean,
    val priority: Int
) {
    FINNHUB("Finnhub (Main)", "FINNHUB", true, 1),
    TWELVE_DATA("Twelve Data", "12DATA", true, 2),
    ALPHA_VANTAGE("Alpha Vantage", "ALPHAV", true, 3),
    FMP("Financial Modeling Prep", "FMP", true, 4),
    POLYGON("Polygon.io", "POLYGON", true, 5),
    TIINGO("Tiingo IEX", "TIINGO", true, 6),
    MARKETSTACK("Marketstack", "MSTACK", true, 7),
    YAHOO_FINANCE("Yahoo Finance (Public)", "YAHOO", false, 8),
    STOOQ("Stooq (Public CSV)", "STOOQ", false, 9);

    companion object {
        val ordered: List<ProviderId> = entries.sortedBy { it.priority }
    }
}

enum class ProviderStatus(val label: String) {
    ACTIVE("Live"),
    STANDBY("Ready"),
    NO_KEY("No .env key"),
    RATE_LIMITED("Rate limited"),
    AUTH_ERROR("Invalid key"),
    ERROR("Error"),
    DISABLED("Disabled")
}

data class ProviderConfig(
    val finnhubApiKey: String = "",
    val twelveDataApiKey: String = "",
    val alphaVantageApiKey: String = "",
    val fmpApiKey: String = "",
    val polygonApiKey: String = "",
    val tiingoApiKey: String = "",
    val marketstackApiKey: String = "",
    val defaultWatchlist: List<String> = listOf("GOOGL", "AAPL"),
    val pollIntervalSeconds: Int = 15,
    val enableFinnhubWs: Boolean = true,
    val enablePublicKeylessFallback: Boolean = true
) {
    fun keyFor(provider: ProviderId): String = when (provider) {
        ProviderId.FINNHUB -> finnhubApiKey
        ProviderId.TWELVE_DATA -> twelveDataApiKey
        ProviderId.ALPHA_VANTAGE -> alphaVantageApiKey
        ProviderId.FMP -> fmpApiKey
        ProviderId.POLYGON -> polygonApiKey
        ProviderId.TIINGO -> tiingoApiKey
        ProviderId.MARKETSTACK -> marketstackApiKey
        ProviderId.YAHOO_FINANCE, ProviderId.STOOQ -> ""
    }.trim()

    fun hasKeyOrKeyless(provider: ProviderId): Boolean =
        if (provider.requiresApiKey) keyFor(provider).isNotBlank() else enablePublicKeylessFallback

    companion object {
        fun fromBuildConfig(): ProviderConfig {
            val watchlist = BuildConfig.DEFAULT_WATCHLIST
                .split(",")
                .map { it.trim().uppercase() }
                .filter { it.isNotEmpty() }
                .ifEmpty { listOf("GOOGL", "AAPL") }

            return ProviderConfig(
                finnhubApiKey = BuildConfig.FINNHUB_API_KEY,
                twelveDataApiKey = BuildConfig.TWELVE_DATA_API_KEY,
                alphaVantageApiKey = BuildConfig.ALPHA_VANTAGE_API_KEY,
                fmpApiKey = BuildConfig.FMP_API_KEY,
                polygonApiKey = BuildConfig.POLYGON_API_KEY,
                tiingoApiKey = BuildConfig.TIINGO_API_KEY,
                marketstackApiKey = BuildConfig.MARKETSTACK_API_KEY,
                defaultWatchlist = watchlist,
                pollIntervalSeconds = BuildConfig.POLL_INTERVAL_SECONDS,
                enableFinnhubWs = BuildConfig.ENABLE_FINNHUB_WS,
                enablePublicKeylessFallback = BuildConfig.ENABLE_PUBLIC_KEYLESS_FALLBACK
            )
        }
    }
}

data class StockQuote(
    val symbol: String,
    val name: String? = null,
    val price: Double,
    val change: Double,
    val changePercent: Double,
    val open: Double? = null,
    val high: Double? = null,
    val low: Double? = null,
    val previousClose: Double? = null,
    val volume: Long? = null,
    val sparkline: List<Double> = emptyList(),
    val source: ProviderId,
    val isStreamingLive: Boolean = false,
    val timestampMs: Long = System.currentTimeMillis()
) {
    val isPositive: Boolean get() = change >= 0.0
}

data class ProviderHealthState(
    val provider: ProviderId,
    val hasApiKey: Boolean,
    val status: ProviderStatus,
    val lastLatencyMs: Long? = null,
    val lastError: String? = null,
    val lastSuccessMs: Long? = null,
    val cooldownUntilMs: Long = 0L
)

data class LiveTradeTick(
    val symbol: String,
    val price: Double,
    val timestampMs: Long
)

data class MarketStatus(
    val isOpen: Boolean,
    val sessionLabel: String,
    val detailLabel: String,
    val holidayName: String? = null,
    val source: ProviderId,
    val updatedAtMs: Long = System.currentTimeMillis()
)

enum class WebSocketState(val label: String) {
    DISCONNECTED("Off"),
    CONNECTING("Connecting"),
    CONNECTED("WS Live"),
    ERROR("WS Error")
}
