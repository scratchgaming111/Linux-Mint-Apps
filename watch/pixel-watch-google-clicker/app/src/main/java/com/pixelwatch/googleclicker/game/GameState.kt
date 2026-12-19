package com.pixelwatch.googleclicker.game

import kotlin.math.floor
import kotlin.math.pow

data class GameState(
    val clicks: Double = 0.0,
    val lifetimeClicks: Double = 0.0,
    val totalTaps: Long = 0L,
    val owned: Map<String, Int> = emptyMap(),
    val lastSavedMs: Long = 0L,
    val watchBonus: WatchAppBonus = WatchAppBonus.EMPTY
) {
    fun countOf(id: String): Int = owned[id] ?: 0

    val totalOwned: Int
        get() = owned.values.sum()

    val clicksPerTap: Double
        get() = GameEngine.clicksPerTap(this)

    val clicksPerSecond: Double
        get() = GameEngine.clicksPerSecond(this)

    val affordableCount: Int
        get() = GameEngine.affordableCount(this)

    val nextMilestoneTarget: Double
        get() = GameEngine.nextMilestoneTarget(lifetimeClicks)

    val nextMilestoneProgress: Float
        get() = GameEngine.nextMilestoneProgress(lifetimeClicks)
}

object GameEngine {
    const val MIN_OFFLINE_SECONDS = 10.0
    const val MAX_OFFLINE_SECONDS = 24.0 * 3600.0 // 24 hours cap

    fun costOf(upgrade: UpgradeDef, ownedCount: Int): Double {
        val safeCount = ownedCount.coerceAtLeast(0)
        return floor(upgrade.baseCost * upgrade.costGrowth.pow(safeCount.toDouble()))
    }

    fun effectiveEffect(upgrade: UpgradeDef, watchBonus: WatchAppBonus): Double {
        return upgrade.effectPerLevel * watchBonus.productMultiplier(upgrade)
    }

    fun clicksPerTap(state: GameState): Double {
        var power = 1.0
        for (upgrade in UpgradeCatalog.tapUpgrades) {
            power += state.countOf(upgrade.id) * effectiveEffect(upgrade, state.watchBonus)
        }
        return power * state.watchBonus.multiplier
    }

    fun clicksPerSecond(state: GameState): Double {
        var rate = 0.0
        for (upgrade in UpgradeCatalog.idleUpgrades) {
            rate += state.countOf(upgrade.id) * effectiveEffect(upgrade, state.watchBonus)
        }
        return rate * state.watchBonus.multiplier
    }

    fun affordableCount(state: GameState): Int {
        var count = 0
        for (upgrade in UpgradeCatalog.all) {
            if (state.clicks >= costOf(upgrade, state.countOf(upgrade.id))) {
                count++
            }
        }
        return count
    }

    fun canAfford(state: GameState, upgrade: UpgradeDef): Boolean {
        return state.clicks >= costOf(upgrade, state.countOf(upgrade.id))
    }

    fun tap(state: GameState): GameState {
        val gain = clicksPerTap(state)
        return state.copy(
            clicks = state.clicks + gain,
            lifetimeClicks = state.lifetimeClicks + gain,
            totalTaps = state.totalTaps + 1L
        )
    }

    fun tick(state: GameState, elapsedSeconds: Double): GameState {
        if (elapsedSeconds <= 0.0) return state
        val gain = clicksPerSecond(state) * elapsedSeconds
        if (gain <= 0.0) return state
        return state.copy(
            clicks = state.clicks + gain,
            lifetimeClicks = state.lifetimeClicks + gain
        )
    }

    fun buy(state: GameState, upgradeId: String): GameState {
        val upgrade = UpgradeCatalog.findById(upgradeId) ?: return state
        val current = state.countOf(upgradeId)
        val cost = costOf(upgrade, current)
        if (state.clicks < cost) return state

        val updatedOwned = state.owned.toMutableMap()
        updatedOwned[upgradeId] = current + 1
        return state.copy(
            clicks = (state.clicks - cost).coerceAtLeast(0.0),
            owned = updatedOwned
        )
    }

    fun calculateOfflineEarnings(state: GameState, nowMs: Long): Double {
        if (state.lastSavedMs <= 0L || nowMs <= state.lastSavedMs) return 0.0
        val elapsedSec = ((nowMs - state.lastSavedMs) / 1000.0)
            .coerceAtMost(MAX_OFFLINE_SECONDS)
        if (elapsedSec < MIN_OFFLINE_SECONDS) return 0.0
        val rate = clicksPerSecond(state)
        if (rate <= 0.0) return 0.0
        return rate * elapsedSec
    }

    fun applyOfflineEarnings(state: GameState, nowMs: Long): Pair<GameState, Double> {
        val earned = calculateOfflineEarnings(state, nowMs)
        if (earned <= 0.0) {
            return state.copy(lastSavedMs = nowMs) to 0.0
        }
        return state.copy(
            clicks = state.clicks + earned,
            lifetimeClicks = state.lifetimeClicks + earned,
            lastSavedMs = nowMs
        ) to earned
    }

    fun nextMilestoneTarget(lifetimeClicks: Double): Double {
        var target = 100.0
        while (lifetimeClicks >= target && target < 1e300) {
            target *= 10.0
        }
        return target
    }

    fun nextMilestoneProgress(lifetimeClicks: Double): Float {
        if (lifetimeClicks <= 0.0) return 0f
        val target = nextMilestoneTarget(lifetimeClicks)
        val prev = if (target <= 100.0) 0.0 else target / 10.0
        return ((lifetimeClicks - prev) / (target - prev)).toFloat().coerceIn(0f, 1f)
    }

    fun reset(nowMs: Long = 0L, watchBonus: WatchAppBonus = WatchAppBonus.EMPTY): GameState =
        GameState(lastSavedMs = nowMs, watchBonus = watchBonus)
}
