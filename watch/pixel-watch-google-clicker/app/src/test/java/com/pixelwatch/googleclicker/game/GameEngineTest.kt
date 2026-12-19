package com.pixelwatch.googleclicker.game

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class GameEngineTest {

    @Test
    fun tapIncreasesClicksLifetimeAndCount() {
        val initial = GameState()
        val after = GameEngine.tap(initial)
        assertEquals(1.0, after.clicks, 0.0001)
        assertEquals(1.0, after.lifetimeClicks, 0.0001)
        assertEquals(1L, after.totalTaps)
    }

    @Test
    fun buyTapUpgradeDeductsCostAndBoostsTapPower() {
        val state = GameState(clicks = 20.0, lifetimeClicks = 20.0)
        val after = GameEngine.buy(state, "search")
        assertEquals(1, after.countOf("search"))
        assertEquals(5.0, after.clicks, 0.0001)
        assertEquals(2.0, after.clicksPerTap, 0.0001)

        val tapped = GameEngine.tap(after)
        assertEquals(7.0, tapped.clicks, 0.0001)
    }

    @Test
    fun buyFailsWhenInsufficientClicks() {
        val state = GameState(clicks = 10.0)
        val after = GameEngine.buy(state, "search")
        assertEquals(state, after)
    }

    @Test
    fun idleTickAddsIncomeBasedOnElapsedSeconds() {
        val state = GameState(owned = mapOf("gmail" to 2, "maps" to 1))
        assertEquals(7.0, state.clicksPerSecond, 0.0001)

        val after = GameEngine.tick(state, 3.0)
        assertEquals(21.0, after.clicks, 0.0001)
        assertEquals(21.0, after.lifetimeClicks, 0.0001)
    }

    @Test
    fun costScalesUpExponentially() {
        val gmail = UpgradeCatalog.findById("gmail")!!
        val c0 = GameEngine.costOf(gmail, 0)
        val c1 = GameEngine.costOf(gmail, 1)
        val c10 = GameEngine.costOf(gmail, 10)
        assertEquals(25.0, c0, 0.0001)
        assertTrue(c1 > c0)
        assertTrue(c10 > c1 * 3.0)
    }

    @Test
    fun offlineEarningsRespectMinAndMaxBounds() {
        val base = GameState(owned = mapOf("gmail" to 2), lastSavedMs = 1_000L) // +2/s

        // Below 10s threshold -> 0
        assertEquals(0.0, GameEngine.calculateOfflineEarnings(base, 5_000L), 0.0001)

        // 60s away -> 120
        assertEquals(120.0, GameEngine.calculateOfflineEarnings(base, 61_000L), 0.0001)

        // 48h away -> capped at 24h (86400 * 2 = 172800)
        val fortyEightHoursMs = 48L * 3600L * 1000L
        assertEquals(
            172_800.0,
            GameEngine.calculateOfflineEarnings(base, 1_000L + fortyEightHoursMs),
            0.0001
        )
    }

    @Test
    fun affordableCountTracksShopBadges() {
        assertEquals(0, GameState(clicks = 0.0).affordableCount)
        assertEquals(1, GameState(clicks = 15.0).affordableCount) // search
        assertEquals(2, GameState(clicks = 25.0).affordableCount) // search + gmail
    }

    @Test
    fun milestoneProgressStaysBetweenZeroAndOne() {
        assertEquals(0f, GameEngine.nextMilestoneProgress(0.0), 0.0001f)
        assertEquals(0.5f, GameEngine.nextMilestoneProgress(50.0), 0.0001f)
        assertEquals(1000.0, GameEngine.nextMilestoneTarget(100.0), 0.0001)
        assertTrue(GameEngine.nextMilestoneProgress(123456.0) in 0f..1f)
    }

    @Test
    fun numberFormatterProducesCompactStrings() {
        assertEquals("0", NumberFormatter.format(0.0))
        assertEquals("42", NumberFormatter.format(42.9))
        assertEquals("999", NumberFormatter.format(999.0))
        assertEquals("1K", NumberFormatter.format(1_000.0))
        assertEquals("1.25K", NumberFormatter.format(1_250.0))
        assertEquals("12.3K", NumberFormatter.format(12_340.0))
        assertEquals("250M", NumberFormatter.format(250_000_000.0))
        assertEquals("1.5B", NumberFormatter.format(1_500_000_000.0))
    }

    @Test
    fun allUpgradeIdsAreUnique() {
        val ids = UpgradeCatalog.all.map { it.id }
        assertEquals(ids.size, ids.toSet().size)
    }

    @Test
    fun watchAppSynergyBoostsTapIdleAndInstalledProducts() {
        val bonus = WatchAppBonus(
            totalApps = 39,
            googleApps = 24,
            installedPackages = setOf(
                "com.google.android.gm",
                "com.google.android.apps.maps",
                "com.google.android.apps.youtube.music"
            )
        )
        // 1 + (24 * 0.02) + (15 * 0.01) = 1.63x
        assertEquals(1.63, bonus.multiplier, 0.0001)
        assertEquals(63, bonus.bonusPercent)

        val gmail = UpgradeCatalog.findById("gmail")!!
        val cloud = UpgradeCatalog.findById("cloud")!!
        assertTrue(bonus.isUpgradeOnWatch(gmail))
        assertEquals(1.25, bonus.productMultiplier(gmail), 0.0001)
        assertEquals(1.0, bonus.productMultiplier(cloud), 0.0001)

        // Base 1 gmail = 1/s * 1.25 (on watch) * 1.63 (watch apps multiplier) = 2.0375/s
        val state = GameState(owned = mapOf("gmail" to 1), watchBonus = bonus)
        assertEquals(2.0375, state.clicksPerSecond, 0.0001)
        assertEquals(1.63, state.clicksPerTap, 0.0001)
    }
}
