package com.sung.player.plus.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import com.sung.player.plus.model.AccentPreset
import com.sung.player.plus.model.ThemePreset

/**
 * Dynamic dark theme palette defaulting to TokyoNight-Sapphire.
 * Supports AMOLED Pure Black, Midnight Slate, accent presets, and cover-driven dynamic accents.
 */
object SungColors {
    var Base by mutableStateOf(Color(0xFF161822))
        private set
    var Deep by mutableStateOf(Color(0xFF12141C))
        private set
    var Card by mutableStateOf(Color(0xFF1E2230))
        private set
    var CardBorder by mutableStateOf(Color(0xFF2D3348))
        private set
    var Input by mutableStateOf(Color(0xFF141722))
        private set
    var InputBorder by mutableStateOf(Color(0xFF333B54))
        private set
    var Accent by mutableStateOf(Color(0xFF7AA2F7))
        private set
    var AccentCyan by mutableStateOf(Color(0xFF7DCFFF))
        private set

    val TextPrimary = Color(0xFFE2E8F0)
    val TextHeading = Color(0xFFF8FAFC)
    val TextMuted = Color(0xFF94A3B8)
    val Ok = Color(0xFF4ADE80)
    val OkBg = Color(0xFF14332A)
    val Warn = Color(0xFFFBBF24)
    val WarnBg = Color(0xFF362814)
    val Error = Color(0xFFFB7185)
    val ErrorBg = Color(0xFF3A1922)
    val InfoBg = Color(0xFF172A45)

    fun applyTheme(preset: ThemePreset, accentPreset: AccentPreset, coverAccent: Color? = null) {
        when (preset) {
            ThemePreset.TOKYO_NIGHT -> {
                Base = Color(0xFF161822)
                Deep = Color(0xFF12141C)
                Card = Color(0xFF1E2230)
                CardBorder = Color(0xFF2D3348)
                Input = Color(0xFF141722)
                InputBorder = Color(0xFF333B54)
            }
            ThemePreset.AMOLED -> {
                Base = Color(0xFF000000)
                Deep = Color(0xFF050508)
                Card = Color(0xFF101218)
                CardBorder = Color(0xFF222634)
                Input = Color(0xFF0B0D12)
                InputBorder = Color(0xFF2A3042)
            }
            ThemePreset.SLATE -> {
                Base = Color(0xFF0F172A)
                Deep = Color(0xFF0B1120)
                Card = Color(0xFF1E293B)
                CardBorder = Color(0xFF334155)
                Input = Color(0xFF111827)
                InputBorder = Color(0xFF475569)
            }
        }
        Accent = if (accentPreset == AccentPreset.COVER && coverAccent != null) {
            coverAccent
        } else {
            Color(accentPreset.hex)
        }
        AccentCyan = if (accentPreset == AccentPreset.CYAN) Color(0xFF7AA2F7) else Color(0xFF7DCFFF)
    }
}

@Composable
fun SungTheme(content: @Composable () -> Unit) {
    val scheme = darkColorScheme(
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
    MaterialTheme(
        colorScheme = scheme,
        content = content,
    )
}
