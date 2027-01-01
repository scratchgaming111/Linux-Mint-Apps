package com.sung.player.plus.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import com.sung.player.plus.model.SeasonEffect
import com.sung.player.plus.theme.SungColors
import kotlin.math.sin
import kotlin.random.Random

/**
 * Seasonal ambient particles (Snow, Petals, Leaves, Fireflies) ported from `sung-app/src/season.rs`.
 */
@Composable
fun SeasonParticlesOverlay(
    effect: SeasonEffect,
    modifier: Modifier = Modifier,
) {
    if (effect == SeasonEffect.OFF) return
    val seeds = remember(effect) {
        List(30) {
            Triple(Random.nextFloat(), Random.nextFloat(), 0.4f + Random.nextFloat() * 0.9f)
        }
    }
    val transition = rememberInfiniteTransition(label = "season")
    val tick by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(14000, easing = LinearEasing), RepeatMode.Restart),
        label = "seasonTick",
    )

    val particleColor = when (effect) {
        SeasonEffect.SNOW -> Color(0xFFE2E8F0)
        SeasonEffect.PETALS -> Color(0xFFF9A8D4)
        SeasonEffect.LEAVES -> Color(0xFFF59E0B)
        SeasonEffect.FIREFLIES -> Color(0xFFBBF7D0)
        SeasonEffect.OFF -> Color.Transparent
    }

    Canvas(modifier = modifier.fillMaxSize()) {
        val w = size.width
        val h = size.height
        seeds.forEachIndexed { i, (sx, sy, speed) ->
            val progress = (sy + tick * speed) % 1f
            val drift = sin((progress * 6.28f) + i) * (if (effect == SeasonEffect.FIREFLIES) 28f else 18f)
            val x = ((sx * w) + drift).coerceIn(0f, w)
            val y = if (effect == SeasonEffect.FIREFLIES) {
                (sy * h) + sin(tick * 6.28f * speed + i) * 36f
            } else {
                progress * h
            }
            val radius = when (effect) {
                SeasonEffect.SNOW -> 3f + (i % 4) * 1.4f
                SeasonEffect.PETALS -> 4.5f + (i % 3) * 1.5f
                SeasonEffect.LEAVES -> 5f + (i % 3) * 2f
                SeasonEffect.FIREFLIES -> 3.5f + (i % 3) * 1.5f
                SeasonEffect.OFF -> 0f
            }
            val alpha = when (effect) {
                SeasonEffect.FIREFLIES -> (0.25f + 0.55f * (0.5f + 0.5f * sin(tick * 12f + i * 1.7f)))
                else -> 0.42f + (i % 3) * 0.12f
            }
            drawCircle(color = particleColor.copy(alpha = alpha), radius = radius, center = Offset(x, y))
        }
    }
}

/** Reactive audio spectrum bars for the Visualizer Now Playing stage. */
@Composable
fun VisualizerSpectrum(
    bands: List<Float>,
    accent: Color,
    modifier: Modifier = Modifier,
) {
    Canvas(modifier = modifier) {
        if (bands.isEmpty()) return@Canvas
        val count = bands.size
        val gap = 6f
        val barW = ((size.width - gap * (count - 1)) / count).coerceAtLeast(4f)
        bands.forEachIndexed { i, raw ->
            val level = raw.coerceIn(0.06f, 1.0f)
            val barH = size.height * level
            val left = i * (barW + gap)
            val top = size.height - barH
            val brush = Brush.verticalGradient(
                colors = listOf(SungColors.AccentCyan, accent, accent.copy(alpha = 0.35f)),
                startY = top,
                endY = size.height,
            )
            drawRoundRect(
                brush = brush,
                topLeft = Offset(left, top),
                size = Size(barW, barH),
                cornerRadius = CornerRadius(barW / 2f, barW / 2f),
            )
        }
    }
}

/** Cover-driven atmospheric gradient backdrop. */
@Composable
fun DynamicCoverBackdrop(
    accent: Color,
    enabled: Boolean,
    intensity: Float,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    val bgBrush = if (enabled) {
        Brush.verticalGradient(
            listOf(
                accent.copy(alpha = intensity.coerceIn(0.1f, 0.7f)),
                SungColors.Base,
                SungColors.Deep,
            )
        )
    } else {
        Brush.verticalGradient(listOf(SungColors.Base, SungColors.Deep))
    }
    Box(modifier = modifier.background(bgBrush)) {
        content()
    }
}

fun formatMs(ms: Long): String {
    val total = (ms / 1000L).coerceAtLeast(0L)
    val h = total / 3600L
    val m = (total % 3600L) / 60L
    val s = total % 60L
    return if (h > 0) "%d:%02d:%02d".format(h, m, s) else "%d:%02d".format(m, s)
}
