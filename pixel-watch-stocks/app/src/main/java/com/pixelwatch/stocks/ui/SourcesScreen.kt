package com.pixelwatch.stocks.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.rotary.onRotaryScrollEvent
import androidx.compose.ui.text.font.FontWeight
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
import com.pixelwatch.stocks.data.ProviderHealthState
import com.pixelwatch.stocks.data.ProviderId
import com.pixelwatch.stocks.data.ProviderStatus
import com.pixelwatch.stocks.data.WebSocketState
import kotlinx.coroutines.launch

fun selectTwoApiKeyProviders(providers: List<ProviderHealthState>): List<ProviderHealthState> {
    val keyed = providers.filter { it.provider.requiresApiKey }
    val primary = keyed.firstOrNull { it.provider == ProviderId.FINNHUB } ?: keyed.firstOrNull()
    val backups = keyed.filter { it.provider != primary?.provider }
    val backup = backups.firstOrNull { it.status == ProviderStatus.ACTIVE }
        ?: backups.firstOrNull { it.provider == ProviderId.TWELVE_DATA && it.hasApiKey }
        ?: backups.firstOrNull { it.hasApiKey }
        ?: backups.firstOrNull { it.provider == ProviderId.TWELVE_DATA }
        ?: backups.firstOrNull()
    return listOfNotNull(primary, backup)
}

@Composable
fun SourcesScreen(
    providers: List<ProviderHealthState>,
    webSocketState: WebSocketState
) {
    val visibleApiProviders = remember(providers) { selectTwoApiKeyProviders(providers) }
    val listState = rememberScalingLazyListState()
    val focusRequester = remember { FocusRequester() }
    val coroutineScope = rememberCoroutineScope()

    LaunchedEffect(Unit) {
        focusRequester.requestFocus()
    }

    Scaffold(
        timeText = { TimeText() },
        positionIndicator = { PositionIndicator(scalingLazyListState = listState) }
    ) {
        ScalingLazyColumn(
            state = listState,
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black)
                .onRotaryScrollEvent { event ->
                    coroutineScope.launch { listState.scrollBy(event.verticalScrollPixels) }
                    true
                }
                .focusRequester(focusRequester)
                .focusable(),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            item {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        text = "API Sources",
                        color = Color.White,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        text = "Finnhub WS: ${webSocketState.label}",
                        color = if (webSocketState == WebSocketState.CONNECTED) {
                            Color(0xFF00E676)
                        } else {
                            Color(0xFF8A99AD)
                        },
                        fontSize = 11.sp
                    )
                }
            }

            items(visibleApiProviders, key = { it.provider.name }) { item ->
                ProviderHealthRow(item)
            }

            item {
                Text(
                    text = "Other backups + public fallback auto-ready",
                    color = Color(0xFF6B7B90),
                    fontSize = 9.sp
                )
            }
        }
    }
}

@Composable
private fun ProviderHealthRow(state: ProviderHealthState) {
    val statusColor = when (state.status) {
        ProviderStatus.ACTIVE -> Color(0xFF00E676)
        ProviderStatus.STANDBY -> Color(0xFF40C4FF)
        ProviderStatus.NO_KEY, ProviderStatus.DISABLED -> Color(0xFF6B7B90)
        ProviderStatus.RATE_LIMITED -> Color(0xFFFFAB40)
        ProviderStatus.AUTH_ERROR, ProviderStatus.ERROR -> Color(0xFFFF5252)
    }

    Column(
        modifier = Modifier
            .fillMaxWidth(0.92f)
            .clip(RoundedCornerShape(14.dp))
            .background(Color(0xFF141922))
            .padding(horizontal = 12.dp, vertical = 8.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.weight(1f)) {
                Box(
                    modifier = Modifier
                        .size(7.dp)
                        .clip(CircleShape)
                        .background(statusColor)
                )
                Spacer(modifier = Modifier.width(6.dp))
                Text(
                    text = state.provider.displayName,
                    color = Color.White,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
            Text(
                text = state.status.label,
                color = statusColor,
                fontSize = 10.sp,
                fontWeight = FontWeight.Bold
            )
        }
        val subtitle = when {
            state.lastError != null -> state.lastError
            state.lastLatencyMs != null -> "Priority #${state.provider.priority} • ${state.lastLatencyMs}ms"
            state.provider.requiresApiKey && !state.hasApiKey -> "Add key in .env to enable"
            else -> "Priority #${state.provider.priority} • Keyless fallback"
        }
        Text(
            text = subtitle,
            color = Color(0xFF8A99AD),
            fontSize = 10.sp,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}
