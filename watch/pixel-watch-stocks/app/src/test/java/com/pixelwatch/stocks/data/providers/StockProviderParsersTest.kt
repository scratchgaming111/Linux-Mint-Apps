package com.pixelwatch.stocks.data.providers

import com.pixelwatch.stocks.data.ProviderId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class StockProviderParsersTest {

    @Test
    fun parsesFinnhubQuote() {
        val json = """{"c":234.56,"d":3.12,"dp":1.35,"h":236.0,"l":231.2,"o":232.0,"pc":231.44}"""
        val res = StockProviderParsers.parseResponse(ProviderId.FINNHUB, "AAPL", json, 1000L)
        assertTrue(res is ParseResult.Success)
        val q = (res as ParseResult.Success).quote
        assertEquals("AAPL", q.symbol)
        assertEquals(234.56, q.price, 0.001)
        assertEquals(3.12, q.change, 0.001)
        assertEquals(1.35, q.changePercent, 0.001)
        assertEquals(ProviderId.FINNHUB, q.source)
    }

    @Test
    fun parsesTwelveDataQuote() {
        val json = """
            {
              "symbol":"NVDA",
              "name":"NVIDIA Corp",
              "open":"135.00",
              "high":"140.50",
              "low":"134.10",
              "close":"139.25",
              "volume":"41200500",
              "previous_close":"136.00",
              "change":"3.25",
              "percent_change":"2.39"
            }
        """.trimIndent()
        val res = StockProviderParsers.parseResponse(ProviderId.TWELVE_DATA, "NVDA", json, 1000L)
        assertTrue(res is ParseResult.Success)
        val q = (res as ParseResult.Success).quote
        assertEquals("NVDA", q.symbol)
        assertEquals("NVIDIA Corp", q.name)
        assertEquals(139.25, q.price, 0.001)
        assertEquals(41200500L, q.volume)
        assertEquals(ProviderId.TWELVE_DATA, q.source)
    }

    @Test
    fun parsesAlphaVantageRateLimitAsRateLimited() {
        val json = """{"Note":"Thank you for using Alpha Vantage! Our standard API rate limit is 25 requests per day."}"""
        val res = StockProviderParsers.parseResponse(ProviderId.ALPHA_VANTAGE, "MSFT", json, 1000L)
        assertTrue(res is ParseResult.RateLimited)
    }

    @Test
    fun parsesAlphaVantageGlobalQuote() {
        val json = """
            {
              "Global Quote": {
                "01. symbol": "MSFT",
                "02. open": "420.00",
                "03. high": "425.00",
                "04. low": "419.00",
                "05. price": "424.10",
                "06. volume": "18200300",
                "08. previous close": "421.00",
                "09. change": "3.10",
                "10. change percent": "0.7363%"
              }
            }
        """.trimIndent()
        val res = StockProviderParsers.parseResponse(ProviderId.ALPHA_VANTAGE, "MSFT", json, 1000L)
        assertTrue(res is ParseResult.Success)
        val q = (res as ParseResult.Success).quote
        assertEquals(424.10, q.price, 0.001)
        assertEquals(0.7363, q.changePercent, 0.001)
    }

    @Test
    fun parsesFmpPolygonTiingoAndMarketstack() {
        val fmpJson = """[{"symbol":"GOOGL","name":"Alphabet Inc.","price":192.4,"change":2.1,"changePercentage":1.10,"dayLow":190.1,"dayHigh":193.0,"open":190.5,"previousClose":190.3,"volume":22000100}]"""
        val fmp = StockProviderParsers.parseResponse(ProviderId.FMP, "GOOGL", fmpJson, 1000L) as ParseResult.Success
        assertEquals(192.4, fmp.quote.price, 0.001)

        val polyJson = """{"status":"OK","results":[{"o":240.0,"h":246.0,"l":239.0,"c":245.5,"v":5000000}]}"""
        val poly = StockProviderParsers.parseResponse(ProviderId.POLYGON, "TSLA", polyJson, 1000L) as ParseResult.Success
        assertEquals(245.5, poly.quote.price, 0.001)

        val tiingoJson = """[{"ticker":"SPY","tngoLast":598.2,"prevClose":595.0,"open":596.0,"high":599.0,"low":594.5,"volume":31000000}]"""
        val tiingo = StockProviderParsers.parseResponse(ProviderId.TIINGO, "SPY", tiingoJson, 1000L) as ParseResult.Success
        assertEquals(598.2, tiingo.quote.price, 0.001)

        val mstackJson = """{"data":[{"symbol":"AMD","open":125.0,"high":128.0,"low":124.5,"close":127.5,"volume":12000000.0}]}"""
        val mstack = StockProviderParsers.parseResponse(ProviderId.MARKETSTACK, "AMD", mstackJson, 1000L) as ParseResult.Success
        assertEquals(127.5, mstack.quote.price, 0.001)
    }

    @Test
    fun parsesYahooChartAndSparkline() {
        val json = """
            {
              "chart": {
                "result": [{
                  "meta": {
                    "symbol": "AAPL",
                    "shortName": "Apple Inc.",
                    "regularMarketPrice": 248.15,
                    "chartPreviousClose": 245.00,
                    "regularMarketDayHigh": 249.00,
                    "regularMarketDayLow": 244.50,
                    "regularMarketVolume": 38900000
                  },
                  "indicators": {
                    "quote": [{
                      "close": [245.1, null, 246.4, 247.0, 248.15]
                    }]
                  }
                }],
                "error": null
              }
            }
        """.trimIndent()
        val res = StockProviderParsers.parseResponse(ProviderId.YAHOO_FINANCE, "AAPL", json, 1000L)
        assertTrue(res is ParseResult.Success)
        val q = (res as ParseResult.Success).quote
        assertEquals(248.15, q.price, 0.001)
        assertEquals(listOf(245.1, 246.4, 247.0, 248.15), q.sparkline)
        assertEquals("Apple Inc.", q.name)
    }

    @Test
    fun parsesStooqCsvAndFinnhubWebSocketTrades() {
        val csv = """
            Symbol,Date,Time,Open,High,Low,Close,Volume
            AAPL.US,2026-12-17,21:00:00,245.0,249.0,244.0,247.5,1234567
        """.trimIndent()
        val res = StockProviderParsers.parseResponse(ProviderId.STOOQ, "AAPL", csv, 1000L)
        assertTrue(res is ParseResult.Success)
        assertEquals(247.5, (res as ParseResult.Success).quote.price, 0.001)

        val wsMsg = """{"type":"trade","data":[{"s":"AAPL","p":248.99,"t":1700000000000,"v":5}]}"""
        val ticks = StockProviderParsers.parseFinnhubWebSocketTrades(wsMsg)
        assertEquals(1, ticks.size)
        assertEquals("AAPL", ticks[0].symbol)
        assertEquals(248.99, ticks[0].price, 0.001)
    }
}
