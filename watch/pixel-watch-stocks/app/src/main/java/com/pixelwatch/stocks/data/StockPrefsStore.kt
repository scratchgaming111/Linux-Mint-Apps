package com.pixelwatch.stocks.data

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

class StockPrefsStore(context: Context) {

    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun loadWatchlist(defaultList: List<String>): List<String> {
        val raw = prefs.getString(KEY_WATCHLIST, null) ?: return defaultList
        val parsed = raw.split(",")
            .map { it.trim().uppercase() }
            .filter { it.isNotEmpty() }
            .distinct()
        return parsed.ifEmpty { defaultList }
    }

    fun saveWatchlist(symbols: List<String>) {
        val normalized = symbols.map { it.trim().uppercase() }.filter { it.isNotEmpty() }.distinct()
        prefs.edit().putString(KEY_WATCHLIST, normalized.joinToString(",")).apply()
    }

    fun saveQuotesSnapshot(quotes: Map<String, StockQuote>) {
        val arr = JSONArray()
        quotes.values.forEach { q ->
            val obj = JSONObject().apply {
                put("symbol", q.symbol)
                put("name", q.name ?: "")
                put("price", q.price)
                put("change", q.change)
                put("changePercent", q.changePercent)
                put("open", q.open ?: Double.NaN)
                put("high", q.high ?: Double.NaN)
                put("low", q.low ?: Double.NaN)
                put("previousClose", q.previousClose ?: Double.NaN)
                put("volume", q.volume ?: -1L)
                put("source", q.source.name)
                put("timestampMs", q.timestampMs)
                put("sparkline", JSONArray(q.sparkline))
            }
            arr.put(obj)
        }
        prefs.edit().putString(KEY_QUOTES_CACHE, arr.toString()).apply()
    }

    fun loadQuotesSnapshot(): Map<String, StockQuote> {
        val raw = prefs.getString(KEY_QUOTES_CACHE, null) ?: return emptyMap()
        return runCatching {
            val arr = JSONArray(raw)
            val map = LinkedHashMap<String, StockQuote>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.getJSONObject(i)
                val sym = obj.optString("symbol").uppercase()
                if (sym.isEmpty()) continue
                val source = runCatching {
                    ProviderId.valueOf(obj.optString("source"))
                }.getOrDefault(ProviderId.YAHOO_FINANCE)
                val sparkArr = obj.optJSONArray("sparkline")
                val spark = if (sparkArr != null) {
                    List(sparkArr.length()) { idx -> sparkArr.optDouble(idx, 0.0) }.filter { it > 0.0 }
                } else emptyList()

                map[sym] = StockQuote(
                    symbol = sym,
                    name = obj.optString("name").takeIf { it.isNotBlank() },
                    price = obj.optDouble("price", 0.0),
                    change = obj.optDouble("change", 0.0),
                    changePercent = obj.optDouble("changePercent", 0.0),
                    open = obj.optDouble("open", Double.NaN).takeIf { !it.isNaN() && it > 0.0 },
                    high = obj.optDouble("high", Double.NaN).takeIf { !it.isNaN() && it > 0.0 },
                    low = obj.optDouble("low", Double.NaN).takeIf { !it.isNaN() && it > 0.0 },
                    previousClose = obj.optDouble("previousClose", Double.NaN).takeIf { !it.isNaN() && it > 0.0 },
                    volume = obj.optLong("volume", -1L).takeIf { it >= 0L },
                    sparkline = spark,
                    source = source,
                    isStreamingLive = false,
                    timestampMs = obj.optLong("timestampMs", 0L)
                )
            }
            map
        }.getOrDefault(emptyMap())
    }

    fun saveMarketStatus(status: MarketStatus?) {
        if (status == null) return
        val obj = JSONObject().apply {
            put("isOpen", status.isOpen)
            put("sessionLabel", status.sessionLabel)
            put("detailLabel", status.detailLabel)
            put("holidayName", status.holidayName ?: "")
            put("source", status.source.name)
            put("updatedAtMs", status.updatedAtMs)
        }
        prefs.edit().putString(KEY_MARKET_STATUS, obj.toString()).apply()
    }

    fun loadMarketStatus(): MarketStatus? {
        val raw = prefs.getString(KEY_MARKET_STATUS, null) ?: return null
        return runCatching {
            val obj = JSONObject(raw)
            val source = runCatching { ProviderId.valueOf(obj.optString("source")) }
                .getOrDefault(ProviderId.FINNHUB)
            MarketStatus(
                isOpen = obj.optBoolean("isOpen", false),
                sessionLabel = obj.optString("sessionLabel", "MKT CLOSED"),
                detailLabel = obj.optString("detailLabel", ""),
                holidayName = obj.optString("holidayName").takeIf { it.isNotBlank() },
                source = source,
                updatedAtMs = obj.optLong("updatedAtMs", 0L)
            )
        }.getOrNull()
    }

    companion object {
        private const val PREFS_NAME = "pixel_watch_stocks_prefs"
        private const val KEY_WATCHLIST = "watchlist_symbols"
        private const val KEY_QUOTES_CACHE = "quotes_snapshot_json"
        private const val KEY_MARKET_STATUS = "market_status_json"
    }
}
