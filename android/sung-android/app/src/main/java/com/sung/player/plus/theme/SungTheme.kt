package com.sung.player.plus.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

/**
 * Default dark palette matching the workspace TokyoNight-Sapphire convention.
 */
object SungColors {
    val Base = Color(0xFF161822)
    val Deep = Color(0xFF12141C)
    val Card = Color(0xFF1E2230)
    val CardBorder = Color(0xFF2D3348)
    val Input = Color(0xFF141722)
    val InputBorder = Color(0xFF333B54)
    val TextPrimary = Color(0xFFE2E8F0)
    val TextHeading = Color(0xFFF8FAFC)
    val TextMuted = Color(0xFF94A3B8)
    val Accent = Color(0xFF7AA2F7)
    val AccentCyan = Color(0xFF7DCFFF)
    val Discord = Color(0xFF5865F2)
    val DiscordBg = Color(0xFF1E2142)
    val Ok = Color(0xFF4ADE80)
    val OkBg = Color(0xFF14332A)
    val Warn = Color(0xFFFBBF24)
    val WarnBg = Color(0xFF362814)
    val Error = Color(0xFFFB7185)
    val ErrorBg = Color(0xFF3A1922)
    val InfoBg = Color(0xFF172A45)
}

private val SungDarkScheme = darkColorScheme(
    primary = SungColors.Accent,
    onPrimary = Color(0xFF0B0D14),
    secondary = SungColors.AccentCyan,
    onSecondary = Color(0xFF0B0D14),
    background = SungColors.Base,
    onBackground = SungColors.TextPrimary,
    surface = SungColors.Card,
    onSurface = SungColors.TextPrimary,
    surfaceVariant = SungColors.Input,
    onSurfaceVariant = SungColors.TextMuted,
    outline = SungColors.CardBorder,
    error = SungColors.Error,
)

@Composable
fun SungTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = SungDarkScheme,
        content = content,
    )
}
