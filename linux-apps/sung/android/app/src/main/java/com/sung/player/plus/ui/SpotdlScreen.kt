package com.sung.player.plus.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.audio.OfflineCacheManager
import com.sung.player.plus.catalog.SpotdlEngine
import com.sung.player.plus.model.*
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungColors

/**
 * SpotDL / Spotify Downloader & Offline Music Manager.
 * Ported from `0002-spotdl-integration.patch`.
 */
@Composable
fun SpotdlScreen(
    store: SungLibraryStore,
    initialUrl: String = "",
    onClearInitialUrl: () -> Unit = {},
    currentTrackId: String?,
    likedIds: Set<String>,
    onPlayTracks: (List<Track>, Int) -> Unit,
    onToggleLike: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onOfflineChanged: () -> Unit,
) {
    val context = LocalContext.current
    val clipboard = LocalClipboardManager.current
    val jobs by SpotdlEngine.jobs.collectAsState()

    var urlText by remember { mutableStateOf(initialUrl) }
    var settings by remember { mutableStateOf(store.spotdlSettings) }
    var offlineVersion by remember { mutableIntStateOf(0) }
    val offlineTracks = remember(offlineVersion) { OfflineCacheManager.listOfflineTracks(context) }
    val totalBytes = remember(offlineVersion) { OfflineCacheManager.totalSizeBytes(context) }

    LaunchedEffect(initialUrl) {
        if (initialUrl.isNotBlank()) {
            urlText = initialUrl
            onClearInitialUrl()
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 10.dp, bottom = 120.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Column {
                Text("spotDL", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                Text("Download Spotify tracks, albums, playlists or song queries for offline playback", color = SungColors.TextMuted, fontSize = 12.sp)
            }
        }

        item {
            SettingsCard("New Download") {
                OutlinedTextField(
                    value = urlText,
                    onValueChange = { urlText = it },
                    placeholder = { Text("https://open.spotify.com/... or song name", color = SungColors.TextMuted) },
                    singleLine = true,
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = SungColors.AccentCyan,
                        unfocusedBorderColor = SungColors.InputBorder,
                        focusedTextColor = SungColors.TextHeading,
                        unfocusedTextColor = SungColors.TextPrimary,
                        focusedContainerColor = SungColors.Input,
                        unfocusedContainerColor = SungColors.Input,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(10.dp))
                Text("Mode", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SpotdlMode.entries.forEach { m ->
                        ModePill(m.label, settings.mode == m) {
                            settings = settings.copy(mode = m)
                            store.spotdlSettings = settings
                        }
                    }
                }
                Spacer(Modifier.height(10.dp))
                Text("Format", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SpotdlFormat.entries.forEach { f ->
                        ModePill(f.label, settings.format == f) {
                            settings = settings.copy(format = f)
                            store.spotdlSettings = settings
                        }
                    }
                }
                Spacer(Modifier.height(10.dp))
                Text("Quality", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SpotdlPreset.entries.forEach { p ->
                        ModePill(p.label, settings.preset == p) {
                            settings = settings.copy(preset = p)
                            store.spotdlSettings = settings
                        }
                    }
                }
                Spacer(Modifier.height(12.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = {
                            if (urlText.isNotBlank()) {
                                SpotdlEngine.enqueue(
                                    context = context,
                                    rawUrl = urlText,
                                    settings = settings,
                                    relayUrl = store.pcSyncUrl,
                                    onOfflineSaved = {
                                        offlineVersion++
                                        onOfflineChanged()
                                    },
                                )
                                urlText = ""
                            }
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = SungColors.Ok, contentColor = Color(0xFF0B0D14)),
                    ) {
                        Icon(Icons.Rounded.Download, null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Download", fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(onClick = {
                        clipboard.getText()?.text?.let { urlText = it.trim() }
                    }) {
                        Icon(Icons.Rounded.ContentPaste, null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Paste")
                    }
                }
            }
        }

        if (jobs.isNotEmpty()) {
            item {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Download Queue (${jobs.size})", color = SungColors.TextHeading, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                    TextButton(onClick = { SpotdlEngine.clearFinished() }) {
                        Text("Clear Done", color = SungColors.AccentCyan)
                    }
                }
            }
            items(jobs, key = { it.id }) { job ->
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(12.dp))
                        .background(SungColors.Card)
                        .border(1.dp, SungColors.CardBorder, RoundedCornerShape(12.dp))
                        .padding(12.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        ArtImage(url = job.artUrl, modifier = Modifier.size(44.dp), cornerRadius = 8.dp)
                        Spacer(Modifier.width(10.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text(job.title, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                            Text(
                                listOfNotNull(job.artist.takeIf { it.isNotBlank() }, job.message).joinToString(" • "),
                                color = SungColors.TextMuted,
                                fontSize = 12.sp,
                                maxLines = 1,
                            )
                        }
                        val badgeColor = when (job.state) {
                            SpotdlJobState.DONE -> SungColors.Ok
                            SpotdlJobState.FAILED, SpotdlJobState.CANCELLED -> SungColors.Error
                            SpotdlJobState.DOWNLOADING, SpotdlJobState.RESOLVING -> SungColors.AccentCyan
                            SpotdlJobState.QUEUED -> SungColors.Warn
                        }
                        Text(job.state.label, color = badgeColor, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                    }
                    if (job.state == SpotdlJobState.DOWNLOADING) {
                        Spacer(Modifier.height(6.dp))
                        LinearProgressIndicator(
                            progress = { job.progress },
                            modifier = Modifier.fillMaxWidth().height(4.dp),
                            color = SungColors.Ok,
                            trackColor = SungColors.InputBorder,
                        )
                    }
                }
            }
        }

        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column {
                    Text("Offline Library (${offlineTracks.size})", color = SungColors.TextHeading, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                    Text("Storage used: ${OfflineCacheManager.formatSizeMb(totalBytes)} / ${store.audioEffectsSettings.offlineLimitMb} MB", color = SungColors.TextMuted, fontSize = 11.sp)
                }
                if (offlineTracks.isNotEmpty()) {
                    Row {
                        IconButton(onClick = { onPlayTracks(offlineTracks, 0) }) {
                            Icon(Icons.Rounded.PlayArrow, "Play All", tint = SungColors.AccentCyan)
                        }
                        IconButton(onClick = {
                            OfflineCacheManager.clearAll(context)
                            offlineVersion++
                            onOfflineChanged()
                        }) {
                            Icon(Icons.Rounded.DeleteSweep, "Clear Offline", tint = SungColors.Error)
                        }
                    }
                }
            }
        }

        if (offlineTracks.isEmpty()) {
            item { EmptyHint("No offline songs saved yet. Paste a Spotify link or tap Save Offline on any song.") }
        } else {
            items(offlineTracks, key = { it.videoId }) { track ->
                TrackRow(
                    track = track,
                    isCurrent = track.videoId == currentTrackId,
                    isLiked = track.videoId in likedIds,
                    onClick = { onPlayTracks(offlineTracks, offlineTracks.indexOf(track).coerceAtLeast(0)) },
                    onToggleLike = { onToggleLike(track) },
                    onPlayNext = {},
                    onStartRadio = {},
                    onAddToPlaylist = { onAddToPlaylist(track) },
                    onRemoveFromPlaylist = {
                        OfflineCacheManager.deleteTrack(context, track.videoId)
                        offlineVersion++
                        onOfflineChanged()
                    },
                    isOffline = true,
                )
            }
        }
    }
}
