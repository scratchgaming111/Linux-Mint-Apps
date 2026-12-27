package com.sung.player.ui

import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material.CircularProgressIndicator
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.Text
import com.sung.player.data.NowPlayingRepository
import com.sung.player.data.SourceMode
import com.sung.player.data.WatchConfig
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

private val BgBase = Color(0xFF12141C)
private val CardBg = Color(0xFF1E2230)
private val AccentCyan = Color(0xFF7DCFFF)
private val AccentBlue = Color(0xFF7AA2F7)
private val TextMain = Color(0xFFF8FAFC)
private val TextMuted = Color(0xFF94A3B8)
private val OkGreen = Color(0xFF4ADE80)
private val InfoBg = Color(0xFF172A45)

@Composable
fun SungWatchApp() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val cfg = remember { WatchConfig(context) }

    val state by NowPlayingRepository.active.collectAsState()
    val mintOnline by NowPlayingRepository.mintReachable.collectAsState()
    var mode by remember { mutableStateOf(cfg.sourceMode) }

    LaunchedEffect(Unit) {
        NowPlayingRepository.loadCached(context)
        NowPlayingRepository.readPhoneDataLayer(context)
        NowPlayingRepository.requestPhoneSync(context)
        while (isActive) {
            if (cfg.sourceMode != SourceMode.PHONE) {
                NowPlayingRepository.pollMint(context)
            }
            delay(2500L)
        }
    }

    val artBitmap = remember(state.artBytes) {
        state.artBytes?.let { bytes ->
            runCatching { BitmapFactory.decodeByteArray(bytes, 0, bytes.size) }.getOrNull()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(BgBase),
        contentAlignment = Alignment.Center,
    ) {
        // Subtle album cover backdrop
        if (artBitmap != null) {
            Image(
                bitmap = artBitmap.asImageBitmap(),
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize().alpha(0.32f),
            )
            Box(
                modifier = Modifier.fillMaxSize().background(
                    Brush.verticalGradient(
                        listOf(Color(0xB312141C), Color(0xCC12141C), Color(0xEE12141C))
                    )
                )
            )
        }

        // Circular progress bezel ring
        CircularProgressIndicator(
            progress = state.progress,
            modifier = Modifier.fillMaxSize().padding(3.dp),
            startAngle = 295f,
            endAngle = 245f,
            indicatorColor = if (state.source == "linux_mint") OkGreen else AccentCyan,
            trackColor = CardBg.copy(alpha = 0.7f),
            strokeWidth = 3.5.dp,
        )

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 20.dp, vertical = 18.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            // Top source switcher pill (cycles AUTO -> PHONE -> MINT)
            Row(
                modifier = Modifier
                    .clip(RoundedCornerShape(999.dp))
                    .background(InfoBg.copy(alpha = 0.85f))
                    .clickable {
                        val next = when (mode) {
                            SourceMode.AUTO -> SourceMode.PHONE
                            SourceMode.PHONE -> SourceMode.LINUX_MINT
                            SourceMode.LINUX_MINT -> SourceMode.AUTO
                        }
                        mode = next
                        cfg.sourceMode = next
                        NowPlayingRepository.recompute(context)
                        scope.launch {
                            if (next != SourceMode.PHONE) NowPlayingRepository.pollMint(context)
                            else NowPlayingRepository.requestPhoneSync(context)
                        }
                    }
                    .padding(horizontal = 10.dp, vertical = 3.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = if (mode == SourceMode.AUTO) "AUTO • ${state.sourceBadge}" else mode.label,
                    color = if (state.source == "linux_mint" || (mode == SourceMode.LINUX_MINT && mintOnline)) OkGreen else AccentCyan,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                )
            }

            // Center song info
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier.fillMaxWidth(),
            ) {
                if (!state.hasTrack) {
                    Icon(
                        imageVector = Icons.Rounded.MusicNote,
                        contentDescription = null,
                        tint = AccentBlue,
                        modifier = Modifier.size(28.dp),
                    )
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = "Nothing Playing",
                        color = TextMain,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Bold,
                        textAlign = TextAlign.Center,
                    )
                    Text(
                        text = if (mintOnline) "Phone idle • Mint ready" else "Play on Sung Android or Mint",
                        color = TextMuted,
                        fontSize = 10.sp,
                        textAlign = TextAlign.Center,
                    )
                } else {
                    Text(
                        text = state.title,
                        color = TextMain,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        textAlign = TextAlign.Center,
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = state.artist.ifBlank { state.album },
                        color = TextMuted,
                        fontSize = 11.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        textAlign = TextAlign.Center,
                    )
                }
            }

            // Playback controls
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    modifier = Modifier
                        .size(38.dp)
                        .clip(CircleShape)
                        .background(CardBg.copy(alpha = 0.85f))
                        .clickable { scope.launch { NowPlayingRepository.sendControl(context, "previous") } },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(Icons.Rounded.SkipPrevious, contentDescription = "Prev", tint = TextMain, modifier = Modifier.size(22.dp))
                }
                Spacer(Modifier.width(4.dp))
                Box(
                    modifier = Modifier
                        .size(48.dp)
                        .clip(CircleShape)
                        .background(if (state.source == "linux_mint") OkGreen else AccentCyan)
                        .clickable { scope.launch { NowPlayingRepository.sendControl(context, "play_pause") } },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        if (state.isPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                        contentDescription = "Play/Pause",
                        tint = Color(0xFF0B0D14),
                        modifier = Modifier.size(28.dp),
                    )
                }
                Spacer(Modifier.width(4.dp))
                Box(
                    modifier = Modifier
                        .size(38.dp)
                        .clip(CircleShape)
                        .background(CardBg.copy(alpha = 0.85f))
                        .clickable { scope.launch { NowPlayingRepository.sendControl(context, "next") } },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(Icons.Rounded.SkipNext, contentDescription = "Next", tint = TextMain, modifier = Modifier.size(22.dp))
                }
            }
        }
    }
}
