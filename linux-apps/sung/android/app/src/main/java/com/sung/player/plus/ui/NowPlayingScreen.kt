package com.sung.player.plus.ui

import androidx.compose.animation.core.*
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.audio.OfflineCacheManager
import com.sung.player.plus.lyrics.SungLyrics
import com.sung.player.plus.model.*
import com.sung.player.plus.playback.SungPlaybackService
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungColors
import kotlinx.coroutines.launch

/**
 * Full-screen Now Playing experience for Sung+ Pixel 10.
 * Features all 5 Stages ported from `sung-app/src/stage/`:
 *   Cover • Records (spinning vinyl) • Horizon • Words (synced lyrics + romanization) • Visualizer
 * Plus Sound/EQ/Speed/Pitch/Crossfade/Sleep/Stop-at-Time sheet and Queue reorder/save sheet.
 */
@Composable
fun NowPlayingScreen(
    snapshot: PlaybackSnapshot,
    store: SungLibraryStore,
    appearance: AppearanceSettings,
    currentRating: Double?,
    isLiked: Boolean,
    onDismiss: () -> Unit,
    onStageChange: (StageStyle) -> Unit,
    onToggleLike: (Track) -> Unit,
    onRate: (Track, Double) -> Unit,
    onShare: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onSaveOffline: (Track) -> Unit,
    onCoverAccent: (Color) -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val track = snapshot.current ?: return
    val svc = SungPlaybackService.instance

    var accent by remember(track.videoId) { mutableStateOf(SungColors.Accent) }
    var stage by remember(appearance.stageStyle) { mutableStateOf(appearance.stageStyle) }
    var showQueue by remember { mutableStateOf(false) }
    var showEffects by remember { mutableStateOf(false) }
    var showSleepDialog by remember { mutableStateOf(false) }
    var showSaveSessionDialog by remember { mutableStateOf(false) }
    var lyrics by remember(track.videoId) { mutableStateOf<Lyrics?>(null) }
    var lyricsLoading by remember(track.videoId) { mutableStateOf(false) }
    var showRomanized by remember { mutableStateOf(appearance.showRomanization) }
    var seekDraft by remember { mutableStateOf<Float?>(null) }

    val isOffline = remember(track.videoId, snapshot.streamInfo) {
        track.source == TrackSource.OFFLINE || OfflineCacheManager.isCached(context, track.videoId)
    }

    LaunchedEffect(track.videoId) {
        lyricsLoading = true
        lyrics = SungLyrics.find(track)
        lyricsLoading = false
    }

    val spinTransition = rememberInfiniteTransition(label = "vinyl")
    val vinylAngle by spinTransition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(tween(18000, easing = LinearEasing)),
        label = "vinylAngle",
    )

    val durationMs = snapshot.durationMs.coerceAtLeast(1L)
    val posFrac = seekDraft ?: (snapshot.positionMs.toFloat() / durationMs.toFloat()).coerceIn(0f, 1f)

    DynamicCoverBackdrop(
        accent = accent,
        enabled = appearance.dynamicBackdrop,
        intensity = appearance.backdropIntensity,
        modifier = Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing),
    ) {
        SeasonParticlesOverlay(effect = appearance.seasonEffect)

        Column(
            modifier = Modifier.fillMaxSize().padding(horizontal = 18.dp, vertical = 10.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            // Top bar
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Rounded.KeyboardArrowDown, "Close", tint = SungColors.TextHeading, modifier = Modifier.size(30.dp))
                }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        when {
                            snapshot.streamInfo?.clientUsed != null -> "${snapshot.streamInfo.clientUsed}${snapshot.streamInfo.loudnessLufs?.let { " • %.1f LUFS".format(it) }.orEmpty()}"
                            else -> "NOW PLAYING"
                        },
                        color = SungColors.AccentCyan,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    if (snapshot.sleepRemainingMs != null || snapshot.stopAtTimeLabel != null) {
                        Text(
                            if (snapshot.stopAtTimeLabel != null) "Stops at ${snapshot.stopAtTimeLabel}"
                            else "Sleep in ${formatMs(snapshot.sleepRemainingMs ?: 0L)}",
                            color = SungColors.Warn,
                            fontSize = 10.sp,
                        )
                    }
                }
                Row {
                    IconButton(onClick = { showEffects = true }) {
                        Icon(Icons.Rounded.Tune, "Audio Effects", tint = SungColors.TextPrimary)
                    }
                    IconButton(onClick = { showQueue = true }) {
                        Icon(Icons.Rounded.QueueMusic, "Queue", tint = SungColors.TextPrimary)
                    }
                }
            }

            // Stage Switcher
            Row(
                modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
            ) {
                StageStyle.entries.forEach { st ->
                    ModePill(st.label, stage == st) {
                        stage = st
                        onStageChange(st)
                    }
                }
            }

            // Main Stage Area
            Box(
                modifier = Modifier.weight(1f).fillMaxWidth().padding(vertical = 10.dp),
                contentAlignment = Alignment.Center,
            ) {
                when (stage) {
                    StageStyle.COVER -> {
                        ArtImage(
                            url = track.artUrl,
                            cornerRadius = 22.dp,
                            modifier = Modifier
                                .fillMaxWidth(0.86f)
                                .aspectRatio(1f)
                                .border(1.dp, accent.copy(alpha = 0.45f), RoundedCornerShape(22.dp)),
                            onBitmapLoaded = { bmp ->
                                val c = ImageCache.accentColor(bmp)
                                accent = c
                                onCoverAccent(c)
                            },
                        )
                    }
                    StageStyle.RECORDS -> {
                        Box(
                            modifier = Modifier
                                .size(290.dp)
                                .clip(CircleShape)
                                .background(Color(0xFF0A0C10))
                                .border(6.dp, Color(0xFF1F2433), CircleShape)
                                .rotate(if (snapshot.isPlaying) vinylAngle else 0f),
                            contentAlignment = Alignment.Center,
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(240.dp)
                                    .clip(CircleShape)
                                    .border(1.dp, Color.White.copy(alpha = 0.08f), CircleShape),
                            )
                            ArtImage(
                                url = track.artUrl,
                                cornerRadius = 110.dp,
                                modifier = Modifier.size(165.dp).border(3.dp, accent, CircleShape),
                                onBitmapLoaded = { bmp ->
                                    val c = ImageCache.accentColor(bmp)
                                    accent = c
                                    onCoverAccent(c)
                                },
                            )
                            Box(
                                modifier = Modifier.size(22.dp).clip(CircleShape).background(SungColors.Base)
                                    .border(2.dp, SungColors.CardBorder, CircleShape),
                            )
                        }
                    }
                    StageStyle.HORIZON -> {
                        Column(
                            modifier = Modifier.fillMaxSize(),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.Center,
                        ) {
                            ArtImage(
                                url = track.artUrl,
                                cornerRadius = 18.dp,
                                modifier = Modifier.fillMaxWidth().height(210.dp).border(1.dp, accent.copy(alpha = 0.4f), RoundedCornerShape(18.dp)),
                                onBitmapLoaded = { bmp -> val c = ImageCache.accentColor(bmp); accent = c; onCoverAccent(c) },
                            )
                            Spacer(Modifier.height(14.dp))
                            VisualizerSpectrum(
                                bands = snapshot.visualizerBands,
                                accent = accent,
                                modifier = Modifier.fillMaxWidth().height(72.dp),
                            )
                        }
                    }
                    StageStyle.VISUALIZER -> {
                        Column(
                            modifier = Modifier.fillMaxSize(),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.Center,
                        ) {
                            ArtImage(
                                url = track.artUrl,
                                cornerRadius = 20.dp,
                                modifier = Modifier.size(150.dp).border(2.dp, accent, RoundedCornerShape(20.dp)),
                                onBitmapLoaded = { bmp -> val c = ImageCache.accentColor(bmp); accent = c; onCoverAccent(c) },
                            )
                            Spacer(Modifier.height(28.dp))
                            VisualizerSpectrum(
                                bands = snapshot.visualizerBands,
                                accent = accent,
                                modifier = Modifier.fillMaxWidth().height(150.dp).padding(horizontal = 8.dp),
                            )
                        }
                    }
                    StageStyle.WORDS -> {
                        val lyr = lyrics
                        Column(modifier = Modifier.fillMaxSize()) {
                            Row(
                                modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    when {
                                        lyricsLoading -> "Finding lyrics…"
                                        lyr != null -> "${lyr.source} • ${if (lyr.synced) "Synced (tap to seek)" else "Plain"}"
                                        else -> "No lyrics found"
                                    },
                                    color = SungColors.TextMuted,
                                    fontSize = 11.sp,
                                )
                                TextButton(onClick = { showRomanized = !showRomanized }) {
                                    Text(if (showRomanized) "Latin: ON" else "Latin: OFF", color = SungColors.AccentCyan, fontSize = 11.sp)
                                }
                            }
                            when {
                                lyricsLoading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                                    CircularProgressIndicator(color = SungColors.AccentCyan)
                                }
                                lyr == null -> EmptyHint("No synced lyrics found for this track.")
                                else -> LazyColumn(
                                    modifier = Modifier.fillMaxSize(),
                                    contentPadding = PaddingValues(vertical = 24.dp),
                                ) {
                                    val activeIdx = if (lyr.synced) {
                                        lyr.lines.indexOfLast { (it.startMs ?: Long.MAX_VALUE) <= snapshot.positionMs }
                                    } else -1
                                    itemsIndexed(lyr.lines) { idx, line ->
                                        val isActive = idx == activeIdx
                                        Column(
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .clip(RoundedCornerShape(10.dp))
                                                .clickable(enabled = line.startMs != null) {
                                                    line.startMs?.let { svc?.seekTo(it) }
                                                }
                                                .padding(vertical = 7.dp, horizontal = 8.dp),
                                        ) {
                                            Text(
                                                text = line.text.ifBlank { "• • •" },
                                                color = if (isActive) SungColors.TextHeading else SungColors.TextMuted.copy(alpha = 0.65f),
                                                fontSize = if (isActive) 21.sp else 16.sp,
                                                fontWeight = if (isActive) FontWeight.Bold else FontWeight.Medium,
                                                textAlign = TextAlign.Center,
                                                modifier = Modifier.fillMaxWidth(),
                                            )
                                            if (showRomanized && !line.romanized.isNullOrBlank()) {
                                                Text(
                                                    text = line.romanized,
                                                    color = if (isActive) SungColors.AccentCyan else SungColors.TextMuted.copy(alpha = 0.5f),
                                                    fontSize = if (isActive) 13.sp else 11.sp,
                                                    textAlign = TextAlign.Center,
                                                    modifier = Modifier.fillMaxWidth().padding(top = 2.dp),
                                                )
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Track Info & Star Rating Bar
            Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(track.title, color = SungColors.TextHeading, fontSize = 20.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(track.subtitle.ifBlank { track.source.badge }, color = SungColors.TextMuted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                IconButton(onClick = { onToggleLike(track) }) {
                    Icon(
                        if (isLiked) Icons.Rounded.Favorite else Icons.Rounded.FavoriteBorder,
                        "Like",
                        tint = if (isLiked) SungColors.Error else SungColors.TextPrimary,
                    )
                }
            }

            Spacer(Modifier.height(4.dp))
            StarRatingBar(
                currentRating = currentRating,
                halfStars = store.halfStarsEnabled,
                onRate = { r -> onRate(track, r) },
                starSize = 26.dp,
            )

            // Seekbar
            Spacer(Modifier.height(6.dp))
            Slider(
                value = posFrac,
                onValueChange = { seekDraft = it },
                onValueChangeFinished = {
                    val target = (posFrac * durationMs).toLong()
                    seekDraft = null
                    svc?.seekTo(target)
                },
                colors = SliderDefaults.colors(
                    thumbColor = accent,
                    activeTrackColor = accent,
                    inactiveTrackColor = SungColors.InputBorder,
                ),
            )
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(formatMs(snapshot.positionMs), color = SungColors.TextMuted, fontSize = 11.sp)
                if (snapshot.audioEffects.speed != 1.0f || snapshot.audioEffects.pitch != 1.0f) {
                    Text("%.2fx • %.2f pitch".format(snapshot.audioEffects.speed, snapshot.audioEffects.pitch), color = SungColors.AccentCyan, fontSize = 11.sp)
                }
                Text(formatMs(snapshot.durationMs), color = SungColors.TextMuted, fontSize = 11.sp)
            }

            // Transport Controls
            Row(
                modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = { svc?.toggleShuffle() }) {
                    Icon(Icons.Rounded.Shuffle, "Shuffle", tint = if (snapshot.shuffle) SungColors.AccentCyan else SungColors.TextMuted)
                }
                IconButton(onClick = { svc?.skipPrev() }, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Rounded.SkipPrevious, "Previous", tint = SungColors.TextHeading, modifier = Modifier.size(34.dp))
                }
                Box(
                    modifier = Modifier
                        .size(66.dp)
                        .clip(CircleShape)
                        .background(accent)
                        .clickable { svc?.togglePlayPause() },
                    contentAlignment = Alignment.Center,
                ) {
                    if (snapshot.isBuffering) {
                        CircularProgressIndicator(color = Color(0xFF0B0D14), strokeWidth = 3.dp, modifier = Modifier.size(28.dp))
                    } else {
                        Icon(
                            if (snapshot.isPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                            "Play/Pause",
                            tint = Color(0xFF0B0D14),
                            modifier = Modifier.size(38.dp),
                        )
                    }
                }
                IconButton(onClick = { svc?.skipNext() }, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Rounded.SkipNext, "Next", tint = SungColors.TextHeading, modifier = Modifier.size(34.dp))
                }
                IconButton(onClick = { svc?.cycleRepeat() }) {
                    Icon(
                        if (snapshot.repeatMode == com.sung.player.plus.model.RepeatMode.ONE) Icons.Rounded.RepeatOne else Icons.Rounded.Repeat,
                        "Repeat",
                        tint = if (snapshot.repeatMode != com.sung.player.plus.model.RepeatMode.OFF) SungColors.AccentCyan else SungColors.TextMuted,
                    )
                }
            }

            // Action Row
            Row(
                modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                IconButton(onClick = { showSleepDialog = true }) {
                    Icon(Icons.Rounded.Bedtime, "Sleep timer", tint = if (snapshot.sleepTimerOption != SleepTimerOption.OFF || snapshot.stopAtTimeLabel != null) SungColors.Warn else SungColors.TextMuted)
                }
                IconButton(onClick = { if (!isOffline && track.source != TrackSource.LOCAL) onSaveOffline(track) }) {
                    Icon(
                        if (isOffline) Icons.Rounded.DownloadDone else Icons.Rounded.Download,
                        "Save Offline",
                        tint = if (isOffline) SungColors.Ok else SungColors.TextMuted,
                    )
                }
                IconButton(onClick = { onAddToPlaylist(track) }) {
                    Icon(Icons.Rounded.PlaylistAdd, "Add to playlist", tint = SungColors.TextMuted)
                }
                IconButton(onClick = { onShare(track) }) {
                    Icon(Icons.Rounded.Share, "Share", tint = SungColors.TextMuted)
                }
            }
        }
    }

    // Queue Sheet
    if (showQueue) {
        AlertDialog(
            onDismissRequest = { showQueue = false },
            containerColor = SungColors.Card,
            title = {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Text("Queue (${snapshot.queue.size})", color = SungColors.TextHeading, fontWeight = FontWeight.Bold)
                    Row {
                        TextButton(onClick = { showSaveSessionDialog = true }) { Text("Save", color = SungColors.AccentCyan) }
                        TextButton(onClick = { svc?.clearQueueExceptCurrent() }) { Text("Clear", color = SungColors.Error) }
                    }
                }
            },
            text = {
                LazyColumn(modifier = Modifier.heightIn(max = 380.dp)) {
                    itemsIndexed(snapshot.queue) { idx, qTrack ->
                        val active = idx == snapshot.currentIndex
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(if (active) SungColors.InfoBg else Color.Transparent)
                                .clickable { svc?.jumpToIndex(idx) }
                                .padding(vertical = 6.dp, horizontal = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(qTrack.title, color = if (active) SungColors.AccentCyan else SungColors.TextHeading, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                Text(qTrack.artist, color = SungColors.TextMuted, fontSize = 11.sp, maxLines = 1)
                            }
                            IconButton(onClick = { svc?.moveQueueItem(idx, idx - 1) }, enabled = idx > 0, modifier = Modifier.size(28.dp)) {
                                Icon(Icons.Rounded.ArrowUpward, null, tint = SungColors.TextMuted, modifier = Modifier.size(16.dp))
                            }
                            IconButton(onClick = { svc?.moveQueueItem(idx, idx + 1) }, enabled = idx < snapshot.queue.lastIndex, modifier = Modifier.size(28.dp)) {
                                Icon(Icons.Rounded.ArrowDownward, null, tint = SungColors.TextMuted, modifier = Modifier.size(16.dp))
                            }
                            IconButton(onClick = { svc?.removeFromQueue(idx) }, modifier = Modifier.size(28.dp)) {
                                Icon(Icons.Rounded.Close, null, tint = SungColors.Error, modifier = Modifier.size(16.dp))
                            }
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { showQueue = false }) { Text("Done", color = SungColors.AccentCyan) } },
        )
    }

    // Save Queue Session Dialog
    if (showSaveSessionDialog) {
        var sessionName by remember { mutableStateOf("Queue • ${track.title.take(18)}") }
        AlertDialog(
            onDismissRequest = { showSaveSessionDialog = false },
            containerColor = SungColors.Card,
            title = { Text("Save Queue Session", color = SungColors.TextHeading) },
            text = {
                OutlinedTextField(value = sessionName, onValueChange = { sessionName = it }, singleLine = true)
            },
            confirmButton = {
                TextButton(onClick = {
                    store.saveSession(sessionName, snapshot.queue, snapshot.currentIndex)
                    showSaveSessionDialog = false
                }) { Text("Save", color = SungColors.Ok) }
            },
            dismissButton = { TextButton(onClick = { showSaveSessionDialog = false }) { Text("Cancel", color = SungColors.TextMuted) } },
        )
    }

    // Sleep Timer + Stop-at-Time Dialog
    if (showSleepDialog) {
        var hourText by remember { mutableStateOf("23") }
        var minText by remember { mutableStateOf("30") }
        AlertDialog(
            onDismissRequest = { showSleepDialog = false },
            containerColor = SungColors.Card,
            title = { Text("Sleep Timer & Stop Time", color = SungColors.TextHeading) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    SleepTimerOption.entries.forEach { opt ->
                        Row(
                            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp))
                                .background(if (snapshot.sleepTimerOption == opt && snapshot.stopAtTimeLabel == null) SungColors.InfoBg else SungColors.Input)
                                .clickable { svc?.setSleepTimer(opt); showSleepDialog = false }
                                .padding(10.dp),
                        ) {
                            Text(opt.label, color = SungColors.TextHeading)
                        }
                    }
                    HorizontalDivider(color = SungColors.CardBorder)
                    Text("Or stop at time of day (24h)", color = SungColors.TextMuted, fontSize = 12.sp)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(value = hourText, onValueChange = { hourText = it.filter(Char::isDigit).take(2) }, label = { Text("HH") }, modifier = Modifier.weight(1f), singleLine = true)
                        OutlinedTextField(value = minText, onValueChange = { minText = it.filter(Char::isDigit).take(2) }, label = { Text("MM") }, modifier = Modifier.weight(1f), singleLine = true)
                        Button(onClick = {
                            val h = (hourText.toIntOrNull() ?: 23).coerceIn(0, 23)
                            val m = (minText.toIntOrNull() ?: 0).coerceIn(0, 59)
                            svc?.setStopAtTime(h, m)
                            showSleepDialog = false
                        }) { Text("Set") }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { showSleepDialog = false }) { Text("Close", color = SungColors.AccentCyan) } },
        )
    }

    // Audio Effects / DSP Quick Sheet
    if (showEffects) {
        var fx by remember { mutableStateOf(snapshot.audioEffects) }
        AlertDialog(
            onDismissRequest = { showEffects = false },
            containerColor = SungColors.Card,
            title = { Text("Sound & Effects", color = SungColors.TextHeading, fontWeight = FontWeight.Bold) },
            text = {
                LazyColumn(modifier = Modifier.heightIn(max = 420.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    item {
                        Text("Speed: %.2fx".format(fx.speed), color = SungColors.TextPrimary, fontSize = 13.sp)
                        Slider(value = fx.speed, onValueChange = { fx = fx.copy(speed = it); svc?.applyAudioEffects(fx) }, valueRange = 0.5f..2.0f)
                        Text("Pitch: %.2fx".format(fx.pitch), color = SungColors.TextPrimary, fontSize = 13.sp)
                        Slider(value = fx.pitch, onValueChange = { fx = fx.copy(pitch = it); svc?.applyAudioEffects(fx) }, valueRange = 0.75f..1.5f)
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            ModePill("Normal", fx.speed == 1f && fx.pitch == 1f) { fx = fx.copy(speed = 1f, pitch = 1f); svc?.applyAudioEffects(fx) }
                            ModePill("Slowed", fx.speed < 0.9f) { fx = fx.copy(speed = 0.85f, pitch = 0.88f); svc?.applyAudioEffects(fx) }
                            ModePill("Sped Up", fx.speed > 1.15f) { fx = fx.copy(speed = 1.25f, pitch = 1.15f); svc?.applyAudioEffects(fx) }
                        }
                    }
                    item {
                        Text("Crossfade: ${fx.crossfadeSec}s", color = SungColors.TextPrimary, fontSize = 13.sp)
                        Slider(value = fx.crossfadeSec.toFloat(), onValueChange = { fx = fx.copy(crossfadeSec = it.toInt()); svc?.applyAudioEffects(fx) }, valueRange = 0f..12f)
                        Text("Bass Boost: ${(fx.bassBoost / 10)}%", color = SungColors.TextPrimary, fontSize = 13.sp)
                        Slider(value = fx.bassBoost.toFloat(), onValueChange = { fx = fx.copy(bassBoost = it.toInt()); svc?.applyAudioEffects(fx) }, valueRange = 0f..1000f)
                        Text("Spatial / Loudspeakers: ${(fx.virtualizer / 10)}%", color = SungColors.TextPrimary, fontSize = 13.sp)
                        Slider(value = fx.virtualizer.toFloat(), onValueChange = { fx = fx.copy(virtualizer = it.toInt()); svc?.applyAudioEffects(fx) }, valueRange = 0f..1000f)
                    }
                    item {
                        SettingToggle("5-Band Equalizer", "Hardware EQ on Pixel 10 audio session", fx.eqEnabled) {
                            fx = fx.copy(eqEnabled = it); svc?.applyAudioEffects(fx)
                        }
                        if (fx.eqEnabled) {
                            val labels = listOf("60Hz", "230Hz", "910Hz", "3.6kHz", "14kHz")
                            fx.eqBandsDb.forEachIndexed { i, db ->
                                Text("${labels.getOrElse(i) { "B$i" }}: ${if (db >= 0) "+" else ""}${db} dB", color = SungColors.TextMuted, fontSize = 11.sp)
                                Slider(
                                    value = db.toFloat(),
                                    onValueChange = { v ->
                                        val next = fx.eqBandsDb.toMutableList()
                                        next[i] = v.toInt()
                                        fx = fx.copy(eqPreset = EqualizerPreset.CUSTOM, eqBandsDb = next)
                                        svc?.applyAudioEffects(fx)
                                    },
                                    valueRange = -12f..12f,
                                )
                            }
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { showEffects = false }) { Text("Done", color = SungColors.AccentCyan) } },
        )
    }
}
