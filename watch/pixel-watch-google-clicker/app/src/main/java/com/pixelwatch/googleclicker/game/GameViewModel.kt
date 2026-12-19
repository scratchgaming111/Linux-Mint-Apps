package com.pixelwatch.googleclicker.game

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.floor

class GameViewModel(application: Application) : AndroidViewModel(application) {
    private val storage = GameStorage(application)

    // Authoritative in-memory state (never triggers UI churn during saves or sub-unit ticks)
    private var liveState = GameState()

    private val _state = MutableStateFlow(GameState())
    val state: StateFlow<GameState> = _state.asStateFlow()

    private val _offlineEarned = MutableStateFlow<Double?>(null)
    val offlineEarned: StateFlow<Double?> = _offlineEarned.asStateFlow()

    private var lastTickMs: Long = System.currentTimeMillis()
    private var lastSaveMs: Long = 0L
    private var lastEmittedFloor: Long = -1L
    private var isDirty: Boolean = false

    @Volatile
    private var isForeground: Boolean = true

    init {
        val loaded = storage.load()
        val now = System.currentTimeMillis()
        // Wait for WatchAppScanner off the main thread before calculating offline earnings
        liveState = loaded
        _state.value = loaded
        lastEmittedFloor = floor(loaded.clicks).toLong()
        lastTickMs = now
        lastSaveMs = loaded.lastSavedMs

        viewModelScope.launch {
            val watchBonus = withContext(Dispatchers.IO) {
                WatchAppScanner.scan(getApplication())
            }
            val nowAfterScan = System.currentTimeMillis()
            val withBonus = liveState.copy(watchBonus = watchBonus)
            val (updated, earned) = GameEngine.applyOfflineEarnings(withBonus, nowAfterScan)
            liveState = updated
            if (earned >= 1.0) {
                _offlineEarned.value = earned
            }
            lastTickMs = nowAfterScan
            lastSaveMs = nowAfterScan
            isDirty = true
            emitState(force = true)
            saveInBackground(updated, nowAfterScan)
        }

        startIdleLoop()
    }

    private fun startIdleLoop() {
        viewModelScope.launch {
            while (isActive) {
                delay(TICK_INTERVAL_MS)
                if (!isForeground) continue

                val now = System.currentTimeMillis()
                val elapsedSec = ((now - lastTickMs) / 1000.0).coerceIn(0.0, 5.0)
                lastTickMs = now

                val next = GameEngine.tick(liveState, elapsedSec)
                if (next !== liveState) {
                    liveState = next
                    isDirty = true
                    emitState(force = false)
                }

                if (isDirty && now - lastSaveMs >= AUTO_SAVE_INTERVAL_MS) {
                    saveInBackground(liveState, now)
                }
            }
        }
    }

    fun onTap(): Double {
        val gain = liveState.clicksPerTap
        liveState = GameEngine.tap(liveState)
        isDirty = true
        emitState(force = false)
        return gain
    }

    fun buyUpgrade(upgradeId: String): Boolean {
        val current = liveState
        val next = GameEngine.buy(current, upgradeId)
        if (next === current) return false
        liveState = next
        isDirty = true
        emitState(force = true)
        saveInBackground(next, System.currentTimeMillis())
        return true
    }

    fun resetGame() {
        val now = System.currentTimeMillis()
        val fresh = GameEngine.reset(now, watchBonus = liveState.watchBonus)
        liveState = fresh
        _offlineEarned.value = null
        lastTickMs = now
        isDirty = false
        emitState(force = true)
        saveInBackground(fresh, now)
    }

    fun dismissOfflineBanner() {
        _offlineEarned.value = null
    }

    fun onAppPaused() {
        isForeground = false
        val now = System.currentTimeMillis()
        lastSaveMs = now
        isDirty = false
        storage.save(liveState.copy(lastSavedMs = now), now)
    }

    fun onAppResumed() {
        val now = System.currentTimeMillis()
        if (!isForeground) {
            val savedTs = maxOf(liveState.lastSavedMs, lastSaveMs)
            val (updated, earned) = GameEngine.applyOfflineEarnings(
                liveState.copy(lastSavedMs = savedTs),
                now
            )
            liveState = updated
            if (earned >= 1.0) {
                _offlineEarned.value = earned
                isDirty = true
                emitState(force = true)
            }
            // Refresh installed watch app count in background (in case user installed/removed apps)
            viewModelScope.launch {
                val scanned = withContext(Dispatchers.IO) {
                    WatchAppScanner.scan(getApplication())
                }
                if (scanned != liveState.watchBonus) {
                    liveState = liveState.copy(watchBonus = scanned)
                    emitState(force = true)
                }
            }
        }
        lastTickMs = now
        lastSaveMs = now
        isForeground = true
    }

    private fun emitState(force: Boolean) {
        val currentFloor = floor(liveState.clicks).toLong()
        if (force || currentFloor != lastEmittedFloor) {
            lastEmittedFloor = currentFloor
            _state.value = liveState
        }
    }

    private fun saveInBackground(snapshot: GameState, timestampMs: Long) {
        lastSaveMs = timestampMs
        isDirty = false
        val toSave = snapshot.copy(lastSavedMs = timestampMs)
        viewModelScope.launch(Dispatchers.IO) {
            storage.save(toSave, timestampMs)
        }
    }

    companion object {
        // 500ms tick keeps idle display snappy while cutting Compose recompositions by 5x
        private const val TICK_INTERVAL_MS = 500L
        private const val AUTO_SAVE_INTERVAL_MS = 3_000L
    }
}
