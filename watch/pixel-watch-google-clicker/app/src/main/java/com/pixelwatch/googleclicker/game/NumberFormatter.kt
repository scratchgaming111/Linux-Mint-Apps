package com.pixelwatch.googleclicker.game

import java.util.Locale
import kotlin.math.floor

object NumberFormatter {
    private val suffixes = arrayOf(
        "", "K", "M", "B", "T",
        "Qa", "Qi", "Sx", "Sp", "Oc", "No", "Dc"
    )

    fun format(value: Double): String {
        if (value.isNaN() || value < 0.0) return "0"
        if (value.isInfinite()) return "∞"
        if (value < 1_000.0) {
            return floor(value).toLong().toString()
        }

        var scaled = value
        var index = 0
        while (scaled >= 1_000.0 && index < suffixes.lastIndex) {
            scaled /= 1_000.0
            index++
        }

        if (scaled >= 1_000.0) {
            return String.format(Locale.US, "%.1e", value)
        }

        return when {
            scaled >= 100.0 -> String.format(Locale.US, "%.0f%s", scaled, suffixes[index])
            scaled >= 10.0 -> String.format(Locale.US, "%.1f%s", scaled, suffixes[index])
            else -> String.format(Locale.US, "%.2f%s", scaled, suffixes[index])
                .replace(Regex("\\.?0+(?=[A-Za-z])"), "")
        }
    }

    fun formatRate(value: Double): String {
        if (value.isNaN() || value <= 0.0) return "0"
        if (value < 10.0) {
            val rounded = kotlin.math.round(value * 10.0) / 10.0
            return if (rounded == floor(rounded)) {
                rounded.toLong().toString()
            } else {
                String.format(Locale.US, "%.1f", rounded)
            }
        }
        return format(value)
    }
}
