package com.pixelwatch.stocks.data

import android.content.Context
import androidx.wear.tiles.TileService
import com.pixelwatch.stocks.data.providers.FinnhubWebSocketClient
import com.pixelwatch.stocks.data.providers.MultiSourceQuoteClient
import com.pixelwatch.stocks.data.providers.StockProviderParsers
import com.pixelwatch.stocks.tile.StockTileService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit

data class StockUiState(
    val watchlist: List<String> = emptyList(),
    val quotes: Map<String, StockQuote> = emptyMap(),
    val marketStatus: MarketStatus? = null,
    val providerHealth: List<ProviderHealthState> = emptyList(),
    val webSocketState: WebSocketState = WebSocketState.DISCONNECTED,
    val isRefreshing: Boolean = false,
    val lastRefreshMs: Long? = null,
    val lastError: String? = null
)

class StockRepository private constructor(
    private val appContext: Context,
    private val config: ProviderConfig,
    private val store: StockPrefsStore
) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val httpClient = MultiSourceQuoteClient.defaultOkHttpClient()
    private val quoteClient = MultiSourceQuoteClient(config, httpClient)
    private val wsClient = FinnhubWebSocketClient(
        apiKey = config.finnhubApiKey,
        enabled = config.enableFinnhubWs,
        httpClient = httpClient,
        scope = scope
    )

    private val _uiState = MutableStateFlow(
        StockUiState(
            watchlist = store.loadWatchlist(config.defaultWatchlist),
            quotes = store.loadQuotesSnapshot(),
            marketStatus = store.loadMarketStatus(),
            providerHealth = quoteClient.snapshotHealth()
        )
    )
    val uiState: StateFlow<StockUiState> = _uiState.asStateFlow()

    private var pollingJob: Job? = null

    init {
        scope.launch {
            wsClient.state.collect { wsState ->
                _uiState.update { it.copy(webSocketState = wsState) }
            }
        }
        scope.launch {
            wsClient.ticks.collect { tick ->
                applyLiveTick(tick)
            }
        }
    }

    fun onAppForeground() {
        val symbols = _uiState.value.watchlist
        wsClient.start(symbols)
        startPolling()
    }

    fun onAppBackground() {
        pollingJob?.cancel()
        pollingJob = null
        wsClient.stop()
        store.saveQuotesSnapshot(_uiState.value.quotes)
    }

    private fun startPolling() {
        pollingJob?.cancel()
        pollingJob = scope.launch {
            while (isActive) {
                refreshAll()
                delay(recommendedPollDelayMs(_uiState.value.webSocketState, config.pollIntervalSeconds))
            }
        }
    }

    fun triggerRefresh() {
        scope.launch {
            refreshAll()
        }
    }

    suspend fun refreshAll() {
        val symbols = _uiState.value.watchlist
        if (symbols.isEmpty()) return

        _uiState.update { it.copy(isRefreshing = true, lastError = null) }
        val semaphore = Semaphore(3)
        var anySuccess = false
        var firstFailure: String? = null

        val currentMarketStatus = _uiState.value.marketStatus
        val shouldRefreshMarketStatus = currentMarketStatus == null ||
            (System.currentTimeMillis() - currentMarketStatus.updatedAtMs) >= 60_000L

        val (results, fetchedMarketStatus) = coroutineScope {
            val quoteDeferred = symbols.map { symbol ->
                async {
                    semaphore.withPermit {
                        val existingSpark = _uiState.value.quotes[symbol]?.sparkline ?: emptyList()
                        symbol to quoteClient.fetchQuoteWithFailover(symbol, existingSpark)
                    }
                }
            }
            val marketDeferred = if (shouldRefreshMarketStatus) {
                async { quoteClient.fetchMarketStatus() }
            } else null

            quoteDeferred.awaitAll() to marketDeferred?.await()
        }

        _uiState.update { state ->
            val nextQuotes = state.quotes.toMutableMap()
            results.forEach { (symbol, result) ->
                result.onSuccess { quote ->
                    anySuccess = true
                    val prev = nextQuotes[symbol]
                    val mergedSpark = if (quote.sparkline.isNotEmpty()) quote.sparkline else prev?.sparkline.orEmpty()
                    nextQuotes[symbol] = quote.copy(
                        sparkline = mergedSpark,
                        isStreamingLive = state.webSocketState == WebSocketState.CONNECTED &&
                            quote.source == ProviderId.FINNHUB
                    )
                }.onFailure { err ->
                    if (firstFailure == null) firstFailure = err.message
                }
            }
            val nextMarketStatus = fetchedMarketStatus ?: state.marketStatus
            state.copy(
                quotes = nextQuotes,
                marketStatus = nextMarketStatus,
                providerHealth = quoteClient.snapshotHealth(),
                isRefreshing = false,
                lastRefreshMs = if (anySuccess) System.currentTimeMillis() else state.lastRefreshMs,
                lastError = if (!anySuccess) firstFailure else null
            )
        }

        store.saveQuotesSnapshot(_uiState.value.quotes)
        store.saveMarketStatus(_uiState.value.marketStatus)
        requestTileUpdate()
    }

    fun addSymbol(rawSymbol: String) {
        val symbol = rawSymbol.trim().uppercase()
        if (symbol.isEmpty()) return
        val current = _uiState.value.watchlist
        if (current.contains(symbol)) return
        val updated = listOf(symbol) + current
        store.saveWatchlist(updated)
        _uiState.update { it.copy(watchlist = updated) }
        wsClient.updateSymbols(updated)
        scope.launch {
            val res = quoteClient.fetchQuoteWithFailover(symbol)
            res.onSuccess { quote ->
                _uiState.update { state ->
                    val nextQuotes = state.quotes.toMutableMap()
                    nextQuotes[symbol] = quote
                    state.copy(
                        quotes = nextQuotes,
                        providerHealth = quoteClient.snapshotHealth(),
                        lastRefreshMs = System.currentTimeMillis()
                    )
                }
                store.saveQuotesSnapshot(_uiState.value.quotes)
                requestTileUpdate()
            }
        }
    }

    fun removeSymbol(symbol: String) {
        val target = symbol.trim().uppercase()
        val updated = _uiState.value.watchlist.filterNot { it == target }
        if (updated.isEmpty()) return
        store.saveWatchlist(updated)
        _uiState.update { state ->
            state.copy(
                watchlist = updated,
                quotes = state.quotes - target
            )
        }
        wsClient.updateSymbols(updated)
        store.saveQuotesSnapshot(_uiState.value.quotes)
        requestTileUpdate()
    }

    fun fetchSnapshotForTileBlocking(): List<StockQuote> {
        val symbols = _uiState.value.watchlist
        val cached = _uiState.value.quotes
        return symbols.mapNotNull { cached[it] }
    }

    suspend fun refreshTopForTile(limit: Int = 4): List<StockQuote> {
        val symbols = store.loadWatchlist(config.defaultWatchlist).take(limit)
        val cached = store.loadQuotesSnapshot().toMutableMap()
        coroutineScope {
            symbols.map { sym ->
                async {
                    quoteClient.fetchQuoteWithFailover(sym, cached[sym]?.sparkline.orEmpty())
                        .onSuccess { q -> cached[sym] = q }
                }
            }.awaitAll()
        }
        store.saveQuotesSnapshot(cached)
        _uiState.update { it.copy(quotes = it.quotes + cached, providerHealth = quoteClient.snapshotHealth()) }
        return symbols.mapNotNull { cached[it] }
    }

    private fun applyLiveTick(tick: LiveTradeTick) {
        _uiState.update { state ->
            if (!state.watchlist.contains(tick.symbol)) return@update state
            val existing = state.quotes[tick.symbol]
            val prevClose = existing?.previousClose ?: existing?.open ?: tick.price
            val change = tick.price - prevClose
            val pct = StockProviderParsers.computeChangePercent(tick.price, prevClose)
            val updatedSpark = if (existing != null) {
                (existing.sparkline + tick.price).takeLast(40)
            } else {
                listOf(tick.price)
            }
            val updatedQuote = (existing ?: StockQuote(
                symbol = tick.symbol,
                price = tick.price,
                change = 0.0,
                changePercent = 0.0,
                source = ProviderId.FINNHUB
            )).copy(
                price = tick.price,
                change = change,
                changePercent = pct,
                high = existing?.high?.let { maxOf(it, tick.price) } ?: tick.price,
                low = existing?.low?.let { minOf(it, tick.price) } ?: tick.price,
                sparkline = updatedSpark,
                source = ProviderId.FINNHUB,
                isStreamingLive = true,
                timestampMs = tick.timestampMs
            )
            state.copy(
                quotes = state.quotes + (tick.symbol to updatedQuote),
                lastRefreshMs = tick.timestampMs
            )
        }
    }

    private fun requestTileUpdate() {
        runCatching {
            TileService.getUpdater(appContext).requestUpdate(StockTileService::class.java)
        }
    }

    companion object {
        fun recommendedPollDelayMs(wsState: WebSocketState, basePollSeconds: Int): Long {
            val seconds = if (wsState == WebSocketState.CONNECTED) {
                maxOf(basePollSeconds * 4, 60)
            } else {
                basePollSeconds
            }
            return seconds * 1000L
        }

        @Volatile
        private var instance: StockRepository? = null

        fun getInstance(context: Context): StockRepository {
            return instance ?: synchronized(this) {
                instance ?: StockRepository(
                    appContext = context.applicationContext,
                    config = ProviderConfig.fromBuildConfig(),
                    store = StockPrefsStore(context.applicationContext)
                ).also { instance = it }
            }
        }
    }
}
