package com.pixelwatch.stocks.data.providers

import com.pixelwatch.stocks.data.LiveTradeTick
import com.pixelwatch.stocks.data.MarketStatus
import com.pixelwatch.stocks.data.ProviderId
import com.pixelwatch.stocks.data.StockQuote
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

sealed class ParseResult {
    data class Success(val quote: StockQuote) : ParseResult()
    data class RateLimited(val message: String) : ParseResult()
    data class AuthError(val message: String) : ParseResult()
    data class Failure(val message: String) : ParseResult()
}

/**
 * Pure request builder and response parser for all supported stock data providers.
 * Keeping parsing pure enables deterministic JVM unit testing across every provider.
 */
object StockProviderParsers {

    fun encode(value: String): String =
        URLEncoder.encode(value.trim(), StandardCharsets.UTF_8.name())

    fun buildQuoteUrl(
        provider: ProviderId,
        symbol: String,
        apiKey: String,
        baseUrls: Map<ProviderId, String> = emptyMap()
    ): String {
        val cleanSymbol = symbol.trim().uppercase()
        val encSymbol = encode(cleanSymbol)
        val encKey = encode(apiKey)
        return when (provider) {
            ProviderId.FINNHUB -> {
                val base = baseUrls[provider] ?: "https://finnhub.io"
                "$base/api/v1/quote?symbol=$encSymbol&token=$encKey"
            }
            ProviderId.TWELVE_DATA -> {
                val base = baseUrls[provider] ?: "https://api.twelvedata.com"
                "$base/quote?symbol=$encSymbol&apikey=$encKey"
            }
            ProviderId.ALPHA_VANTAGE -> {
                val base = baseUrls[provider] ?: "https://www.alphavantage.co"
                "$base/query?function=GLOBAL_QUOTE&symbol=$encSymbol&apikey=$encKey"
            }
            ProviderId.FMP -> {
                val base = baseUrls[provider] ?: "https://financialmodelingprep.com"
                "$base/stable/quote?symbol=$encSymbol&apikey=$encKey"
            }
            ProviderId.POLYGON -> {
                val base = baseUrls[provider] ?: "https://api.polygon.io"
                "$base/v2/aggs/ticker/$encSymbol/prev?adjusted=true&apiKey=$encKey"
            }
            ProviderId.TIINGO -> {
                val base = baseUrls[provider] ?: "https://api.tiingo.com"
                "$base/iex/?tickers=$encSymbol&token=$encKey"
            }
            ProviderId.MARKETSTACK -> {
                val base = baseUrls[provider] ?: "https://api.marketstack.com"
                "$base/v1/eod/latest?access_key=$encKey&symbols=$encSymbol"
            }
            ProviderId.YAHOO_FINANCE -> {
                val base = baseUrls[provider] ?: "https://query1.finance.yahoo.com"
                "$base/v8/finance/chart/$encSymbol?interval=5m&range=1d"
            }
            ProviderId.STOOQ -> {
                val base = baseUrls[provider] ?: "https://stooq.com"
                val stooqSym = toStooqSymbol(cleanSymbol)
                "$base/q/l/?s=${encode(stooqSym)}&f=sd2t2ohlcv&h&e=csv"
            }
        }
    }

    fun toStooqSymbol(symbol: String): String {
        val lower = symbol.trim().lowercase()
        return when {
            lower.contains(".") -> lower
            lower.endsWith("-usd") -> lower.replace("-usd", ".v")
            else -> "$lower.us"
        }
    }

    fun parseResponse(
        provider: ProviderId,
        symbol: String,
        body: String,
        nowMs: Long = System.currentTimeMillis()
    ): ParseResult {
        val trimmed = body.trim()
        if (trimmed.isEmpty()) {
            return ParseResult.Failure("Empty response from ${provider.displayName}")
        }
        return runCatching {
            when (provider) {
                ProviderId.FINNHUB -> parseFinnhub(symbol, trimmed, nowMs)
                ProviderId.TWELVE_DATA -> parseTwelveData(symbol, trimmed, nowMs)
                ProviderId.ALPHA_VANTAGE -> parseAlphaVantage(symbol, trimmed, nowMs)
                ProviderId.FMP -> parseFmp(symbol, trimmed, nowMs)
                ProviderId.POLYGON -> parsePolygon(symbol, trimmed, nowMs)
                ProviderId.TIINGO -> parseTiingo(symbol, trimmed, nowMs)
                ProviderId.MARKETSTACK -> parseMarketstack(symbol, trimmed, nowMs)
                ProviderId.YAHOO_FINANCE -> parseYahooFinance(symbol, trimmed, nowMs)
                ProviderId.STOOQ -> parseStooqCsv(symbol, trimmed, nowMs)
            }
        }.getOrElse { err ->
            ParseResult.Failure("${provider.displayName} parse error: ${err.message ?: "invalid format"}")
        }
    }

    private fun parseFinnhub(symbol: String, body: String, nowMs: Long): ParseResult {
        val json = JSONObject(body)
        if (json.has("error")) {
            val err = json.optString("error")
            if (err.contains("API key", ignoreCase = true) || err.contains("token", ignoreCase = true)) {
                return ParseResult.AuthError(err)
            }
            return ParseResult.Failure(err)
        }
        val current = json.optDouble("c", 0.0)
        if (current <= 0.0 || current.isNaN()) {
            return ParseResult.Failure("No price returned for $symbol")
        }
        val prevClose = json.optDouble("pc", current).takeIf { it > 0.0 && !it.isNaN() } ?: current
        val change = json.optDouble("d", current - prevClose).takeIf { !it.isNaN() } ?: (current - prevClose)
        val pct = json.optDouble("dp", computeChangePercent(current, prevClose))
            .takeIf { !it.isNaN() } ?: computeChangePercent(current, prevClose)

        return ParseResult.Success(
            StockQuote(
                symbol = symbol.uppercase(),
                price = current,
                change = change,
                changePercent = pct,
                open = json.optPositive("o"),
                high = json.optPositive("h"),
                low = json.optPositive("l"),
                previousClose = prevClose,
                source = ProviderId.FINNHUB,
                timestampMs = nowMs
            )
        )
    }

    private fun parseTwelveData(symbol: String, body: String, nowMs: Long): ParseResult {
        val json = JSONObject(body)
        val status = json.optString("status")
        if (status.equals("error", ignoreCase = true)) {
            val code = json.optInt("code", 0)
            val msg = json.optString("message", "Twelve Data error")
            return when (code) {
                401, 403 -> ParseResult.AuthError(msg)
                429 -> ParseResult.RateLimited(msg)
                else -> ParseResult.Failure(msg)
            }
        }
        val price = json.optString("close").toDoubleOrNull()
            ?: json.optString("price").toDoubleOrNull()
            ?: return ParseResult.Failure("Missing close price")
        if (price <= 0.0) return ParseResult.Failure("Invalid price")

        val prevClose = json.optString("previous_close").toDoubleOrNull() ?: price
        val change = json.optString("change").toDoubleOrNull() ?: (price - prevClose)
        val pct = json.optString("percent_change").toDoubleOrNull() ?: computeChangePercent(price, prevClose)

        return ParseResult.Success(
            StockQuote(
                symbol = json.optString("symbol", symbol).uppercase(),
                name = json.optString("name").takeIf { it.isNotBlank() },
                price = price,
                change = change,
                changePercent = pct,
                open = json.optString("open").toDoubleOrNull(),
                high = json.optString("high").toDoubleOrNull(),
                low = json.optString("low").toDoubleOrNull(),
                previousClose = prevClose,
                volume = json.optString("volume").toLongOrNull(),
                source = ProviderId.TWELVE_DATA,
                timestampMs = nowMs
            )
        )
    }

    private fun parseAlphaVantage(symbol: String, body: String, nowMs: Long): ParseResult {
        val json = JSONObject(body)
        if (json.has("Note")) {
            return ParseResult.RateLimited(json.optString("Note"))
        }
        if (json.has("Information")) {
            val info = json.optString("Information")
            return if (info.contains("rate limit", ignoreCase = true) || info.contains("requests", ignoreCase = true)) {
                ParseResult.RateLimited(info)
            } else {
                ParseResult.Failure(info)
            }
        }
        if (json.has("Error Message")) {
            return ParseResult.Failure(json.optString("Error Message"))
        }
        val quote = json.optJSONObject("Global Quote")
            ?: return ParseResult.Failure("Missing Global Quote")
        val price = quote.optString("05. price").toDoubleOrNull()
            ?: return ParseResult.Failure("Missing price")
        val prevClose = quote.optString("08. previous close").toDoubleOrNull() ?: price
        val change = quote.optString("09. change").toDoubleOrNull() ?: (price - prevClose)
        val pctRaw = quote.optString("10. change percent").replace("%", "").trim()
        val pct = pctRaw.toDoubleOrNull() ?: computeChangePercent(price, prevClose)

        return ParseResult.Success(
            StockQuote(
                symbol = quote.optString("01. symbol", symbol).uppercase(),
                price = price,
                change = change,
                changePercent = pct,
                open = quote.optString("02. open").toDoubleOrNull(),
                high = quote.optString("03. high").toDoubleOrNull(),
                low = quote.optString("04. low").toDoubleOrNull(),
                previousClose = prevClose,
                volume = quote.optString("06. volume").toLongOrNull(),
                source = ProviderId.ALPHA_VANTAGE,
                timestampMs = nowMs
            )
        )
    }

    private fun parseFmp(symbol: String, body: String, nowMs: Long): ParseResult {
        if (body.startsWith("{")) {
            val obj = JSONObject(body)
            val err = obj.optString("Error Message", obj.optString("message", ""))
            if (err.contains("Limit Reach", ignoreCase = true)) return ParseResult.RateLimited(err)
            if (err.contains("Invalid API KEY", ignoreCase = true)) return ParseResult.AuthError(err)
            if (err.isNotBlank()) return ParseResult.Failure(err)
        }
        val arr = JSONArray(body)
        if (arr.length() == 0) return ParseResult.Failure("No quote data from FMP")
        val item = arr.getJSONObject(0)
        val price = item.optDouble("price", 0.0)
        if (price <= 0.0 || price.isNaN()) return ParseResult.Failure("Invalid FMP price")

        val prevClose = item.optPositive("previousClose") ?: price
        val change = item.optDouble("change", price - prevClose).takeIf { !it.isNaN() } ?: (price - prevClose)
        val pct = item.optDouble("changePercentage", item.optDouble("changesPercentage", computeChangePercent(price, prevClose)))
            .takeIf { !it.isNaN() } ?: computeChangePercent(price, prevClose)

        return ParseResult.Success(
            StockQuote(
                symbol = item.optString("symbol", symbol).uppercase(),
                name = item.optString("name").takeIf { it.isNotBlank() },
                price = price,
                change = change,
                changePercent = pct,
                open = item.optPositive("open"),
                high = item.optPositive("dayHigh"),
                low = item.optPositive("dayLow"),
                previousClose = prevClose,
                volume = item.optLong("volume", -1L).takeIf { it >= 0 },
                source = ProviderId.FMP,
                timestampMs = nowMs
            )
        )
    }

    private fun parsePolygon(symbol: String, body: String, nowMs: Long): ParseResult {
        val json = JSONObject(body)
        val status = json.optString("status")
        if (status.equals("ERROR", ignoreCase = true)) {
            val msg = json.optString("error", json.optString("message", "Polygon error"))
            if (msg.contains("Unknown API Key", ignoreCase = true) || msg.contains("authorized", ignoreCase = true)) {
                return ParseResult.AuthError(msg)
            }
            return ParseResult.Failure(msg)
        }
        val results = json.optJSONArray("results") ?: return ParseResult.Failure("Missing Polygon results")
        if (results.length() == 0) return ParseResult.Failure("Empty Polygon results")
        val bar = results.getJSONObject(0)
        val close = bar.optDouble("c", 0.0)
        if (close <= 0.0 || close.isNaN()) return ParseResult.Failure("Invalid Polygon price")
        val open = bar.optPositive("o") ?: close
        val change = close - open
        val pct = computeChangePercent(close, open)

        return ParseResult.Success(
            StockQuote(
                symbol = symbol.uppercase(),
                price = close,
                change = change,
                changePercent = pct,
                open = open,
                high = bar.optPositive("h"),
                low = bar.optPositive("l"),
                previousClose = open,
                volume = bar.optLong("v", -1L).takeIf { it >= 0 },
                source = ProviderId.POLYGON,
                timestampMs = nowMs
            )
        )
    }

    private fun parseTiingo(symbol: String, body: String, nowMs: Long): ParseResult {
        if (body.startsWith("{")) {
            val obj = JSONObject(body)
            val detail = obj.optString("detail", "")
            if (detail.contains("throttle", ignoreCase = true)) return ParseResult.RateLimited(detail)
            if (detail.contains("authentication", ignoreCase = true) || detail.contains("token", ignoreCase = true)) {
                return ParseResult.AuthError(detail)
            }
            if (detail.isNotBlank()) return ParseResult.Failure(detail)
        }
        val arr = JSONArray(body)
        if (arr.length() == 0) return ParseResult.Failure("Empty Tiingo response")
        val item = arr.getJSONObject(0)
        val price = item.optPositive("tngoLast")
            ?: item.optPositive("last")
            ?: item.optPositive("mid")
            ?: return ParseResult.Failure("No price in Tiingo quote")
        val prevClose = item.optPositive("prevClose") ?: price
        val change = price - prevClose

        return ParseResult.Success(
            StockQuote(
                symbol = item.optString("ticker", symbol).uppercase(),
                price = price,
                change = change,
                changePercent = computeChangePercent(price, prevClose),
                open = item.optPositive("open"),
                high = item.optPositive("high"),
                low = item.optPositive("low"),
                previousClose = prevClose,
                volume = item.optLong("volume", -1L).takeIf { it >= 0 },
                source = ProviderId.TIINGO,
                timestampMs = nowMs
            )
        )
    }

    private fun parseMarketstack(symbol: String, body: String, nowMs: Long): ParseResult {
        val json = JSONObject(body)
        if (json.has("error")) {
            val err = json.getJSONObject("error")
            val code = err.optString("code")
            val msg = err.optString("message", "Marketstack error")
            return when {
                code.contains("invalid_access_key", ignoreCase = true) -> ParseResult.AuthError(msg)
                code.contains("rate_limit", ignoreCase = true) || code.contains("usage_limit", ignoreCase = true) ->
                    ParseResult.RateLimited(msg)
                else -> ParseResult.Failure(msg)
            }
        }
        val data = json.optJSONArray("data") ?: return ParseResult.Failure("Missing Marketstack data")
        if (data.length() == 0) return ParseResult.Failure("Empty Marketstack data")
        val item = data.getJSONObject(0)
        val close = item.optPositive("close") ?: item.optPositive("last")
            ?: return ParseResult.Failure("Missing Marketstack close")
        val open = item.optPositive("open") ?: close
        val change = close - open

        return ParseResult.Success(
            StockQuote(
                symbol = item.optString("symbol", symbol).uppercase(),
                price = close,
                change = change,
                changePercent = computeChangePercent(close, open),
                open = open,
                high = item.optPositive("high"),
                low = item.optPositive("low"),
                previousClose = open,
                volume = item.optDouble("volume", -1.0).takeIf { it >= 0.0 }?.toLong(),
                source = ProviderId.MARKETSTACK,
                timestampMs = nowMs
            )
        )
    }

    private fun parseYahooFinance(symbol: String, body: String, nowMs: Long): ParseResult {
        val json = JSONObject(body)
        val chart = json.optJSONObject("chart") ?: return ParseResult.Failure("Missing chart object")
        if (!chart.isNull("error")) {
            val err = chart.optJSONObject("error")?.optString("description") ?: "Yahoo chart error"
            return ParseResult.Failure(err)
        }
        val results = chart.optJSONArray("result") ?: return ParseResult.Failure("Missing Yahoo result")
        if (results.length() == 0) return ParseResult.Failure("Empty Yahoo result")
        val first = results.getJSONObject(0)
        val meta = first.getJSONObject("meta")
        val price = meta.optPositive("regularMarketPrice")
            ?: return ParseResult.Failure("Missing regularMarketPrice")
        val prevClose = meta.optPositive("chartPreviousClose")
            ?: meta.optPositive("previousClose")
            ?: price

        val sparkline = extractYahooSparkline(first)
        val change = price - prevClose

        return ParseResult.Success(
            StockQuote(
                symbol = meta.optString("symbol", symbol).uppercase(),
                name = meta.optString("shortName").takeIf { it.isNotBlank() }
                    ?: meta.optString("longName").takeIf { it.isNotBlank() },
                price = price,
                change = change,
                changePercent = computeChangePercent(price, prevClose),
                open = meta.optPositive("regularMarketOpen") ?: sparkline.firstOrNull(),
                high = meta.optPositive("regularMarketDayHigh"),
                low = meta.optPositive("regularMarketDayLow"),
                previousClose = prevClose,
                volume = meta.optLong("regularMarketVolume", -1L).takeIf { it >= 0 },
                sparkline = sparkline,
                source = ProviderId.YAHOO_FINANCE,
                timestampMs = nowMs
            )
        )
    }

    private fun extractYahooSparkline(resultObj: JSONObject): List<Double> {
        val indicators = resultObj.optJSONObject("indicators") ?: return emptyList()
        val quoteArr = indicators.optJSONArray("quote") ?: return emptyList()
        if (quoteArr.length() == 0) return emptyList()
        val closes = quoteArr.getJSONObject(0).optJSONArray("close") ?: return emptyList()
        val points = ArrayList<Double>(closes.length())
        for (i in 0 until closes.length()) {
            if (!closes.isNull(i)) {
                val value = closes.optDouble(i, Double.NaN)
                if (!value.isNaN() && value > 0.0) {
                    points.add(value)
                }
            }
        }
        return if (points.size > 40) {
            val step = points.size / 40.0
            List(40) { idx -> points[(idx * step).toInt().coerceAtMost(points.lastIndex)] }
        } else {
            points
        }
    }

    private fun parseStooqCsv(symbol: String, body: String, nowMs: Long): ParseResult {
        val lines = body.lines().map { it.trim() }.filter { it.isNotEmpty() }
        if (lines.size < 2) return ParseResult.Failure("Missing Stooq CSV row")
        val cols = lines[1].split(",")
        // Format: Symbol,Date,Time,Open,High,Low,Close,Volume
        if (cols.size < 7) return ParseResult.Failure("Malformed Stooq CSV")
        val close = cols[6].toDoubleOrNull()
        if (close == null || close <= 0.0) {
            return ParseResult.Failure("No Stooq data for $symbol")
        }
        val open = cols[3].toDoubleOrNull() ?: close
        val change = close - open
        return ParseResult.Success(
            StockQuote(
                symbol = symbol.uppercase(),
                price = close,
                change = change,
                changePercent = computeChangePercent(close, open),
                open = open,
                high = cols[4].toDoubleOrNull(),
                low = cols[5].toDoubleOrNull(),
                previousClose = open,
                volume = cols.getOrNull(7)?.toLongOrNull(),
                source = ProviderId.STOOQ,
                timestampMs = nowMs
            )
        )
    }

    fun parseFinnhubWebSocketTrades(message: String): List<LiveTradeTick> {
        return runCatching {
            val json = JSONObject(message)
            if (json.optString("type") != "trade") return emptyList()
            val data = json.optJSONArray("data") ?: return emptyList()
            val ticks = ArrayList<LiveTradeTick>(data.length())
            for (i in 0 until data.length()) {
                val item = data.getJSONObject(i)
                val sym = item.optString("s").trim().uppercase()
                val price = item.optDouble("p", 0.0)
                val ts = item.optLong("t", System.currentTimeMillis())
                if (sym.isNotEmpty() && price > 0.0 && !price.isNaN()) {
                    ticks.add(LiveTradeTick(sym, price, ts))
                }
            }
            ticks
        }.getOrDefault(emptyList())
    }

    fun computeChangePercent(current: Double, previous: Double): Double {
        if (previous <= 0.0 || current.isNaN() || previous.isNaN()) return 0.0
        return ((current - previous) / previous) * 100.0
    }

    fun parseFinnhubMarketStatus(
        statusJson: String,
        holidayJson: String? = null,
        nowMs: Long = System.currentTimeMillis(),
        displayZone: ZoneId = ZoneId.systemDefault()
    ): MarketStatus? = runCatching {
        val json = JSONObject(statusJson)
        if (json.has("error")) return null
        val isOpen = json.optBoolean("isOpen", false)
        val rawSession = json.optString("session", "").trim().lowercase(Locale.US)
        val holidayName = json.optString("holiday", "").takeIf { it.isNotBlank() && it != "null" }
        val tzName = json.optString("timezone", "America/New_York").ifBlank { "America/New_York" }
        val exchangeZone = runCatching { ZoneId.of(tzName) }.getOrDefault(ZoneId.of("America/New_York"))

        val holidays = parseFinnhubHolidayMap(holidayJson)
        val nowExchange = Instant.ofEpochMilli(nowMs).atZone(exchangeZone)

        val sessionLabel = when {
            isOpen || rawSession == "regular" -> "MKT OPEN"
            rawSession.contains("pre") -> "PRE-MKT"
            rawSession.contains("post") -> "AFTER HRS"
            else -> "MKT CLOSED"
        }

        val detailLabel = if (isOpen || rawSession == "regular") {
            val todaySchedule = holidays[nowExchange.toLocalDate()]
            val closeLocalTime = parseCloseTime(todaySchedule?.tradingHour) ?: LocalTime.of(16, 0)
            val closeInstant = nowExchange.toLocalDate().atTime(closeLocalTime).atZone(exchangeZone).toInstant()
            "Closes ${formatLocalMarketTime(closeInstant, nowMs, displayZone)}"
        } else {
            val nextOpen = findNextMarketOpen(nowExchange, holidays, !holidayName.isNullOrBlank())
            val openTime = formatLocalMarketTime(nextOpen.toInstant(), nowMs, displayZone)
            if (!holidayName.isNullOrBlank()) "$holidayName • Opens $openTime" else "Opens $openTime"
        }

        MarketStatus(
            isOpen = isOpen || rawSession == "regular",
            sessionLabel = sessionLabel,
            detailLabel = detailLabel,
            holidayName = holidayName,
            source = ProviderId.FINNHUB,
            updatedAtMs = nowMs
        )
    }.getOrNull()

    fun parseYahooMarketStatus(
        yahooChartJson: String,
        nowMs: Long = System.currentTimeMillis(),
        displayZone: ZoneId = ZoneId.systemDefault()
    ): MarketStatus? = runCatching {
        val json = JSONObject(yahooChartJson)
        val result = json.optJSONObject("chart")?.optJSONArray("result")?.optJSONObject(0) ?: return null
        val meta = result.optJSONObject("meta") ?: return null
        val trading = meta.optJSONObject("currentTradingPeriod") ?: return null
        val regular = trading.optJSONObject("regular") ?: return null
        val pre = trading.optJSONObject("pre")
        val post = trading.optJSONObject("post")

        val regStartSec = regular.optLong("start", -1L)
        val regEndSec = regular.optLong("end", -1L)
        if (regStartSec <= 0L || regEndSec <= 0L) return null

        val nowSec = nowMs / 1000L
        val isOpen = nowSec in regStartSec until regEndSec
        val isPre = pre != null && nowSec in pre.optLong("start", 0L) until regStartSec
        val isPost = post != null && nowSec in regEndSec until post.optLong("end", 0L)

        val exchangeZone = ZoneId.of("America/New_York")
        val nowExchange = Instant.ofEpochMilli(nowMs).atZone(exchangeZone)

        val sessionLabel = when {
            isOpen -> "MKT OPEN"
            isPre -> "PRE-MKT"
            isPost -> "AFTER HRS"
            else -> "MKT CLOSED"
        }

        val detailLabel = if (isOpen) {
            val closeInstant = Instant.ofEpochSecond(regEndSec)
            "Closes ${formatLocalMarketTime(closeInstant, nowMs, displayZone)}"
        } else {
            val openInstant = if (nowSec < regStartSec) {
                Instant.ofEpochSecond(regStartSec)
            } else {
                findNextMarketOpen(nowExchange, emptyMap(), todayClosed = false).toInstant()
            }
            "Opens ${formatLocalMarketTime(openInstant, nowMs, displayZone)}"
        }

        MarketStatus(
            isOpen = isOpen,
            sessionLabel = sessionLabel,
            detailLabel = detailLabel,
            source = ProviderId.YAHOO_FINANCE,
            updatedAtMs = nowMs
        )
    }.getOrNull()

    private data class HolidayEntry(val name: String, val tradingHour: String)

    private fun parseFinnhubHolidayMap(holidayJson: String?): Map<LocalDate, HolidayEntry> {
        if (holidayJson.isNullOrBlank()) return emptyMap()
        return runCatching {
            val arr = JSONObject(holidayJson).optJSONArray("data") ?: return emptyMap()
            val map = HashMap<LocalDate, HolidayEntry>()
            for (i in 0 until arr.length()) {
                val item = arr.getJSONObject(i)
                val dateStr = item.optString("atDate", "")
                val date = runCatching { LocalDate.parse(dateStr) }.getOrNull() ?: continue
                map[date] = HolidayEntry(
                    name = item.optString("eventName", "Holiday"),
                    tradingHour = item.optString("tradingHour", "")
                )
            }
            map
        }.getOrDefault(emptyMap())
    }

    private fun parseOpenTime(tradingHour: String?): LocalTime? {
        if (tradingHour.isNullOrBlank() || !tradingHour.contains("-")) return null
        val start = tradingHour.substringBefore("-").trim()
        return runCatching { LocalTime.parse(start) }.getOrNull()
    }

    private fun parseCloseTime(tradingHour: String?): LocalTime? {
        if (tradingHour.isNullOrBlank() || !tradingHour.contains("-")) return null
        val end = tradingHour.substringAfter("-").trim()
        return runCatching { LocalTime.parse(end) }.getOrNull()
    }

    private fun findNextMarketOpen(
        nowExchange: ZonedDateTime,
        holidays: Map<LocalDate, HolidayEntry>,
        todayClosed: Boolean
    ): ZonedDateTime {
        var date = nowExchange.toLocalDate()
        val openTodayTime = parseOpenTime(holidays[date]?.tradingHour) ?: LocalTime.of(9, 30)
        val isWeekday = date.dayOfWeek != DayOfWeek.SATURDAY && date.dayOfWeek != DayOfWeek.SUNDAY
        val isFullHolidayToday = holidays[date]?.let { it.tradingHour.isBlank() } ?: false

        if (isWeekday && !todayClosed && !isFullHolidayToday && nowExchange.toLocalTime().isBefore(openTodayTime)) {
            return date.atTime(openTodayTime).atZone(nowExchange.zone)
        }

        for (offset in 1..10) {
            date = nowExchange.toLocalDate().plusDays(offset.toLong())
            if (date.dayOfWeek == DayOfWeek.SATURDAY || date.dayOfWeek == DayOfWeek.SUNDAY) continue
            val holiday = holidays[date]
            if (holiday != null && holiday.tradingHour.isBlank()) continue
            val openTime = parseOpenTime(holiday?.tradingHour) ?: LocalTime.of(9, 30)
            return date.atTime(openTime).atZone(nowExchange.zone)
        }
        return nowExchange.toLocalDate().plusDays(1).atTime(LocalTime.of(9, 30)).atZone(nowExchange.zone)
    }

    private fun formatLocalMarketTime(
        instant: Instant,
        nowMs: Long,
        displayZone: ZoneId
    ): String {
        val localZdt = instant.atZone(displayZone)
        val todayDisplayDate = Instant.ofEpochMilli(nowMs).atZone(displayZone).toLocalDate()
        val timeFmt = DateTimeFormatter.ofPattern("h:mm a", Locale.US)
        val dayFmt = DateTimeFormatter.ofPattern("EEE h:mm a", Locale.US)
        return if (localZdt.toLocalDate() == todayDisplayDate) {
            localZdt.format(timeFmt)
        } else {
            localZdt.format(dayFmt)
        }
    }

    private fun JSONObject.optPositive(key: String): Double? {
        if (!has(key) || isNull(key)) return null
        val v = optDouble(key, Double.NaN)
        return if (v.isNaN() || v <= 0.0) null else v
    }
}
