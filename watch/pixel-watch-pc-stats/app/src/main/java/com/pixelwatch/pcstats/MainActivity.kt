package com.pixelwatch.pcstats

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private lateinit var prefs: StatsPrefs
    private val repository = StatsRepository()
    private val uiState = MutableStateFlow(
        StatsUiState(
            host = DEFAULT_HOST,
            intervalSeconds = DEFAULT_INTERVAL_SECONDS,
        )
    )
    private val refreshTrigger = MutableStateFlow(0L)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = StatsPrefs(applicationContext)

        applyHostOverride(intent)
        applyKeepScreenOn(prefs.keepScreenOn)

        uiState.value = StatsUiState(
            host = prefs.host,
            intervalSeconds = prefs.intervalSeconds,
            keepScreenOn = prefs.keepScreenOn,
        )

        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                var lastHandledTrigger = refreshTrigger.value
                while (true) {
                    pollOnce()
                    val waitMs = uiState.value.intervalSeconds * 1_000L
                    val stepMs = 100L
                    var elapsed = 0L
                    while (elapsed < waitMs) {
                        if (refreshTrigger.value != lastHandledTrigger) {
                            lastHandledTrigger = refreshTrigger.value
                            break
                        }
                        delay(stepMs)
                        elapsed += stepMs
                    }
                }
            }
        }

        setContent {
            val state by uiState.collectAsStateWithLifecycle()
            PcStatsApp(
                state = state,
                onManualRefresh = { triggerRefresh() },
                onCycleInterval = { cycleInterval() },
                onToggleKeepScreenOn = { toggleKeepScreenOn() },
                onSaveHost = { newHost -> saveHost(newHost) },
            )
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (applyHostOverride(intent)) {
            uiState.update {
                it.copy(
                    host = prefs.host,
                    connection = ConnectionState.CONNECTING,
                    errorMessage = null,
                    cpuHistory = emptyList(),
                    ramHistory = emptyList(),
                    netRxHistory = emptyList(),
                )
            }
            triggerRefresh()
        }
    }

    private fun applyHostOverride(intent: Intent?): Boolean {
        val overrideHost = intent?.getStringExtra("host")?.trim()
        if (!overrideHost.isNullOrEmpty()) {
            val normalized = normalizeHost(overrideHost)
            if (normalized != prefs.host) {
                prefs.host = normalized
                return true
            }
        }
        return false
    }

    private fun applyKeepScreenOn(enabled: Boolean) {
        if (enabled) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    private fun triggerRefresh() {
        refreshTrigger.value = refreshTrigger.value + 1L
    }

    private fun cycleInterval() {
        val next = when (prefs.intervalSeconds) {
            1 -> 2
            2 -> 5
            else -> 1
        }
        prefs.intervalSeconds = next
        uiState.update { it.copy(intervalSeconds = next) }
        triggerRefresh()
    }

    private fun toggleKeepScreenOn() {
        val next = !prefs.keepScreenOn
        prefs.keepScreenOn = next
        applyKeepScreenOn(next)
        uiState.update { it.copy(keepScreenOn = next) }
    }

    private fun saveHost(newHost: String) {
        val normalized = normalizeHost(newHost)
        prefs.host = normalized
        uiState.update {
            it.copy(
                host = normalized,
                connection = ConnectionState.CONNECTING,
                errorMessage = null,
                cpuHistory = emptyList(),
                ramHistory = emptyList(),
                netRxHistory = emptyList(),
            )
        }
        triggerRefresh()
    }

    private suspend fun pollOnce() {
        val host = uiState.value.host
        uiState.update { it.copy(isRefreshing = true) }

        val result = repository.fetchStats(host)
        result.fold(
            onSuccess = { fetch ->
                val stats = fetch.stats
                uiState.update { current ->
                    current.copy(
                        connection = ConnectionState.LIVE,
                        stats = stats,
                        cpuHistory = (current.cpuHistory + stats.cpuPercent).takeLast(MAX_HISTORY_POINTS),
                        ramHistory = (current.ramHistory + stats.ramPercent).takeLast(MAX_HISTORY_POINTS),
                        netRxHistory = (current.netRxHistory + (stats.netRxBps / 1024f)).takeLast(MAX_HISTORY_POINTS),
                        latencyMs = fetch.latencyMs,
                        lastSuccessMs = System.currentTimeMillis(),
                        errorMessage = null,
                        isRefreshing = false,
                    )
                }
            },
            onFailure = { err ->
                uiState.update { current ->
                    current.copy(
                        connection = ConnectionState.OFFLINE,
                        errorMessage = err.message ?: err.javaClass.simpleName,
                        isRefreshing = false,
                    )
                }
            },
        )
    }
}
