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
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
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
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import com.pixelwatch.stocks.data.StockQuote
import kotlinx.coroutines.launch

@Composable
fun StockDetailScreen(
    symbol: String,
    quote: StockQuote?,
    canRemove: Boolean,
    onRefreshClick: () -> Unit,
    onRemoveClick: () -> Unit
) {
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
                Column(
                    horizontalAlignment = Alignment.CenterHorizontally,
                    modifier = Modifier.padding(horizontal = 12.dp)
                ) {
                    Text(
                        text = symbol,
                        color = Color.White,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold
                    )
                    if (!quote?.name.isNullOrBlank()) {
                        Text(
                            text = quote?.name.orEmpty(),
                            color = Color(0xFF8A99AD),
                            fontSize = 10.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            textAlign = TextAlign.Center
                        )
                    }
                }
            }

            item {
                if (quote == null) {
                    Text(
                        text = "Fetching quote...",
                        color = Color(0xFF8A99AD),
                        fontSize = 13.sp,
                        modifier = Modifier.padding(vertical = 12.dp)
                    )
                } else {
                    val accent = if (quote.isPositive) Color(0xFF00E676) else Color(0xFFFF5252)
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(
                            text = Formatters.formatPrice(quote.price),
                            color = Color.White,
                            fontSize = 24.sp,
                            fontWeight = FontWeight.Bold
                        )
                        Text(
                            text = "${Formatters.formatChange(quote.change)} (${Formatters.formatPercent(quote.changePercent)})",
                            color = accent,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        Box(
                            modifier = Modifier
                                .fillMaxWidth(0.9f)
                                .height(58.dp)
                                .clip(RoundedCornerShape(12.dp))
                                .background(Color(0xFF10151D))
                                .padding(horizontal = 8.dp, vertical = 6.dp)
                        ) {
                            SparklineChart(
                                points = quote.sparkline.ifEmpty { listOf(quote.previousClose ?: quote.price, quote.price) },
                                isPositive = quote.isPositive,
                                referencePrice = quote.previousClose,
                                strokeWidthPx = 3.5f,
                                modifier = Modifier.fillMaxSize()
                            )
                        }
                    }
                }
            }

            if (quote != null) {
                item {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth(0.9f)
                            .clip(RoundedCornerShape(14.dp))
                            .background(Color(0xFF141922))
                            .padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        MetricRow("Source", if (quote.isStreamingLive) "${quote.source.displayName} (WS)" else quote.source.displayName)
                        MetricRow("Open", quote.open?.let { Formatters.formatPrice(it) } ?: "--")
                        MetricRow("High", quote.high?.let { Formatters.formatPrice(it) } ?: "--")
                        MetricRow("Low", quote.low?.let { Formatters.formatPrice(it) } ?: "--")
                        MetricRow("Prev Close", quote.previousClose?.let { Formatters.formatPrice(it) } ?: "--")
                        MetricRow("Volume", Formatters.formatVolume(quote.volume))
                        MetricRow("Updated", Formatters.formatTime(quote.timestampMs))
                    }
                }
            }

            item {
                Spacer(modifier = Modifier.height(4.dp))
                Chip(
                    onClick = onRefreshClick,
                    label = { Text("Refresh Quote", fontSize = 12.sp) },
                    colors = ChipDefaults.primaryChipColors(
                        backgroundColor = Color(0xFF1E3A5F),
                        contentColor = Color.White
                    ),
                    modifier = Modifier.fillMaxWidth(0.85f)
                )
            }

            if (canRemove) {
                item {
                    Chip(
                        onClick = onRemoveClick,
                        label = { Text("Remove $symbol", fontSize = 12.sp) },
                        colors = ChipDefaults.secondaryChipColors(
                            backgroundColor = Color(0xFF331418),
                            contentColor = Color(0xFFFF8A80)
                        ),
                        modifier = Modifier.fillMaxWidth(0.85f)
                    )
                }
            }
        }
    }
}

@Composable
private fun MetricRow(label: String, value: String) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Text(
            text = label,
            color = Color(0xFF8A99AD),
            fontSize = 11.sp
        )
        Text(
            text = value,
            color = Color.White,
            fontSize = 11.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}
