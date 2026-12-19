package com.pixelwatch.stocks.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.rotary.onRotaryScrollEvent
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import kotlinx.coroutines.launch

private val POPULAR_TICKERS = listOf(
    "AAPL", "GOOGL", "MSFT", "NVDA", "AMZN", "META",
    "TSLA", "AMD", "NFLX", "PLTR", "SPY", "QQQ", "BTC-USD", "ETH-USD"
)

@Composable
fun AddTickerScreen(
    existingSymbols: List<String>,
    onAddTicker: (String) -> Unit
) {
    var input by remember { mutableStateOf("") }
    val listState = rememberScalingLazyListState()
    val focusRequester = remember { FocusRequester() }
    val coroutineScope = rememberCoroutineScope()

    LaunchedEffect(Unit) {
        focusRequester.requestFocus()
    }

    val availablePopular = remember(existingSymbols) {
        POPULAR_TICKERS.filterNot { existingSymbols.contains(it) }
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
                Text(
                    text = "Add Stock / ETF",
                    color = Color.White,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Bold
                )
            }

            item {
                Row(
                    modifier = Modifier
                        .fillMaxWidth(0.92f)
                        .clip(RoundedCornerShape(16.dp))
                        .background(Color(0xFF161D27))
                        .padding(horizontal = 12.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Box(modifier = Modifier.weight(1f)) {
                        if (input.isEmpty()) {
                            Text(
                                text = "Type ticker (e.g. AAPL)",
                                color = Color(0xFF6B7B90),
                                fontSize = 12.sp
                            )
                        }
                        BasicTextField(
                            value = input,
                            onValueChange = { input = it.uppercase().take(12) },
                            singleLine = true,
                            textStyle = TextStyle(
                                color = Color.White,
                                fontSize = 13.sp,
                                fontWeight = FontWeight.SemiBold
                            ),
                            cursorBrush = SolidColor(Color(0xFF00E676)),
                            keyboardOptions = KeyboardOptions(
                                capitalization = KeyboardCapitalization.Characters,
                                imeAction = ImeAction.Done
                            ),
                            keyboardActions = KeyboardActions(
                                onDone = {
                                    if (input.isNotBlank()) onAddTicker(input)
                                }
                            ),
                            modifier = Modifier.fillMaxWidth()
                        )
                    }
                }
            }

            if (input.isNotBlank()) {
                item {
                    Chip(
                        onClick = { onAddTicker(input) },
                        label = { Text("Add ${input.trim().uppercase()}", fontSize = 12.sp) },
                        colors = ChipDefaults.primaryChipColors(
                            backgroundColor = Color(0xFF00695C),
                            contentColor = Color.White
                        ),
                        modifier = Modifier.fillMaxWidth(0.85f)
                    )
                }
            }

            item {
                Text(
                    text = "Quick Pick",
                    color = Color(0xFF8A99AD),
                    fontSize = 11.sp,
                    modifier = Modifier.padding(top = 4.dp)
                )
            }

            items(availablePopular, key = { it }) { sym ->
                Chip(
                    onClick = { onAddTicker(sym) },
                    label = { Text(sym, fontSize = 13.sp, fontWeight = FontWeight.SemiBold) },
                    secondaryLabel = { Text("Tap to track live", fontSize = 10.sp) },
                    colors = ChipDefaults.secondaryChipColors(
                        backgroundColor = Color(0xFF141922),
                        contentColor = Color.White
                    ),
                    modifier = Modifier.fillMaxWidth(0.88f)
                )
            }
        }
    }
}
