package com.pixelwatch.pcstats

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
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
    private var lastAlertMs = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = StatsPrefs(applicationContext)

        applyHostOverride(intent)
        applyKeepScreenOn(prefs.keepScreenOn)

        uiState.value = StatsUiState(
            host = prefs.host,
            intervalSeconds = prefs.intervalSeconds,
            keepScreenOn = prefs.keepScreenOn,
            alertsEnabled = prefs.alertsEnabled,
        )

        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                var lastHandledTrigger = refreshTrigger.value
                while (true) {
                    pollOnce()
                    val baseMs = uiState.value.intervalSeconds * 1_000L
                    val fails = uiState.value.consecutiveFailures
                    val waitMs = when {
                        fails >= 6 -> maxOf(baseMs, 10_000L)
                        fails >= 3 -> maxOf(baseMs, 5_000L)
                        fails >= 1 -> maxOf(baseMs, 3_000L)
                        else -> baseMs
                    }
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
                onToggleAlerts = { toggleAlerts() },
                onSaveHost = { newHost -> saveHost(newHost) },
            )
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (applyHostOverride(intent)) {
            resetForNewHost(prefs.host)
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
            5 -> 10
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

    private fun toggleAlerts() {
        val next = !prefs.alertsEnabled
        prefs.alertsEnabled = next
        uiState.update { it.copy(alertsEnabled = next) }
    }

    private fun saveHost(newHost: String) {
        val normalized = normalizeHost(newHost)
        prefs.host = normalized
        resetForNewHost(normalized)
    }

    private fun resetForNewHost(normalized: String) {
        uiState.update {
            it.copy(
                host = normalized,
                connection = ConnectionState.CONNECTING,
                errorMessage = null,
                consecutiveFailures = 0,
                cpuHistory = emptyList(),
                ramHistory = emptyList(),
                netRxHistory = emptyList(),
                netTxHistory = emptyList(),
                peakCpuPercent = 0f,
                peakCpuTempC = null,
            )
        }
        triggerRefresh()
    }

    private fun maybeTriggerAlert(stats: PcStats) {
        if (!prefs.alertsEnabled) return
        val now = System.currentTimeMillis()
        if (now - lastAlertMs < ALERT_COOLDOWN_MS) return

        val hotCpu = (stats.cpuTempC ?: 0f) >= 90f
        val lowBat = stats.batteryPercent != null && stats.batteryPercent <= 15 && stats.batteryPlugged != true
        if (!hotCpu && !lowBat) return

        lastAlertMs = now
        val vibrator = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            getSystemService(VibratorManager::class.java)?.defaultVibrator
        } else {
            @Suppress("DEPRECATION")
            getSystemService(Vibrator::class.java)
        }
        vibrator?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 70, 60, 70), -1))
    }

    private suspend fun pollOnce() {
        val current = uiState.value
        val host = current.host
        val wantHistory = current.cpuHistory.size < 2
        uiState.update { it.copy(isRefreshing = true) }

        val result = repository.fetchStats(host, includeHistory = wantHistory)
        result.fold(
            onSuccess = { fetch ->
                val stats = fetch.stats
                maybeTriggerAlert(stats)
                uiState.update { state ->
                    val cpuHist = if (state.cpuHistory.size < 2 && stats.serverCpuHistory.isNotEmpty()) {
                        stats.serverCpuHistory.takeLast(MAX_HISTORY_POINTS)
                    } else {
                        (state.cpuHistory + stats.cpuPercent).takeLast(MAX_HISTORY_POINTS)
                    }
                    val ramHist = if (state.ramHistory.size < 2 && stats.serverRamHistory.isNotEmpty()) {
                        stats.serverRamHistory.takeLast(MAX_HISTORY_POINTS)
                    } else {
                        (state.ramHistory + stats.ramPercent).takeLast(MAX_HISTORY_POINTS)
                    }
                    val rxHist = if (state.netRxHistory.size < 2 && stats.serverNetRxHistory.isNotEmpty()) {
                        stats.serverNetRxHistory.takeLast(MAX_HISTORY_POINTS)
                    } else {
                        (state.netRxHistory + (stats.netRxBps / 1024f)).takeLast(MAX_HISTORY_POINTS)
                    }
                    val txHist = if (state.netTxHistory.size < 2 && stats.serverNetTxHistory.isNotEmpty()) {
                        stats.serverNetTxHistory.takeLast(MAX_HISTORY_POINTS)
                    } else {
                        (state.netTxHistory + (stats.netTxBps / 1024f)).takeLast(MAX_HISTORY_POINTS)
                    }
                    val peakCpu = maxOf(state.peakCpuPercent, stats.cpuPercent)
                    val peakTemp = when {
                        stats.cpuTempC == null -> state.peakCpuTempC
                        state.peakCpuTempC == null -> stats.cpuTempC
                        else -> maxOf(state.peakCpuTempC, stats.cpuTempC)
                    }
                    state.copy(
                        connection = ConnectionState.LIVE,
                        stats = stats,
                        cpuHistory = cpuHist,
                        ramHistory = ramHist,
                        netRxHistory = rxHist,
                        netTxHistory = txHist,
                        peakCpuPercent = peakCpu,
                        peakCpuTempC = peakTemp,
                        latencyMs = fetch.latencyMs,
                        lastSuccessMs = System.currentTimeMillis(),
                        consecutiveFailures = 0,
                        errorMessage = null,
                        isRefreshing = false,
                    )
                }
            },
            onFailure = { err ->
                val raw = err.message ?: err.javaClass.simpleName
                val shortMsg = if (raw.length > 48) raw.take(47) + "…" else raw
                uiState.update { state ->
                    state.copy(
                        connection = ConnectionState.OFFLINE,
                        consecutiveFailures = state.consecutiveFailures + 1,
                        errorMessage = shortMsg,
                        isRefreshing = false,
                    )
                }
            },
        )
    }

    companion object {
        private const val ALERT_COOLDOWN_MS = 60_000L
    }
}
