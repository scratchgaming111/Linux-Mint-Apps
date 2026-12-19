package com.pixelwatch.googleclicker.game

import android.content.Context

class GameStorage(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun load(): GameState {
        val clicks = prefs.getString(KEY_CLICKS, null)?.toDoubleOrNull()
            ?.takeIf { it.isFinite() && it >= 0.0 } ?: 0.0
        val lifetime = prefs.getString(KEY_LIFETIME, null)?.toDoubleOrNull()
            ?.takeIf { it.isFinite() && it >= 0.0 } ?: clicks
        val totalTaps = prefs.getLong(KEY_TOTAL_TAPS, 0L).coerceAtLeast(0L)
        val lastSaved = prefs.getLong(KEY_LAST_SAVED_MS, 0L).coerceAtLeast(0L)

        val owned = buildMap {
            for (upgrade in UpgradeCatalog.all) {
                val count = prefs.getInt(ownedKey(upgrade.id), 0)
                if (count > 0) put(upgrade.id, count)
            }
        }

        return GameState(
            clicks = clicks,
            lifetimeClicks = maxOf(lifetime, clicks),
            totalTaps = totalTaps,
            owned = owned,
            lastSavedMs = lastSaved
        )
    }

    fun save(state: GameState, timestampMs: Long = System.currentTimeMillis()) {
        val editor = prefs.edit()
        editor.putString(KEY_CLICKS, state.clicks.toString())
        editor.putString(KEY_LIFETIME, state.lifetimeClicks.toString())
        editor.putLong(KEY_TOTAL_TAPS, state.totalTaps)
        editor.putLong(KEY_LAST_SAVED_MS, timestampMs)
        for (upgrade in UpgradeCatalog.all) {
            val count = state.countOf(upgrade.id)
            if (count > 0) {
                editor.putInt(ownedKey(upgrade.id), count)
            } else {
                editor.remove(ownedKey(upgrade.id))
            }
        }
        editor.apply()
    }

    private fun ownedKey(id: String): String = "owned_$id"

    companion object {
        private const val PREFS_NAME = "google_clicker_save"
        private const val KEY_CLICKS = "clicks"
        private const val KEY_LIFETIME = "lifetime_clicks"
        private const val KEY_TOTAL_TAPS = "total_taps"
        private const val KEY_LAST_SAVED_MS = "last_saved_ms"
    }
}
