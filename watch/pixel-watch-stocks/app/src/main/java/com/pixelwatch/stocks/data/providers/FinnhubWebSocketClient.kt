package com.pixelwatch.stocks.data.providers

import com.pixelwatch.stocks.data.LiveTradeTick
import com.pixelwatch.stocks.data.WebSocketState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject

class FinnhubWebSocketClient(
    private val apiKey: String,
    private val enabled: Boolean,
    private val httpClient: OkHttpClient,
    private val scope: CoroutineScope,
    private val wsBaseUrl: String = "wss://ws.finnhub.io"
) {
    private val _state = MutableStateFlow(WebSocketState.DISCONNECTED)
    val state: StateFlow<WebSocketState> = _state.asStateFlow()

    private val _ticks = MutableSharedFlow<LiveTradeTick>(extraBufferCapacity = 64)
    val ticks: SharedFlow<LiveTradeTick> = _ticks.asSharedFlow()

    private var webSocket: WebSocket? = null
    private var subscribedSymbols: Set<String> = emptySet()
    private var reconnectJob: Job? = null
    private var reconnectAttempts = 0
    private var started = false

    fun start(symbols: List<String>) {
        subscribedSymbols = symbols.map { it.trim().uppercase() }.filter { it.isNotEmpty() }.toSet()
        if (!enabled || apiKey.isBlank()) {
            _state.value = WebSocketState.DISCONNECTED
            return
        }
        started = true
        if (webSocket == null) {
            connect()
        } else {
            sendSubscriptions(subscribedSymbols)
        }
    }

    fun updateSymbols(symbols: List<String>) {
        val next = symbols.map { it.trim().uppercase() }.filter { it.isNotEmpty() }.toSet()
        val removed = subscribedSymbols - next
        val added = next - subscribedSymbols
        subscribedSymbols = next
        val ws = webSocket ?: return
        removed.forEach { sym ->
            ws.send(JSONObject().put("type", "unsubscribe").put("symbol", sym).toString())
        }
        added.forEach { sym ->
            ws.send(JSONObject().put("type", "subscribe").put("symbol", sym).toString())
        }
    }

    fun stop() {
        started = false
        reconnectJob?.cancel()
        reconnectJob = null
        webSocket?.close(1000, "App paused")
        webSocket = null
        _state.value = WebSocketState.DISCONNECTED
    }

    private fun connect() {
        if (!started || apiKey.isBlank()) return
        _state.value = WebSocketState.CONNECTING
        val request = Request.Builder()
            .url("$wsBaseUrl?token=${StockProviderParsers.encode(apiKey)}")
            .build()

        webSocket = httpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                reconnectAttempts = 0
                _state.value = WebSocketState.CONNECTED
                sendSubscriptions(subscribedSymbols)
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val parsed = StockProviderParsers.parseFinnhubWebSocketTrades(text)
                parsed.forEach { tick ->
                    _ticks.tryEmit(tick)
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                this@FinnhubWebSocketClient.webSocket = null
                _state.value = WebSocketState.ERROR
                scheduleReconnect()
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                this@FinnhubWebSocketClient.webSocket = null
                _state.value = WebSocketState.DISCONNECTED
                if (started) scheduleReconnect()
            }
        })
    }

    private fun sendSubscriptions(symbols: Set<String>) {
        val ws = webSocket ?: return
        symbols.forEach { sym ->
            ws.send(JSONObject().put("type", "subscribe").put("symbol", sym).toString())
        }
    }

    private fun scheduleReconnect() {
        if (!started) return
        reconnectJob?.cancel()
        reconnectJob = scope.launch {
            val backoffMs = (2000L * (1 shl reconnectAttempts.coerceAtMost(4))).coerceAtMost(30_000L)
            reconnectAttempts++
            delay(backoffMs)
            if (started && webSocket == null) {
                connect()
            }
        }
    }
}
