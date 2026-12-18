package com.pixelwatch.stocks.ui

import com.pixelwatch.stocks.data.ProviderHealthState
import com.pixelwatch.stocks.data.ProviderId
import com.pixelwatch.stocks.data.ProviderStatus
import com.pixelwatch.stocks.data.StockRepository
import com.pixelwatch.stocks.data.WebSocketState
import org.junit.Assert.assertEquals
import org.junit.Test

class SourcesAndPollingTest {

    @Test
    fun selectsOnlyTwoApiKeyProvidersForScreen() {
        val allProviders = ProviderId.ordered.map { id ->
            ProviderHealthState(
                provider = id,
                hasApiKey = id.requiresApiKey,
                status = if (id == ProviderId.FINNHUB) ProviderStatus.ACTIVE else ProviderStatus.STANDBY
            )
        }
        val selected = selectTwoApiKeyProviders(allProviders)
        assertEquals(2, selected.size)
        assertEquals(ProviderId.FINNHUB, selected[0].provider)
        assertEquals(ProviderId.TWELVE_DATA, selected[1].provider)
    }

    @Test
    fun showsActiveBackupWhenFinnhubFailsOver() {
        val allProviders = ProviderId.ordered.map { id ->
            val status = when (id) {
                ProviderId.FINNHUB -> ProviderStatus.RATE_LIMITED
                ProviderId.ALPHA_VANTAGE -> ProviderStatus.ACTIVE
                else -> ProviderStatus.STANDBY
            }
            ProviderHealthState(provider = id, hasApiKey = id.requiresApiKey, status = status)
        }
        val selected = selectTwoApiKeyProviders(allProviders)
        assertEquals(2, selected.size)
        assertEquals(ProviderId.FINNHUB, selected[0].provider)
        assertEquals(ProviderId.ALPHA_VANTAGE, selected[1].provider)
    }

    @Test
    fun adaptivePollingSlowsRestWhenWebSocketConnected() {
        assertEquals(15_000L, StockRepository.recommendedPollDelayMs(WebSocketState.DISCONNECTED, 15))
        assertEquals(60_000L, StockRepository.recommendedPollDelayMs(WebSocketState.CONNECTED, 15))
    }
}
