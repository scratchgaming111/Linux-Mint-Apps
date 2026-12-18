package com.pixelwatch.stocks.data.providers

import com.pixelwatch.stocks.data.ProviderId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime

class MarketStatusParserTest {

    private val nyZone = ZoneId.of("America/New_York")

    @Test
    fun parsesFinnhubOpenAndEarlyCloseHoliday() {
        // Thursday 2026-12-24 10:30 AM ET with early close 09:30-13:00
        val nowMs = ZonedDateTime.of(2026, 12, 24, 10, 30, 0, 0, nyZone).toInstant().toEpochMilli()
        val statusJson = """{"exchange":"US","holiday":null,"isOpen":true,"session":"regular","timezone":"America/New_York"}"""
        val holidayJson = """{"data":[{"eventName":"Christmas Eve","atDate":"2026-12-24","tradingHour":"09:30-13:00"}]}"""

        val res = StockProviderParsers.parseFinnhubMarketStatus(statusJson, holidayJson, nowMs, nyZone)
        assertNotNull(res)
        assertTrue(res!!.isOpen)
        assertEquals("MKT OPEN", res.sessionLabel)
        assertEquals("Closes 1:00 PM", res.detailLabel)
        assertEquals(ProviderId.FINNHUB, res.source)
    }

    @Test
    fun parsesFinnhubClosedAndSkipsWeekendAndHoliday() {
        // Friday 2026-12-18 5:30 PM ET -> next open is Monday Dec 21 9:30 AM ET
        val nowMs = ZonedDateTime.of(2026, 12, 18, 17, 30, 0, 0, nyZone).toInstant().toEpochMilli()
        val statusJson = """{"exchange":"US","holiday":null,"isOpen":false,"session":"post-market","timezone":"America/New_York"}"""

        val res = StockProviderParsers.parseFinnhubMarketStatus(statusJson, null, nowMs, nyZone)
        assertNotNull(res)
        assertFalse(res!!.isOpen)
        assertEquals("AFTER HRS", res.sessionLabel)
        assertEquals("Opens Mon 9:30 AM", res.detailLabel)
    }

    @Test
    fun parsesYahooTradingPeriodsForOpenAndClosedSessions() {
        val regStart = ZonedDateTime.of(2026, 12, 17, 9, 30, 0, 0, nyZone).toEpochSecond()
        val regEnd = ZonedDateTime.of(2026, 12, 17, 16, 0, 0, 0, nyZone).toEpochSecond()
        val preStart = ZonedDateTime.of(2026, 12, 17, 4, 0, 0, 0, nyZone).toEpochSecond()
        val postEnd = ZonedDateTime.of(2026, 12, 17, 20, 0, 0, 0, nyZone).toEpochSecond()

        val yahooJson = """
            {
              "chart": {
                "result": [{
                  "meta": {
                    "currentTradingPeriod": {
                      "pre": {"start": $preStart, "end": $regStart},
                      "regular": {"start": $regStart, "end": $regEnd},
                      "post": {"start": $regEnd, "end": $postEnd}
                    }
                  }
                }]
              }
            }
        """.trimIndent()

        // During regular session (11:00 AM ET)
        val openMs = ZonedDateTime.of(2026, 12, 17, 11, 0, 0, 0, nyZone).toInstant().toEpochMilli()
        val openStatus = StockProviderParsers.parseYahooMarketStatus(yahooJson, openMs, nyZone)!!
        assertTrue(openStatus.isOpen)
        assertEquals("MKT OPEN", openStatus.sessionLabel)
        assertEquals("Closes 4:00 PM", openStatus.detailLabel)

        // During pre-market (8:15 AM ET)
        val preMs = ZonedDateTime.of(2026, 12, 17, 8, 15, 0, 0, nyZone).toInstant().toEpochMilli()
        val preStatus = StockProviderParsers.parseYahooMarketStatus(yahooJson, preMs, nyZone)!!
        assertFalse(preStatus.isOpen)
        assertEquals("PRE-MKT", preStatus.sessionLabel)
        assertEquals("Opens 9:30 AM", preStatus.detailLabel)
    }
}
