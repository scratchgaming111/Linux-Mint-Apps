package com.pixelwatch.googleclicker.ui

import android.view.HapticFeedbackConstants
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearOutSlowInEasing
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ShoppingBag
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import androidx.wear.compose.material.TimeTextDefaults
import com.pixelwatch.googleclicker.game.GameState
import com.pixelwatch.googleclicker.game.NumberFormatter
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale
import kotlin.random.Random

private class PopupSlot {
    val progress = Animatable(1f)
    var label by mutableStateOf("")
    var color by mutableStateOf(GoogleColors.Blue)
    var xOffsetPx by mutableStateOf(0f)
}

@Composable
fun ClickerScreen(
    state: GameState,
    offlineEarned: Double?,
    onTap: () -> Double,
    onOpenShop: () -> Unit,
    onDismissOffline: () -> Unit
) {
    val view = LocalView.current
    val density = LocalDensity.current
    val coroutineScope = rememberCoroutineScope()

    // Pure GPU-layer press bounce (zero layout or full-screen recomposition)
    val scaleAnim = remember { Animatable(1f) }

    // Fixed pool of 5 popup slots — animates on render thread via graphicsLayer
    val popupSlots = remember { Array(POPUP_POOL_SIZE) { PopupSlot() } }
    var nextSlotIndex by remember { mutableIntStateOf(0) }
    var colorIndex by remember { mutableIntStateOf(0) }

    val baseY = with(density) { (-8).dp.toPx() }
    val risePx = with(density) { 26.dp.toPx() }
    val sideMinPx = with(density) { 36.dp.toPx() }
    val sideRangePx = with(density) { 18.dp.toPx() }

    LaunchedEffect(offlineEarned) {
        if (offlineEarned != null) {
            delay(3_500L)
            onDismissOffline()
        }
    }

    val performTap = remember(onTap, view, sideMinPx, sideRangePx) {
        {
            val gain = onTap()
            view.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)

            // Fire-and-forget spring press bounce in graphicsLayer
            coroutineScope.launch {
                scaleAnim.snapTo(0.90f)
                scaleAnim.animateTo(
                    targetValue = 1f,
                    animationSpec = spring(
                        dampingRatio = Spring.DampingRatioMediumBouncy,
                        stiffness = Spring.StiffnessHigh
                    )
                )
            }

            // Reuse one slot from the fixed pool
            val slot = popupSlots[nextSlotIndex % POPUP_POOL_SIZE]
            val side = if (nextSlotIndex % 2 == 0) -1f else 1f
            nextSlotIndex++
            slot.label = "+${NumberFormatter.format(gain)}"
            slot.color = GoogleColors.Cycle[colorIndex % GoogleColors.Cycle.size]
            colorIndex++
            slot.xOffsetPx = side * (sideMinPx + Random.nextFloat() * sideRangePx)
            coroutineScope.launch {
                slot.progress.snapTo(0f)
                slot.progress.animateTo(
                    targetValue = 1f,
                    animationSpec = tween(durationMillis = 560, easing = LinearOutSlowInEasing)
                )
            }
            Unit
        }
    }

    val noIndicationInteraction = remember { MutableInteractionSource() }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(GoogleColors.Background)
    ) {
        TimeText(
            timeTextStyle = TimeTextDefaults.timeTextStyle(
                color = GoogleColors.TextSecondary,
                fontSize = 11.sp
            )
        )

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(top = 18.dp, bottom = 12.dp, start = 14.dp, end = 14.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween
        ) {
            // Score, rates & compact Pixel Watch apps multiplier badge
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = NumberFormatter.format(state.clicks),
                    color = GoogleColors.TextPrimary,
                    fontSize = 27.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    textAlign = TextAlign.Center
                )
                Row(
                    horizontalArrangement = Arrangement.Center,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "+${NumberFormatter.formatRate(state.clicksPerTap)}/tap",
                        color = GoogleColors.Blue,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Medium
                    )
                    Text(
                        text = "  •  ",
                        color = GoogleColors.TextMuted,
                        fontSize = 11.sp
                    )
                    Text(
                        text = "+${NumberFormatter.formatRate(state.clicksPerSecond)}/s",
                        color = GoogleColors.Green,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Medium
                    )
                }
                if (state.watchBonus.totalApps > 0) {
                    Text(
                        text = "${formatMultiplier(state.watchBonus.multiplier)} · ${state.watchBonus.totalApps} watch apps",
                        color = GoogleColors.Yellow.copy(alpha = 0.85f),
                        fontSize = 9.5.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1
                    )
                }
            }

            // Big circular Google G tap button + GPU-layer floating popups
            Box(
                modifier = Modifier
                    .size(114.dp)
                    .clickable(
                        interactionSource = noIndicationInteraction,
                        indication = null,
                        onClick = performTap
                    ),
                contentAlignment = Alignment.Center
            ) {
                GoogleGMark(
                    modifier = Modifier
                        .size(106.dp)
                        .graphicsLayer {
                            val s = scaleAnim.value
                            scaleX = s
                            scaleY = s
                        },
                    milestoneProgress = state.nextMilestoneProgress,
                    hasIdleIncome = state.clicksPerSecond > 0.0
                )

                // Isolated popup layer: only graphicsLayer properties mutate per frame
                for (slot in popupSlots) {
                    if (slot.label.isNotEmpty()) {
                        PopupTextItem(slot = slot, baseY = baseY, risePx = risePx)
                    }
                }
            }

            // Shop pill button
            val affordable = state.affordableCount
            val hasAffordable = affordable > 0
            Box(
                modifier = Modifier
                    .height(34.dp)
                    .clip(RoundedCornerShape(17.dp))
                    .background(if (hasAffordable) GoogleColors.SurfaceAffordable else GoogleColors.Surface)
                    .border(
                        width = 1.dp,
                        color = if (hasAffordable) GoogleColors.Green.copy(alpha = 0.7f) else GoogleColors.BorderSubtle,
                        shape = RoundedCornerShape(17.dp)
                    )
                    .clickable(onClick = onOpenShop)
                    .padding(horizontal = 16.dp),
                contentAlignment = Alignment.Center
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.Center
                ) {
                    Icon(
                        imageVector = Icons.Rounded.ShoppingBag,
                        contentDescription = "Shop",
                        tint = if (hasAffordable) GoogleColors.Green else GoogleColors.TextPrimary,
                        modifier = Modifier.size(15.dp)
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(
                        text = "Shop",
                        color = GoogleColors.TextPrimary,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.SemiBold
                    )
                    if (hasAffordable) {
                        Spacer(modifier = Modifier.width(6.dp))
                        Box(
                            modifier = Modifier
                                .size(18.dp)
                                .clip(CircleShape)
                                .background(GoogleColors.Green),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(
                                text = if (affordable > 9) "9+" else affordable.toString(),
                                color = Color(0xFF071A0E),
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }
                    }
                }
            }
        }

        AnimatedVisibility(
            visible = offlineEarned != null && offlineEarned >= 1.0,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier
                .align(Alignment.TopCenter)
                .padding(top = 60.dp)
        ) {
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(12.dp))
                    .background(GoogleColors.Green.copy(alpha = 0.92f))
                    .clickable(onClick = onDismissOffline)
                    .padding(horizontal = 10.dp, vertical = 4.dp)
            ) {
                Text(
                    text = "+${NumberFormatter.format(offlineEarned ?: 0.0)} away!",
                    color = Color(0xFF061A0D),
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold
                )
            }
        }
    }
}

@Composable
private fun PopupTextItem(slot: PopupSlot, baseY: Float, risePx: Float) {
    Text(
        text = slot.label,
        color = slot.color,
        fontSize = 14.sp,
        fontWeight = FontWeight.Bold,
        modifier = Modifier.graphicsLayer {
            val p = slot.progress.value
            translationX = slot.xOffsetPx
            translationY = baseY - (p * risePx)
            alpha = (1f - p).coerceIn(0f, 1f)
        }
    )
}

internal fun formatMultiplier(value: Double): String {
    return String.format(Locale.US, "%.2fx", value)
        .replace(Regex("\\.?0+(?=x)"), "")
}

private const val POPUP_POOL_SIZE = 5
