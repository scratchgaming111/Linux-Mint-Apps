package com.pixelwatch.googleclicker.game

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build

data class WatchAppBonus(
    val totalApps: Int = 0,
    val googleApps: Int = 0,
    val installedPackages: Set<String> = emptySet()
) {
    val otherApps: Int
        get() = (totalApps - googleApps).coerceAtLeast(0)

    /**
     * Recommended synergy multiplier:
     * +2% per installed Google-ecosystem app on the watch,
     * +1% per other launchable watch app (capped at 5.0x).
     */
    val multiplier: Double
        get() = (1.0 + googleApps * GOOGLE_APP_BONUS + otherApps * OTHER_APP_BONUS)
            .coerceAtMost(MAX_MULTIPLIER)

    val bonusPercent: Int
        get() = kotlin.math.round((multiplier - 1.0) * 100.0).toInt()

    fun isUpgradeOnWatch(upgrade: UpgradeDef): Boolean {
        if (upgrade.alwaysOnWatch) return true
        return upgrade.watchPackages.any { it in installedPackages }
    }

    fun productMultiplier(upgrade: UpgradeDef): Double {
        return if (isUpgradeOnWatch(upgrade)) ON_WATCH_PRODUCT_MULTIPLIER else 1.0
    }

    companion object {
        const val GOOGLE_APP_BONUS = 0.02
        const val OTHER_APP_BONUS = 0.01
        const val ON_WATCH_PRODUCT_MULTIPLIER = 1.25
        const val MAX_MULTIPLIER = 5.0

        val EMPTY = WatchAppBonus()
    }
}

object WatchAppScanner {
    fun scan(context: Context): WatchAppBonus {
        val pm = context.packageManager
        val selfPkg = context.packageName
        val intent = Intent(Intent.ACTION_MAIN).apply {
            addCategory(Intent.CATEGORY_LAUNCHER)
        }

        val activities = try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                pm.queryIntentActivities(intent, PackageManager.ResolveInfoFlags.of(0L))
            } else {
                @Suppress("DEPRECATION")
                pm.queryIntentActivities(intent, 0)
            }
        } catch (_: Throwable) {
            return WatchAppBonus.EMPTY
        }

        val packages = activities
            .mapNotNull { it.activityInfo?.packageName }
            .filter { it != selfPkg }
            .toSet()

        val googleCount = packages.count { isGoogleEcosystemPackage(it) }
        return WatchAppBonus(
            totalApps = packages.size,
            googleApps = googleCount,
            installedPackages = packages
        )
    }

    fun isGoogleEcosystemPackage(packageName: String): Boolean {
        return packageName.startsWith("com.google.") ||
            packageName.startsWith("com.fitbit.") ||
            packageName == "com.android.vending"
    }
}
