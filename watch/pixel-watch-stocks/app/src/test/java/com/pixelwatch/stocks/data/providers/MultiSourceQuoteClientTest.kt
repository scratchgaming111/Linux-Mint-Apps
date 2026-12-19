package com.pixelwatch.stocks.data.providers

import com.pixelwatch.stocks.data.ProviderConfig
import com.pixelwatch.stocks.data.ProviderId
import com.pixelwatch.stocks.data.ProviderStatus
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class MultiSourceQuoteClientTest {

    private lateinit var finnhubServer: MockWebServer
    private lateinit var twelveDataServer: MockWebServer
    private lateinit var yahooServer: MockWebServer

    @Before
    fun setUp() {
        finnhubServer = MockWebServer()
        twelveDataServer = MockWebServer()
        yahooServer = MockWebServer()
        finnhubServer.start()
        twelveDataServer.start()
        yahooServer.start()
    }

    @After
    fun tearDown() {
        finnhubServer.shutdown()
        twelveDataServer.shutdown()
        yahooServer.shutdown()
    }

    @Test
    fun usesFinnhubAsMainAndEnrichesSparklineFromYahoo() = runTest {
        finnhubServer.enqueue(
            MockResponse().setBody("""{"c":250.0,"d":5.0,"dp":2.04,"h":251.0,"l":246.0,"o":246.5,"pc":245.0}""")
        )
        yahooServer.enqueue(
            MockResponse().setBody(
                """{"chart":{"result":[{"meta":{"regularMarketPrice":250.0,"chartPreviousClose":245.0},"indicators":{"quote":[{"close":[245.5,247.0,250.0]}]}}],"error":null}}"""
            )
        )

        val client = MultiSourceQuoteClient(
            config = ProviderConfig(
                finnhubApiKey = "test-finnhub",
                twelveDataApiKey = "test-twelve",
                enablePublicKeylessFallback = true
            ),
            baseUrls = mapOf(
                ProviderId.FINNHUB to finnhubServer.url("").toString().trimEnd('/'),
                ProviderId.TWELVE_DATA to twelveDataServer.url("").toString().trimEnd('/'),
                ProviderId.YAHOO_FINANCE to yahooServer.url("").toString().trimEnd('/')
            )
        )

        val res = client.fetchQuoteWithFailover("AAPL")
        assertTrue(res.isSuccess)
        val quote = res.getOrThrow()
        assertEquals(ProviderId.FINNHUB, quote.source)
        assertEquals(250.0, quote.price, 0.001)
        assertEquals(listOf(245.5, 247.0, 250.0), quote.sparkline)
        assertEquals(0, twelveDataServer.requestCount)
    }

    @Test
    fun failsOverToBackupProviderWhenFinnhubRateLimits() = runTest {
        finnhubServer.enqueue(MockResponse().setResponseCode(429).setBody("""{"error":"API limit"}"""))
        twelveDataServer.enqueue(
            MockResponse().setBody("""{"symbol":"NVDA","close":"140.50","previous_close":"138.00","change":"2.50","percent_change":"1.81"}""")
        )
        yahooServer.enqueue(
            MockResponse().setBody(
                """{"chart":{"result":[{"meta":{"regularMarketPrice":140.5,"chartPreviousClose":138.0},"indicators":{"quote":[{"close":[138.2,140.5]}]}}],"error":null}}"""
            )
        )

        var now = 10_000L
        val client = MultiSourceQuoteClient(
            config = ProviderConfig(
                finnhubApiKey = "test-finnhub",
                twelveDataApiKey = "test-twelve",
                enablePublicKeylessFallback = true
            ),
            baseUrls = mapOf(
                ProviderId.FINNHUB to finnhubServer.url("").toString().trimEnd('/'),
                ProviderId.TWELVE_DATA to twelveDataServer.url("").toString().trimEnd('/'),
                ProviderId.YAHOO_FINANCE to yahooServer.url("").toString().trimEnd('/')
            ),
            clockMs = { now }
        )

        val res = client.fetchQuoteWithFailover("NVDA")
        assertTrue(res.isSuccess)
        assertEquals(ProviderId.TWELVE_DATA, res.getOrThrow().source)

        val health = client.snapshotHealth().associateBy { it.provider }
        assertEquals(ProviderStatus.RATE_LIMITED, health[ProviderId.FINNHUB]?.status)
        assertEquals(ProviderStatus.ACTIVE, health[ProviderId.TWELVE_DATA]?.status)
    }

    @Test
    fun usesKeylessYahooWhenAllEnvApiKeysAreBlank() = runTest {
        yahooServer.enqueue(
            MockResponse().setBody(
                """{"chart":{"result":[{"meta":{"regularMarketPrice":191.25,"chartPreviousClose":190.0},"indicators":{"quote":[{"close":[190.1,191.25]}]}}],"error":null}}"""
            )
        )

        val client = MultiSourceQuoteClient(
            config = ProviderConfig(enablePublicKeylessFallback = true),
            baseUrls = mapOf(
                ProviderId.YAHOO_FINANCE to yahooServer.url("").toString().trimEnd('/')
            )
        )

        val res = client.fetchQuoteWithFailover("GOOGL")
        assertTrue(res.isSuccess)
        assertEquals(ProviderId.YAHOO_FINANCE, res.getOrThrow().source)
        assertEquals(191.25, res.getOrThrow().price, 0.001)
    }
}
