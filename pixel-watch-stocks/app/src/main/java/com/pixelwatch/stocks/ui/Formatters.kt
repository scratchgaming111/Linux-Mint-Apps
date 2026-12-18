package com.pixelwatch.stocks.ui

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs

object Formatters {
    fun formatPrice(price: Double): String {
        val absPrice = abs(price)
        return when {
            absPrice >= 1000.0 -> String.format(Locale.US, "$%,.2f", price)
            absPrice >= 1.0 -> String.format(Locale.US, "$%.2f", price)
            else -> String.format(Locale.US, "$%.4f", price)
        }
    }

    fun formatPercent(pct: Double): String {
        val sign = if (pct >= 0.0) "+" else ""
        return String.format(Locale.US, "%s%.2f%%", sign, pct)
    }

    fun formatChange(change: Double): String {
        val sign = if (change >= 0.0) "+" else ""
        return String.format(Locale.US, "%s%.2f", sign, change)
    }

    fun formatVolume(volume: Long?): String {
        if (volume == null || volume <= 0L) return "--"
        return when {
            volume >= 1_000_000_000L -> String.format(Locale.US, "%.1fB", volume / 1_000_000_000.0)
            volume >= 1_000_000L -> String.format(Locale.US, "%.1fM", volume / 1_000_000.0)
            volume >= 1_000L -> String.format(Locale.US, "%.1fK", volume / 1_000.0)
            else -> volume.toString()
        }
    }

    fun formatTime(timestampMs: Long?): String {
        if (timestampMs == null || timestampMs <= 0L) return "Pending"
        val fmt = SimpleDateFormat("h:mm a", Locale.US)
        return fmt.format(Date(timestampMs))
    }
}
