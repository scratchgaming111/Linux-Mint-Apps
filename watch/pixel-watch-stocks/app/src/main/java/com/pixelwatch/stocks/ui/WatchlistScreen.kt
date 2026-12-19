package com.pixelwatch.stocks.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.CircularProgressIndicator
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import com.pixelwatch.stocks.data.MarketStatus
import com.pixelwatch.stocks.data.StockQuote
import com.pixelwatch.stocks.data.StockUiState
import com.pixelwatch.stocks.data.WebSocketState
import kotlinx.coroutines.launch

@Composable
fun WatchlistScreen(
    uiState: StockUiState,
    onSelectSymbol: (String) -> Unit,
    onAddClick: () -> Unit,
    onSourcesClick: () -> Unit,
    onRefreshClick: () -> Unit
) {
    val visibleSymbols = remember(uiState.watchlist) { uiState.watchlist.take(2) }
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
                    coroutineScope.launch {
                        listState.scrollBy(event.verticalScrollPixels)
                    }
                    true
                }
                .focusRequester(focusRequester)
                .focusable(),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            item {
                LiveStatusHeader(
                    uiState = uiState,
                    onRefreshClick = onRefreshClick
                )
            }

            item {
                MarketStatusLine(marketStatus = uiState.marketStatus)
            }

            if (uiState.lastError != null && uiState.quotes.isEmpty()) {
                item {
                    Text(
                        text = uiState.lastError,
                        color = Color(0xFFFF8A80),
                        fontSize = 11.sp,
                        modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp)
                    )
                }
            }

            items(visibleSymbols, key = { it }) { symbol ->
                StockQuoteRow(
                    symbol = symbol,
                    quote = uiState.quotes[symbol],
                    onClick = { onSelectSymbol(symbol) }
                )
            }

            item {
                Spacer(modifier = Modifier.height(4.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(0.9f),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Chip(
                        onClick = onAddClick,
                        label = { Text("+ Ticker", fontSize = 12.sp, maxLines = 1) },
                        colors = ChipDefaults.primaryChipColors(
                            backgroundColor = Color(0xFF1E3A5F),
                            contentColor = Color.White
                        ),
                        modifier = Modifier.weight(1f)
                    )
                    Chip(
                        onClick = onSourcesClick,
                        label = { Text("Sources", fontSize = 12.sp, maxLines = 1) },
                        colors = ChipDefaults.secondaryChipColors(
                            backgroundColor = Color(0xFF1E242E),
                            contentColor = Color(0xFFB0BEC5)
                        ),
                        modifier = Modifier.weight(1f)
                    )
                }
            }
        }
    }
}

@Composable
private fun LiveStatusHeader(
    uiState: StockUiState,
    onRefreshClick: () -> Unit
) {
    val activeSource = uiState.quotes.values.firstOrNull()?.source?.shortBadge ?: "LIVE"
    val isWsLive = uiState.webSocketState == WebSocketState.CONNECTED
    val dotColor = when {
        isWsLive -> Color(0xFF00E676)
        uiState.quotes.isNotEmpty() -> Color(0xFF40C4FF)
        else -> Color(0xFFFFAB40)
    }

    Row(
        modifier = Modifier
            .fillMaxWidth(0.88f)
            .clip(RoundedCornerShape(20.dp))
            .background(Color(0xFF121820))
            .clickable(onClick = onRefreshClick)
            .padding(horizontal = 12.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                modifier = Modifier
                    .size(7.dp)
                    .clip(CircleShape)
                    .background(dotColor)
            )
            Spacer(modifier = Modifier.width(6.dp))
            Text(
                text = if (isWsLive) "FINNHUB WS" else activeSource,
                color = Color(0xFFE0E6ED),
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1
            )
        }
        if (uiState.isRefreshing) {
            CircularProgressIndicator(
                modifier = Modifier.size(13.dp),
                strokeWidth = 2.dp,
                indicatorColor = Color(0xFF00E676)
            )
        } else {
            Text(
                text = Formatters.formatTime(uiState.lastRefreshMs),
                color = Color(0xFF8A99AD),
                fontSize = 10.sp
            )
        }
    }
}

@Composable
private fun MarketStatusLine(marketStatus: MarketStatus?) {
    val dotColor = when {
        marketStatus == null -> Color(0xFF6B7B90)
        marketStatus.isOpen -> Color(0xFF00E676)
        marketStatus.sessionLabel == "PRE-MKT" -> Color(0xFFFFAB40)
        marketStatus.sessionLabel == "AFTER HRS" -> Color(0xFF40C4FF)
        else -> Color(0xFF8A99AD)
    }
    val label = if (marketStatus != null) {
        "${marketStatus.sessionLabel} • ${marketStatus.detailLabel}"
    } else {
        "MKT • Checking hours..."
    }

    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center,
        modifier = Modifier.padding(horizontal = 10.dp, vertical = 2.dp)
    ) {
        Box(
            modifier = Modifier
                .size(6.dp)
                .clip(CircleShape)
                .background(dotColor)
        )
        Spacer(modifier = Modifier.width(5.dp))
        Text(
            text = label,
            color = if (marketStatus?.isOpen == true) Color(0xFF00E676) else Color(0xFFB0BEC5),
            fontSize = 10.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@Composable
private fun StockQuoteRow(
    symbol: String,
    quote: StockQuote?,
    onClick: () -> Unit
) {
    val isPositive = quote?.isPositive ?: true
    val badgeBg = if (isPositive) Color(0xFF0E2E1E) else Color(0xFF331418)
    val badgeText = if (isPositive) Color(0xFF00E676) else Color(0xFFFF5252)

    Row(
        modifier = Modifier
            .fillMaxWidth(0.94f)
            .clip(RoundedCornerShape(18.dp))
            .background(Color(0xFF141922))
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1.1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = symbol,
                    color = Color.White,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                if (quote?.isStreamingLive == true) {
                    Spacer(modifier = Modifier.width(4.dp))
                    Box(
                        modifier = Modifier
                            .size(5.dp)
                            .clip(CircleShape)
                            .background(Color(0xFF00E676))
                    )
                }
            }
            Text(
                text = quote?.source?.shortBadge ?: "Loading...",
                color = Color(0xFF7D8DA1),
                fontSize = 9.sp,
                maxLines = 1
            )
        }

        if (quote != null && quote.sparkline.size >= 2) {
            SparklineChart(
                points = quote.sparkline,
                isPositive = quote.isPositive,
                referencePrice = quote.previousClose,
                strokeWidthPx = 2.5f,
                modifier = Modifier
                    .width(40.dp)
                    .height(22.dp)
                    .padding(horizontal = 4.dp)
            )
        }

        Column(
            horizontalAlignment = Alignment.End,
            modifier = Modifier.weight(1.15f)
        ) {
            Text(
                text = if (quote != null) Formatters.formatPrice(quote.price) else "--",
                color = Color.White,
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1
            )
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(badgeBg)
                    .padding(horizontal = 5.dp, vertical = 1.dp)
            ) {
                Text(
                    text = if (quote != null) Formatters.formatPercent(quote.changePercent) else "--",
                    color = badgeText,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1
                )
            }
        }
    }
}
