package com.pixelwatch.pcstats

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.rotary.onRotaryScrollEvent
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.ScalingLazyListState
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.HorizontalPageIndicator
import androidx.wear.compose.material.PageIndicatorState
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import androidx.wear.compose.material.ToggleChip
import androidx.wear.compose.material.ToggleChipDefaults
import kotlinx.coroutines.delay
import kotlin.math.roundToInt

private val BgBlack = Color(0xFF000000)
private val CardBg = Color(0xFF121821)
private val TrackColor = Color(0xFF232D3B)
private val CpuBlue = Color(0xFF38BDF8)
private val RamPurple = Color(0xFFA78BFA)
private val BatGreen = Color(0xFF34D399)
private val NetTeal = Color(0xFF2DD4BF)
private val GpuOrange = Color(0xFFFB923C)
private val DiskPink = Color(0xFFF472B6)
private val WarnAmber = Color(0xFFFBBF24)
private val AlertRed = Color(0xFFF87171)
private val MutedText = Color(0xFF94A3B8)

@Composable
fun PcStatsApp(
    state: StatsUiState,
    onManualRefresh: () -> Unit,
    onCycleInterval: () -> Unit,
    onToggleKeepScreenOn: () -> Unit,
    onToggleAlerts: () -> Unit,
    onSaveHost: (String) -> Unit,
) {
    var editingHost by remember { mutableStateOf(false) }

    if (editingHost) {
        HostEditorScreen(
            currentHost = state.host,
            onSave = { newHost ->
                onSaveHost(newHost)
                editingHost = false
            },
            onCancel = { editingHost = false },
        )
        return
    }

    val pagerState = rememberPagerState(initialPage = 0, pageCount = { 3 })
    val indicatorState = remember(pagerState) {
        object : PageIndicatorState {
            override val pageOffset: Float
                get() = pagerState.currentPageOffsetFraction
            override val selectedPage: Int
                get() = pagerState.currentPage
            override val pageCount: Int
                get() = pagerState.pageCount
        }
    }

    // Show pager dots on Page 1 and only while actively swiping horizontally,
    // so scrollable lists on Pages 2 & 3 never have dots overlapping text.
    val indicatorVisible = pagerState.currentPage == 0 || pagerState.isScrollInProgress

    Scaffold(
        modifier = Modifier
            .fillMaxSize()
            .background(BgBlack),
        timeText = {
            if (pagerState.currentPage == 0) {
                TimeText()
            }
        },
        pageIndicator = {
            AnimatedVisibility(
                visible = indicatorVisible,
                enter = fadeIn(tween(150)),
                exit = fadeOut(tween(300)),
            ) {
                HorizontalPageIndicator(
                    pageIndicatorState = indicatorState,
                    modifier = Modifier.padding(bottom = 4.dp),
                )
            }
        },
    ) {
        HorizontalPager(
            state = pagerState,
            modifier = Modifier.fillMaxSize(),
        ) { page ->
            when (page) {
                0 -> DashboardPage(
                    state = state,
                    onManualRefresh = onManualRefresh,
                )
                1 -> HardwarePage(
                    state = state,
                    isActive = pagerState.currentPage == 1,
                )
                else -> ProcessesAndControlsPage(
                    state = state,
                    isActive = pagerState.currentPage == 2,
                    onManualRefresh = onManualRefresh,
                    onCycleInterval = onCycleInterval,
                    onToggleKeepScreenOn = onToggleKeepScreenOn,
                    onToggleAlerts = onToggleAlerts,
                    onEditHost = { editingHost = true },
                )
            }
        }
    }
}

@Composable
private fun DashboardPage(
    state: StatsUiState,
    onManualRefresh: () -> Unit,
) {
    val haptics = LocalHapticFeedback.current
    val stats = state.stats

    var nowMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(state.connection, state.lastSuccessMs) {
        if (state.connection == ConnectionState.OFFLINE && state.lastSuccessMs != null) {
            while (true) {
                nowMs = System.currentTimeMillis()
                delay(1_000L)
            }
        }
    }

    val pulseTransition = rememberInfiniteTransition(label = "livePulse")
    val pulseAlpha by pulseTransition.animateFloat(
        initialValue = 1f,
        targetValue = 0.35f,
        animationSpec = infiniteRepeatable(
            animation = tween(900),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "pulseAlpha",
    )

    val statusColor = when (state.connection) {
        ConnectionState.LIVE -> BatGreen
        ConnectionState.CONNECTING -> WarnAmber
        ConnectionState.OFFLINE -> AlertRed
    }

    val latencyColor = when {
        state.latencyMs == null -> MutedText
        state.latencyMs < 40L -> BatGreen
        state.latencyMs <= 120L -> WarnAmber
        else -> AlertRed
    }

    val cpuColor = usageColor(stats?.cpuPercent, CpuBlue, 65f, 85f)
    val ramColor = usageColor(stats?.ramPercent, RamPurple, 75f, 90f)
    val batPercent = stats?.batteryPercent
    val batColor = when {
        batPercent == null -> MutedText
        batPercent <= 15 && stats.batteryPlugged != true -> AlertRed
        batPercent <= 30 && stats.batteryPlugged != true -> WarnAmber
        else -> BatGreen
    }

    val cpuSub = buildString {
        stats?.cpuTempC?.let { append("${it.roundToInt()}°") }
        if (stats?.fanRpm != null && stats.fanRpm >= 3500) {
            if (isNotEmpty()) append(" ")
            append("↻")
        } else if (isEmpty()) {
            stats?.cpuFreqGhz?.let { append("${it}G") }
        }
    }

    val batSub = when {
        stats == null -> ""
        stats.batteryPlugged == true -> stats.batteryWatts?.takeIf { it > 0f }?.let { "⚡${formatGb(it)}W" } ?: "⚡"
        else -> formatEta(stats.batteryEtaMin) ?: stats.batteryWatts?.let { "${formatGb(it)}W" } ?: ""
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(BgBlack)
            .clickable {
                haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                onManualRefresh()
            },
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(top = 20.dp, bottom = 14.dp, start = 10.dp, end = 10.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            // Host pill with live pulsing dot + color-coded latency
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center,
                modifier = Modifier
                    .clip(RoundedCornerShape(50))
                    .background(CardBg)
                    .padding(horizontal = 9.dp, vertical = 3.dp),
            ) {
                Box(
                    modifier = Modifier
                        .size(6.dp)
                        .alpha(if (state.connection == ConnectionState.LIVE) pulseAlpha else 1f)
                        .clip(CircleShape)
                        .background(statusColor),
                )
                Spacer(modifier = Modifier.width(5.dp))
                Text(
                    text = stats?.hostname ?: when (state.connection) {
                        ConnectionState.CONNECTING -> "Connecting…"
                        ConnectionState.OFFLINE -> "Offline"
                        ConnectionState.LIVE -> "Linux"
                    },
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = Color.White,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (state.connection == ConnectionState.LIVE && state.latencyMs != null) {
                    Spacer(modifier = Modifier.width(5.dp))
                    Text(
                        text = "${state.latencyMs}ms",
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Medium,
                        color = latencyColor,
                    )
                }
            }

            // CPU hero gauge
            StatRing(
                label = "CPU",
                percent = stats?.cpuPercent ?: 0f,
                valueText = stats?.let { "${it.cpuPercent.roundToInt()}%" } ?: "—",
                subText = cpuSub,
                color = cpuColor,
                size = 84.dp,
                strokeWidth = 8.dp,
                valueSize = 22.sp,
            )

            // RAM & Battery side-by-side gauges
            Row(
                horizontalArrangement = Arrangement.spacedBy(14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                StatRing(
                    label = "RAM",
                    percent = stats?.ramPercent ?: 0f,
                    valueText = stats?.let { "${it.ramPercent.roundToInt()}%" } ?: "—",
                    subText = stats?.let { "${formatGb(it.ramUsedGb)}G" } ?: "",
                    color = ramColor,
                    size = 68.dp,
                    strokeWidth = 6.5.dp,
                    valueSize = 16.sp,
                )
                StatRing(
                    label = if (stats?.batteryPlugged == true) "CHG" else "BAT",
                    percent = batPercent?.toFloat() ?: if (stats?.batteryPlugged == true) 100f else 0f,
                    valueText = batPercent?.let { "$it%" } ?: if (stats?.batteryPlugged == true) "AC" else "—",
                    subText = batSub,
                    color = batColor,
                    size = 68.dp,
                    strokeWidth = 6.5.dp,
                    valueSize = 16.sp,
                )
            }

            // Live network speed / stale footer
            Text(
                text = when {
                    state.connection == ConnectionState.OFFLINE && stats == null -> state.host
                    state.connection == ConnectionState.OFFLINE -> {
                        val age = formatAge(state.lastSuccessMs, nowMs)
                        if (age.isNotEmpty()) "$age • tap retry" else "Stale • tap retry"
                    }
                    stats != null ->
                        "↓${formatBytesPerSec(stats.netRxBps)} ↑${formatBytesPerSec(stats.netTxBps)} • ${state.intervalSeconds}s"
                    else -> "Tap to refresh"
                },
                fontSize = 10.sp,
                color = if (state.connection == ConnectionState.OFFLINE) WarnAmber else MutedText,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                textAlign = TextAlign.Center,
            )
        }
    }
}

@Composable
private fun HardwarePage(
    state: StatsUiState,
    isActive: Boolean,
) {
    val listState = rememberScalingLazyListState()
    val stats = state.stats

    RotaryScrollBox(listState = listState, isActive = isActive) {
        ScalingLazyColumn(
            state = listState,
            modifier = Modifier
                .fillMaxSize()
                .background(BgBlack),
            contentPadding = PaddingValues(top = 24.dp, bottom = 30.dp, start = 14.dp, end = 14.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            item {
                Text(
                    text = "Hardware",
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                    color = Color.White,
                )
            }

            item {
                SparklineCard(
                    title = if (state.peakCpuPercent > 0f) "Peak ${state.peakCpuPercent.roundToInt()}%" else "History",
                    cpuHistory = state.cpuHistory,
                    ramHistory = state.ramHistory,
                )
            }

            if (stats != null && stats.cpuPerCore.isNotEmpty()) {
                item {
                    PerCoreBarsCard(
                        cores = stats.cpuPerCore,
                        freqGhz = stats.cpuFreqGhz,
                    )
                }
            }

            if (stats != null && stats.gpuFreqMhz != null && stats.gpuMaxFreqMhz != null && stats.gpuMaxFreqMhz > 0) {
                item {
                    val activeMhz = stats.gpuActFreqMhz ?: stats.gpuFreqMhz
                    val gpuPct = (activeMhz.toFloat() / stats.gpuMaxFreqMhz.toFloat() * 100f).coerceIn(0f, 100f)
                    ProgressBarCard(
                        title = "GPU Clock",
                        rightText = "${activeMhz}/${stats.gpuMaxFreqMhz}M",
                        percent = gpuPct,
                        color = GpuOrange,
                    )
                }
            }

            if (stats != null) {
                item {
                    NetworkCard(
                        iface = stats.netIface,
                        rxBps = stats.netRxBps,
                        txBps = stats.netTxBps,
                        wifiSignalDbm = stats.wifiSignalDbm,
                        wifiBitrateMbps = stats.wifiBitrateMbps,
                        rxHistory = state.netRxHistory,
                        txHistory = state.netTxHistory,
                    )
                }
                item {
                    val freeSuffix = stats.diskFreeGb?.let { " (${formatGb(it)}G free)" } ?: ""
                    ProgressBarCard(
                        title = "Disk /",
                        rightText = "${formatGb(stats.diskUsedGb)}/${formatGb(stats.diskTotalGb)}G",
                        subtitle = freeSuffix.trim().ifEmpty { null },
                        percent = stats.diskPercent,
                        color = DiskPink,
                    )
                }
                if (stats.swapPercent > 0f) {
                    item {
                        ProgressBarCard(
                            title = "Swap",
                            rightText = "${stats.swapPercent.roundToInt()}%",
                            percent = stats.swapPercent,
                            color = RamPurple,
                        )
                    }
                }
                item {
                    val tempText = buildString {
                        stats.cpuTempC?.let { append("CPU ${it.roundToInt()}°") }
                        stats.nvmeTempC?.let {
                            if (isNotEmpty()) append(" • ")
                            append("SSD ${it.roundToInt()}°")
                        }
                        stats.wifiTempC?.let {
                            if (isNotEmpty()) append(" • ")
                            append("WiFi ${it.roundToInt()}°")
                        }
                    }.ifEmpty { "—" }
                    MetricRow(
                        title = state.peakCpuTempC?.let { "Temps (${it.roundToInt()}° pk)" } ?: "Temps",
                        value = tempText,
                        accent = if ((stats.cpuTempC ?: 0f) >= 80f) WarnAmber else CpuBlue,
                    )
                }
                if (stats.fanRpm != null) {
                    item {
                        MetricRow(
                            title = "Fan",
                            value = "${stats.fanRpm} RPM",
                            accent = NetTeal,
                        )
                    }
                }
                if (stats.batteryWatts != null || stats.batteryHealthPct != null || stats.batteryCycles != null) {
                    item {
                        BatteryDetailsCard(stats = stats)
                    }
                }
                if (stats.loadAvg.isNotEmpty()) {
                    item {
                        MetricRow(
                            title = "Load",
                            value = stats.loadAvg.joinToString(" / ") {
                                ((it * 100f).roundToInt() / 100f).toString()
                            },
                            accent = CpuBlue,
                        )
                    }
                }
                item {
                    MetricRow(
                        title = "Uptime",
                        value = "${formatUptime(stats.uptimeSeconds)}${if (stats.processCount > 0) " • ${stats.processCount}p" else ""}",
                        accent = MutedText,
                    )
                }
            } else if (state.errorMessage != null) {
                item {
                    MetricRow(
                        title = "Error",
                        value = state.errorMessage,
                        accent = AlertRed,
                    )
                }
            }
        }
    }
}

@Composable
private fun ProcessesAndControlsPage(
    state: StatsUiState,
    isActive: Boolean,
    onManualRefresh: () -> Unit,
    onCycleInterval: () -> Unit,
    onToggleKeepScreenOn: () -> Unit,
    onToggleAlerts: () -> Unit,
    onEditHost: () -> Unit,
) {
    val haptics = LocalHapticFeedback.current
    val listState = rememberScalingLazyListState()
    val stats = state.stats

    RotaryScrollBox(listState = listState, isActive = isActive) {
        ScalingLazyColumn(
            state = listState,
            modifier = Modifier
                .fillMaxSize()
                .background(BgBlack),
            contentPadding = PaddingValues(top = 24.dp, bottom = 30.dp, start = 14.dp, end = 14.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            item {
                Text(
                    text = "Procs & Settings",
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                    color = Color.White,
                )
            }

            if (stats != null && stats.topCpu.isNotEmpty()) {
                item {
                    ProcessListCard(
                        title = "Top CPU",
                        processes = stats.topCpu,
                        accent = CpuBlue,
                        valueSelector = { it.cpu },
                        labelSelector = { "${formatGb(it.cpu)}%" },
                    )
                }
            }

            if (stats != null && stats.topMem.isNotEmpty()) {
                item {
                    ProcessListCard(
                        title = "Top RAM",
                        processes = stats.topMem,
                        accent = RamPurple,
                        valueSelector = { it.mem },
                        labelSelector = { proc ->
                            proc.memMb?.let { formatMb(it) } ?: "${formatGb(proc.mem)}%"
                        },
                    )
                }
            }

            item {
                Chip(
                    onClick = {
                        haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        onManualRefresh()
                    },
                    label = {
                        Text(
                            text = if (state.isRefreshing) "Refreshing…" else "Refresh Now",
                            fontSize = 12.sp,
                        )
                    },
                    colors = ChipDefaults.secondaryChipColors(backgroundColor = CardBg),
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            item {
                Chip(
                    onClick = {
                        haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        onCycleInterval()
                    },
                    label = { Text("Interval: ${state.intervalSeconds}s", fontSize = 12.sp) },
                    secondaryLabel = { Text("Cycle 1s / 2s / 5s / 10s", fontSize = 10.sp) },
                    colors = ChipDefaults.secondaryChipColors(backgroundColor = CardBg),
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            item {
                ToggleChip(
                    checked = state.keepScreenOn,
                    onCheckedChange = {
                        haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                        onToggleKeepScreenOn()
                    },
                    label = { Text("Keep Awake", fontSize = 12.sp) },
                    toggleControl = {
                        Box(
                            modifier = Modifier
                                .size(12.dp)
                                .clip(CircleShape)
                                .background(if (state.keepScreenOn) BatGreen else TrackColor),
                        )
                    },
                    colors = ToggleChipDefaults.toggleChipColors(
                        checkedStartBackgroundColor = CardBg,
                        checkedEndBackgroundColor = CardBg,
                        uncheckedStartBackgroundColor = CardBg,
                        uncheckedEndBackgroundColor = CardBg,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            item {
                ToggleChip(
                    checked = state.alertsEnabled,
                    onCheckedChange = {
                        haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                        onToggleAlerts()
                    },
                    label = { Text("Haptic Alerts", fontSize = 12.sp) },
                    secondaryLabel = { Text("CPU ≥90° or bat ≤15%", fontSize = 9.sp) },
                    toggleControl = {
                        Box(
                            modifier = Modifier
                                .size(12.dp)
                                .clip(CircleShape)
                                .background(if (state.alertsEnabled) WarnAmber else TrackColor),
                        )
                    },
                    colors = ToggleChipDefaults.toggleChipColors(
                        checkedStartBackgroundColor = CardBg,
                        checkedEndBackgroundColor = CardBg,
                        uncheckedStartBackgroundColor = CardBg,
                        uncheckedEndBackgroundColor = CardBg,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            item {
                Chip(
                    onClick = onEditHost,
                    label = { Text("Edit Host", fontSize = 12.sp) },
                    secondaryLabel = {
                        Text(
                            text = state.host,
                            fontSize = 10.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    },
                    colors = ChipDefaults.secondaryChipColors(backgroundColor = CardBg),
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            item {
                Text(
                    text = buildString {
                        append("v3.0")
                        stats?.let { append(" • srv v${it.version}") }
                        state.latencyMs?.let { append(" • ${it}ms") }
                    },
                    fontSize = 10.sp,
                    color = MutedText,
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}

@Composable
private fun RotaryScrollBox(
    listState: ScalingLazyListState,
    isActive: Boolean,
    content: @Composable () -> Unit,
) {
    val focusRequester = remember { FocusRequester() }

    LaunchedEffect(isActive) {
        if (isActive) {
            focusRequester.requestFocus()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .onRotaryScrollEvent { event ->
                listState.dispatchRawDelta(event.verticalScrollPixels)
                true
            }
            .focusRequester(focusRequester)
            .focusable(),
    ) {
        content()
        PositionIndicator(scalingLazyListState = listState)
    }
}

@Composable
private fun StatRing(
    label: String,
    percent: Float,
    valueText: String,
    subText: String,
    color: Color,
    size: Dp,
    strokeWidth: Dp,
    valueSize: TextUnit,
) {
    val animatedPercent by animateFloatAsState(
        targetValue = percent.coerceIn(0f, 100f),
        animationSpec = tween(durationMillis = 450),
        label = label,
    )

    Box(
        modifier = Modifier.size(size),
        contentAlignment = Alignment.Center,
    ) {
        Canvas(modifier = Modifier.fillMaxSize()) {
            val strokePx = strokeWidth.toPx()
            val inset = strokePx / 2f
            val arcSize = Size(this.size.width - strokePx, this.size.height - strokePx)
            val topLeft = Offset(inset, inset)
            val startAngle = 135f
            val fullSweep = 270f

            drawArc(
                color = TrackColor,
                startAngle = startAngle,
                sweepAngle = fullSweep,
                useCenter = false,
                topLeft = topLeft,
                size = arcSize,
                style = Stroke(width = strokePx, cap = StrokeCap.Round),
            )
            if (animatedPercent > 0.5f) {
                drawArc(
                    color = color,
                    startAngle = startAngle,
                    sweepAngle = fullSweep * (animatedPercent / 100f),
                    useCenter = false,
                    topLeft = topLeft,
                    size = arcSize,
                    style = Stroke(width = strokePx, cap = StrokeCap.Round),
                )
            }
        }

        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Text(
                text = label,
                fontSize = 9.sp,
                fontWeight = FontWeight.Medium,
                color = MutedText,
            )
            Text(
                text = valueText,
                fontSize = valueSize,
                fontWeight = FontWeight.Bold,
                color = Color.White,
            )
            if (subText.isNotEmpty()) {
                Text(
                    text = subText,
                    fontSize = 9.sp,
                    color = color,
                    maxLines = 1,
                )
            }
        }
    }
}

@Composable
private fun SparklineCard(
    title: String,
    cpuHistory: List<Float>,
    ramHistory: List<Float>,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(CardBg)
            .padding(horizontal = 10.dp, vertical = 8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(text = "CPU", fontSize = 10.sp, color = CpuBlue, fontWeight = FontWeight.SemiBold)
            Text(text = title, fontSize = 10.sp, color = MutedText)
            Text(text = "RAM", fontSize = 10.sp, color = RamPurple, fontWeight = FontWeight.SemiBold)
        }
        Spacer(modifier = Modifier.height(5.dp))
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(42.dp),
        ) {
            val midY = size.height / 2f
            drawLine(
                color = TrackColor,
                start = Offset(0f, midY),
                end = Offset(size.width, midY),
                strokeWidth = 1.dp.toPx(),
            )
            drawSeriesWithFill(ramHistory, RamPurple, 100f, fillAlpha = 0.14f)
            drawSeriesWithFill(cpuHistory, CpuBlue, 100f, fillAlpha = 0.22f)
        }
    }
}

@Composable
private fun PerCoreBarsCard(
    cores: List<Float>,
    freqGhz: Float?,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(CardBg)
            .padding(horizontal = 10.dp, vertical = 8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = freqGhz?.let { "${cores.size}c • ${it}GHz" } ?: "${cores.size} Cores",
                fontSize = 10.sp,
                color = MutedText,
            )
            val peak = cores.maxOrNull()?.roundToInt() ?: 0
            Text("peak $peak%", fontSize = 10.sp, color = CpuBlue, fontWeight = FontWeight.SemiBold)
        }
        Spacer(modifier = Modifier.height(6.dp))
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(28.dp),
        ) {
            val count = cores.size.coerceAtLeast(1)
            val gap = 4.dp.toPx()
            val barWidth = ((size.width - gap * (count - 1)) / count).coerceAtLeast(2f)
            cores.forEachIndexed { idx, value ->
                val x = idx * (barWidth + gap)
                drawRoundRect(
                    color = TrackColor,
                    topLeft = Offset(x, 0f),
                    size = Size(barWidth, size.height),
                    cornerRadius = CornerRadius(3.dp.toPx(), 3.dp.toPx()),
                )
                val frac = (value / 100f).coerceIn(0.05f, 1f)
                val h = size.height * frac
                drawRoundRect(
                    color = usageColor(value, CpuBlue, 65f, 85f),
                    topLeft = Offset(x, size.height - h),
                    size = Size(barWidth, h),
                    cornerRadius = CornerRadius(3.dp.toPx(), 3.dp.toPx()),
                )
            }
        }
    }
}

@Composable
private fun NetworkCard(
    iface: String?,
    rxBps: Long,
    txBps: Long,
    wifiSignalDbm: Int?,
    wifiBitrateMbps: Float?,
    rxHistory: List<Float>,
    txHistory: List<Float>,
) {
    val maxRx = rxHistory.maxOrNull() ?: 0f
    val maxTx = txHistory.maxOrNull() ?: 0f
    val peak = maxOf(maxRx, maxTx, 10f)
    val linkText = buildString {
        iface?.let { append(it) }
        wifiSignalDbm?.let {
            if (isNotEmpty()) append(" ")
            append("${it}dBm")
        }
        wifiBitrateMbps?.let {
            if (isNotEmpty()) append(" • ")
            append("${it.roundToInt()}M")
        }
    }.ifEmpty { "Net" }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(CardBg)
            .padding(horizontal = 10.dp, vertical = 8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "↓ ${formatBytesPerSec(rxBps)}",
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
                color = NetTeal,
            )
            Text(
                text = "↑ ${formatBytesPerSec(txBps)}",
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
                color = CpuBlue,
            )
        }
        Text(
            text = linkText,
            fontSize = 9.sp,
            color = MutedText,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (rxHistory.size >= 2 || txHistory.size >= 2) {
            Spacer(modifier = Modifier.height(5.dp))
            Canvas(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(26.dp),
            ) {
                drawSeriesWithFill(txHistory, CpuBlue, peak, fillAlpha = 0.12f)
                drawSeriesWithFill(rxHistory, NetTeal, peak, fillAlpha = 0.22f)
            }
        }
    }
}

@Composable
private fun BatteryDetailsCard(stats: PcStats) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(CardBg)
            .padding(horizontal = 11.dp, vertical = 7.dp),
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text("Battery", fontSize = 11.sp, color = MutedText)
            val powerText = stats.batteryWatts?.let {
                val sign = if (stats.batteryPlugged == true) "+" else "−"
                "$sign${formatGb(it)}W"
            } ?: stats.batteryStatus
            Text(powerText, fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = BatGreen)
        }
        val meta = buildString {
            stats.batteryHealthPct?.let { append("Health ${formatGb(it)}%") }
            stats.batteryCycles?.let {
                if (isNotEmpty()) append(" • ")
                append("${it} cyc")
            }
            stats.batteryChargeLimit?.let {
                if (isNotEmpty()) append(" • ")
                append("Cap $it%")
            }
        }
        if (meta.isNotEmpty()) {
            Text(
                text = meta,
                fontSize = 9.sp,
                color = MutedText,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun ProgressBarCard(
    title: String,
    rightText: String,
    percent: Float,
    color: Color,
    subtitle: String? = null,
) {
    val anim by animateFloatAsState(
        targetValue = (percent / 100f).coerceIn(0f, 1f),
        animationSpec = tween(400),
        label = title,
    )
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(CardBg)
            .padding(horizontal = 11.dp, vertical = 7.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(title, fontSize = 11.sp, color = MutedText)
            Text(rightText, fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = color)
        }
        if (subtitle != null) {
            Text(subtitle, fontSize = 9.sp, color = MutedText)
        }
        Spacer(modifier = Modifier.height(5.dp))
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(5.dp)
                .clip(RoundedCornerShape(50))
                .background(TrackColor),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxHeight()
                    .fillMaxWidth(anim)
                    .clip(RoundedCornerShape(50))
                    .background(color),
            )
        }
    }
}

@Composable
private fun ProcessListCard(
    title: String,
    processes: List<ProcessStat>,
    accent: Color,
    valueSelector: (ProcessStat) -> Float,
    labelSelector: (ProcessStat) -> String,
) {
    val scaleMax = (processes.maxOfOrNull(valueSelector) ?: 10f).coerceAtLeast(10f)
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(CardBg)
            .padding(horizontal = 10.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Text(title, fontSize = 10.sp, color = accent, fontWeight = FontWeight.SemiBold)
        processes.forEach { proc ->
            val v = valueSelector(proc)
            Column {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = proc.name,
                        fontSize = 10.sp,
                        color = Color.White,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(
                        text = labelSelector(proc),
                        fontSize = 10.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = accent,
                    )
                }
                Spacer(modifier = Modifier.height(2.dp))
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(3.dp)
                        .clip(RoundedCornerShape(50))
                        .background(TrackColor),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxHeight()
                            .fillMaxWidth((v / scaleMax).coerceIn(0.04f, 1f))
                            .clip(RoundedCornerShape(50))
                            .background(accent),
                    )
                }
            }
        }
    }
}

private fun DrawScope.drawSeriesWithFill(
    points: List<Float>,
    color: Color,
    maxValue: Float,
    fillAlpha: Float,
) {
    if (points.size < 2 || maxValue <= 0f) return
    val stepX = size.width / (points.size - 1).coerceAtLeast(1)
    val linePath = Path()
    val fillPath = Path()
    points.forEachIndexed { index, value ->
        val x = index * stepX
        val norm = (value / maxValue).coerceIn(0f, 1f)
        val y = size.height - norm * (size.height - 2.dp.toPx()) - 1.dp.toPx()
        if (index == 0) {
            linePath.moveTo(x, y)
            fillPath.moveTo(x, size.height)
            fillPath.lineTo(x, y)
        } else {
            linePath.lineTo(x, y)
            fillPath.lineTo(x, y)
        }
    }
    fillPath.lineTo(size.width, size.height)
    fillPath.close()

    drawPath(
        path = fillPath,
        brush = Brush.verticalGradient(
            colors = listOf(color.copy(alpha = fillAlpha), Color.Transparent),
        ),
    )
    drawPath(
        path = linePath,
        color = color,
        style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round),
    )
}

@Composable
private fun MetricRow(
    title: String,
    value: String,
    accent: Color,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(CardBg)
            .padding(horizontal = 11.dp, vertical = 7.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = title, fontSize = 11.sp, color = MutedText)
        Spacer(modifier = Modifier.width(8.dp))
        Text(
            text = value,
            fontSize = 11.sp,
            fontWeight = FontWeight.SemiBold,
            color = accent,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

private fun usageColor(value: Float?, base: Color, warn: Float, alert: Float): Color = when {
    value == null -> base.copy(alpha = 0.4f)
    value >= alert -> AlertRed
    value >= warn -> WarnAmber
    else -> base
}

@Composable
private fun HostEditorScreen(
    currentHost: String,
    onSave: (String) -> Unit,
    onCancel: () -> Unit,
) {
    var text by remember(currentHost) { mutableStateOf(currentHost) }
    val error = remember(text) { validateHostInput(text) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(BgBlack)
            .padding(horizontal = 18.dp, vertical = 16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Text(
            text = "PC IP:Port",
            fontSize = 13.sp,
            fontWeight = FontWeight.Bold,
            color = Color.White,
        )
        Spacer(modifier = Modifier.height(8.dp))
        BasicTextField(
            value = text,
            onValueChange = { text = it },
            singleLine = true,
            textStyle = TextStyle(
                color = Color.White,
                fontSize = 13.sp,
                fontFamily = FontFamily.Monospace,
                textAlign = TextAlign.Center,
            ),
            cursorBrush = SolidColor(CpuBlue),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(CardBg)
                .border(
                    1.dp,
                    if (error != null) AlertRed.copy(alpha = 0.8f) else CpuBlue.copy(alpha = 0.6f),
                    RoundedCornerShape(12.dp),
                )
                .padding(horizontal = 10.dp, vertical = 8.dp),
        )
        Spacer(modifier = Modifier.height(4.dp))
        Text(
            text = error ?: "Port defaults to :8765",
            fontSize = 9.sp,
            color = if (error != null) AlertRed else MutedText,
            maxLines = 1,
        )
        Spacer(modifier = Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Button(
                onClick = onCancel,
                colors = ButtonDefaults.secondaryButtonColors(backgroundColor = CardBg),
                modifier = Modifier.size(42.dp),
            ) {
                Text("✕", fontSize = 15.sp, color = Color.White)
            }
            Button(
                onClick = { onSave(normalizeHost(text)) },
                enabled = error == null,
                colors = ButtonDefaults.primaryButtonColors(backgroundColor = CpuBlue),
                modifier = Modifier.size(42.dp),
            ) {
                Text("✓", fontSize = 16.sp, color = BgBlack, fontWeight = FontWeight.Bold)
            }
        }
        Spacer(modifier = Modifier.height(6.dp))
        Text(
            text = "Reset to $DEFAULT_HOST",
            fontSize = 9.sp,
            color = CpuBlue,
            modifier = Modifier
                .clip(RoundedCornerShape(8.dp))
                .clickable { text = DEFAULT_HOST }
                .padding(horizontal = 6.dp, vertical = 2.dp),
        )
    }
}
