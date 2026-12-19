package com.pixelwatch.googleclicker.ui

import android.view.HapticFeedbackConstants
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.rotary.onRotaryScrollEvent
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import androidx.wear.compose.material.TimeTextDefaults
import com.pixelwatch.googleclicker.game.GameEngine
import com.pixelwatch.googleclicker.game.GameState
import com.pixelwatch.googleclicker.game.NumberFormatter
import com.pixelwatch.googleclicker.game.ProductIcon
import com.pixelwatch.googleclicker.game.UpgradeCatalog
import com.pixelwatch.googleclicker.game.UpgradeType
import kotlinx.coroutines.delay

private val TopFadeScrim = Brush.verticalGradient(
    colors = listOf(
        Color(0xFF000000),
        Color(0xD9000000),
        Color.Transparent
    )
)

private val CostBgMuted = Color(0xFF20232B)
private val CostBgAffordable = GoogleColors.Green.copy(alpha = 0.22f)
private val BorderMuted = GoogleColors.BorderSubtle.copy(alpha = 0.55f)
private val ResetBorderMuted = GoogleColors.Red.copy(alpha = 0.5f)
private val RowShape = RoundedCornerShape(22.dp)
private val CostShape = RoundedCornerShape(10.dp)
private val CardShape = RoundedCornerShape(16.dp)
private val PillShape = RoundedCornerShape(17.dp)

@Composable
fun ShopScreen(
    state: GameState,
    onBuy: (String) -> Boolean,
    onReset: () -> Unit
) {
    val listState = rememberScalingLazyListState()
    val focusRequester = remember { FocusRequester() }
    val view = LocalView.current
    var confirmReset by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        focusRequester.requestFocus()
    }

    LaunchedEffect(confirmReset) {
        if (confirmReset) {
            delay(3_500L)
            confirmReset = false
        }
    }

    val watchBonus = state.watchBonus

    Scaffold(
        modifier = Modifier
            .fillMaxSize()
            .background(GoogleColors.Background),
        positionIndicator = {
            PositionIndicator(scalingLazyListState = listState)
        }
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            ScalingLazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    // Synchronous raw delta dispatch = zero coroutine allocation per crown tick
                    .onRotaryScrollEvent { event ->
                        listState.dispatchRawDelta(event.verticalScrollPixels)
                        true
                    }
                    .focusRequester(focusRequester)
                    .focusable(),
                state = listState,
                contentPadding = PaddingValues(top = 34.dp, bottom = 36.dp, start = 10.dp, end = 10.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                // Balance + Watch App Synergy header
                item(key = "header") {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 2.dp),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        Text(
                            text = NumberFormatter.format(state.clicks),
                            color = GoogleColors.TextPrimary,
                            fontSize = 21.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1
                        )
                        Text(
                            text = "+${NumberFormatter.formatRate(state.clicksPerTap)}/tap · +${NumberFormatter.formatRate(state.clicksPerSecond)}/s",
                            color = GoogleColors.Green,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium
                        )
                        if (watchBonus.totalApps > 0) {
                            Text(
                                text = "${watchBonus.totalApps} watch apps · ${formatMultiplier(watchBonus.multiplier)} boost",
                                color = GoogleColors.Yellow.copy(alpha = 0.9f),
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Medium
                            )
                        }
                    }
                }

                // Section: Tap Power
                item(key = "sec_tap") {
                    SectionLabel(text = "TAP POWER", color = GoogleColors.Blue)
                }

                items(items = UpgradeCatalog.tapUpgrades, key = { it.id }) { upgrade ->
                    val owned = state.countOf(upgrade.id)
                    val cost = GameEngine.costOf(upgrade, owned)
                    val affordable = state.clicks >= cost
                    val onWatch = watchBonus.isUpgradeOnWatch(upgrade)
                    val eff = GameEngine.effectiveEffect(upgrade, watchBonus)
                    val effectLabel = "+${NumberFormatter.formatRate(eff)}/tap"
                    val onRowClick = remember(onBuy, upgrade.id, view) {
                        {
                            if (onBuy(upgrade.id)) {
                                view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                            }
                        }
                    }

                    UpgradeRow(
                        name = upgrade.name,
                        effectLabel = effectLabel,
                        costLabel = NumberFormatter.format(cost),
                        owned = owned,
                        affordable = affordable,
                        onWatch = onWatch,
                        accentHex = upgrade.accentHex,
                        icon = upgrade.icon,
                        onClick = onRowClick
                    )
                }

                // Section: Google Products (Idle)
                item(key = "sec_idle") {
                    SectionLabel(text = "GOOGLE PRODUCTS", color = GoogleColors.Yellow)
                }

                items(items = UpgradeCatalog.idleUpgrades, key = { it.id }) { upgrade ->
                    val owned = state.countOf(upgrade.id)
                    val cost = GameEngine.costOf(upgrade, owned)
                    val affordable = state.clicks >= cost
                    val onWatch = watchBonus.isUpgradeOnWatch(upgrade)
                    val eff = GameEngine.effectiveEffect(upgrade, watchBonus)
                    val effectLabel = if (upgrade.type == UpgradeType.IDLE) {
                        "+${NumberFormatter.formatRate(eff)}/s"
                    } else {
                        "+${NumberFormatter.formatRate(eff)}/tap"
                    }
                    val onRowClick = remember(onBuy, upgrade.id, view) {
                        {
                            if (onBuy(upgrade.id)) {
                                view.performHapticFeedback(HapticFeedbackConstants.CONFIRM)
                            }
                        }
                    }

                    UpgradeRow(
                        name = upgrade.name,
                        effectLabel = effectLabel,
                        costLabel = NumberFormatter.format(cost),
                        owned = owned,
                        affordable = affordable,
                        onWatch = onWatch,
                        accentHex = upgrade.accentHex,
                        icon = upgrade.icon,
                        onClick = onRowClick
                    )
                }

                // Stats card (with Pixel Watch 5 installed app breakdown)
                item(key = "stats") {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 6.dp)
                            .clip(CardShape)
                            .background(GoogleColors.SurfaceMuted)
                            .border(1.dp, GoogleColors.BorderSubtle, CardShape)
                            .padding(vertical = 8.dp, horizontal = 12.dp),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        Text(
                            text = "STATS",
                            color = GoogleColors.TextSecondary,
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 1.sp
                        )
                        Spacer(modifier = Modifier.height(4.dp))
                        StatLine("All-time", NumberFormatter.format(state.lifetimeClicks))
                        StatLine("Total taps", NumberFormatter.format(state.totalTaps.toDouble()))
                        StatLine("Upgrades", state.totalOwned.toString())
                        if (watchBonus.totalApps > 0) {
                            Spacer(modifier = Modifier.height(3.dp))
                            StatLine("Watch apps", watchBonus.totalApps.toString())
                            StatLine("Google apps", watchBonus.googleApps.toString())
                            StatLine("App boost", formatMultiplier(watchBonus.multiplier))
                        }
                    }
                }

                // 2-tap Reset button
                item(key = "reset") {
                    Box(
                        modifier = Modifier
                            .padding(top = 4.dp)
                            .height(34.dp)
                            .clip(PillShape)
                            .background(if (confirmReset) GoogleColors.Red else GoogleColors.Surface)
                            .border(
                                1.dp,
                                if (confirmReset) GoogleColors.Red else ResetBorderMuted,
                                PillShape
                            )
                            .clickable {
                                if (confirmReset) {
                                    view.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                                    onReset()
                                    confirmReset = false
                                } else {
                                    confirmReset = true
                                }
                            }
                            .padding(horizontal = 16.dp),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = if (confirmReset) "Tap to confirm" else "Reset Game",
                            color = if (confirmReset) Color.White else GoogleColors.Red,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            textAlign = TextAlign.Center
                        )
                    }
                }
            }

            // Soft fade scrim behind the curved clock (keeps cards readable while scrolling)
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(32.dp)
                    .align(Alignment.TopCenter)
                    .background(TopFadeScrim)
            )

            // Full-size TimeText drawn above the scrim so curved watch clock always renders cleanly
            TimeText(
                timeTextStyle = TimeTextDefaults.timeTextStyle(
                    color = GoogleColors.TextSecondary,
                    fontSize = 11.sp
                )
            )
        }
    }
}

@Composable
private fun SectionLabel(text: String, color: Color) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = 6.dp, bottom = 1.dp, start = 6.dp, end = 6.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(
            text = text,
            color = color,
            fontSize = 10.sp,
            fontWeight = FontWeight.Bold,
            letterSpacing = 1.sp
        )
    }
}

@Composable
private fun UpgradeRow(
    name: String,
    effectLabel: String,
    costLabel: String,
    owned: Int,
    affordable: Boolean,
    onWatch: Boolean,
    accentHex: Long,
    icon: ProductIcon,
    onClick: () -> Unit
) {
    val accent = remember(accentHex) { Color(accentHex) }
    val bgColor = if (affordable) GoogleColors.Surface else GoogleColors.SurfaceMuted
    val borderColor = remember(affordable, accent) {
        if (affordable) accent.copy(alpha = 0.65f) else BorderMuted
    }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RowShape)
            .background(bgColor)
            .border(1.dp, borderColor, RowShape)
            .clickable(enabled = affordable, onClick = onClick)
            .padding(horizontal = 9.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        ProductMiniIcon(
            icon = icon,
            accent = accent,
            size = 28.dp
        )

        Spacer(modifier = Modifier.width(7.dp))

        Column(modifier = Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = name,
                    color = if (affordable) GoogleColors.TextPrimary else GoogleColors.TextSecondary,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false)
                )
                if (owned > 0) {
                    Spacer(modifier = Modifier.width(4.dp))
                    Text(
                        text = "x$owned",
                        color = accent,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1
                    )
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = effectLabel,
                    color = GoogleColors.TextMuted,
                    fontSize = 10.sp,
                    maxLines = 1
                )
                if (onWatch) {
                    Spacer(modifier = Modifier.width(4.dp))
                    Text(
                        text = "WATCH +25%",
                        color = GoogleColors.Yellow.copy(alpha = 0.85f),
                        fontSize = 8.5.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1
                    )
                }
            }
        }

        Spacer(modifier = Modifier.width(5.dp))

        Box(
            modifier = Modifier
                .clip(CostShape)
                .background(if (affordable) CostBgAffordable else CostBgMuted)
                .padding(horizontal = 7.dp, vertical = 4.dp),
            contentAlignment = Alignment.Center
        ) {
            Text(
                text = costLabel,
                color = if (affordable) GoogleColors.Green else GoogleColors.TextMuted,
                fontSize = 11.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1
            )
        }
    }
}

@Composable
private fun StatLine(label: String, value: String) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 1.dp),
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Text(text = label, color = GoogleColors.TextSecondary, fontSize = 11.sp)
        Text(text = value, color = GoogleColors.TextPrimary, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
    }
}
