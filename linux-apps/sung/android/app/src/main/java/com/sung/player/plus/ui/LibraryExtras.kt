package com.sung.player.plus.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.catalog.MusicServerClient
import com.sung.player.plus.model.*
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungColors
import kotlinx.coroutines.launch

/**
 * Rich Library sub-views ported from Sung Linux:
 *   - Statistics (play counts, listening time, top artists, rating distribution)
 *   - Smart Playlists dialog
 *   - Music Servers dialog (Subsonic / Navidrome & Jellyfin)
 */
@Composable
fun StatsSection(store: SungLibraryStore) {
    val summary = remember { store.listeningSummary() }
    val topArtists = remember { store.topArtists(10) }
    val topTracks = remember { store.topStats(10) }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.padding(horizontal = 16.dp)) {
        SettingsCard("Listening Summary") {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                StatChip("Plays", summary.totalPlays.toString())
                StatChip("Tracks", summary.uniqueTracks.toString())
                StatChip("Hours", "%.1f".format(summary.totalDurationSec / 3600.0))
                StatChip("Liked", summary.likedCount.toString())
                StatChip("Rated", summary.ratedCount.toString())
            }
        }

        if (summary.ratedCount > 0) {
            SettingsCard("Star Rating Distribution") {
                val maxVal = (summary.ratingDistribution.values.maxOrNull() ?: 1).coerceAtLeast(1)
                (5 downTo 0).forEach { stars ->
                    val count = summary.ratingDistribution[stars] ?: 0
                    val frac = count.toFloat() / maxVal.toFloat()
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
                        Text("$stars★", color = SungColors.Warn, fontSize = 12.sp, fontWeight = FontWeight.Bold, modifier = Modifier.width(30.dp))
                        Box(modifier = Modifier.weight(1f).height(10.dp).clip(RoundedCornerShape(5.dp)).background(SungColors.Input)) {
                            Box(modifier = Modifier.fillMaxWidth(frac).fillMaxHeight().background(SungColors.Warn))
                        }
                        Text("$count", color = SungColors.TextMuted, fontSize = 11.sp, modifier = Modifier.width(32.dp).padding(start = 6.dp))
                    }
                }
            }
        }

        if (topArtists.isNotEmpty()) {
            SettingsCard("Top Artists") {
                topArtists.forEach { a ->
                    Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                        ArtImage(url = a.artUrl, modifier = Modifier.size(36.dp), cornerRadius = 18.dp)
                        Spacer(Modifier.width(10.dp))
                        Text(a.artist, color = SungColors.TextHeading, fontSize = 13.sp, modifier = Modifier.weight(1f))
                        Text("${a.playCount} plays", color = SungColors.AccentCyan, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }

        if (topTracks.isNotEmpty()) {
            SettingsCard("Most Played Tracks") {
                topTracks.forEach { st ->
                    Row(modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${st.track.title} — ${st.track.artist}", color = SungColors.TextPrimary, fontSize = 12.sp, modifier = Modifier.weight(1f), maxLines = 1)
                        Text("${st.playCount}×", color = SungColors.AccentCyan, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
    }
}

@Composable
private fun StatChip(label: String, value: String) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(value, color = SungColors.TextHeading, fontSize = 18.sp, fontWeight = FontWeight.Bold)
        Text(label, color = SungColors.TextMuted, fontSize = 10.sp)
    }
}

@Composable
fun CreateSmartPlaylistDialog(
    onDismiss: () -> Unit,
    onCreate: (SmartPlaylist) -> Unit,
) {
    var name by remember { mutableStateOf("Top Rated") }
    var minRating by remember { mutableStateOf(4.0f) }
    var useMinRating by remember { mutableStateOf(true) }
    var likedOnly by remember { mutableStateOf(false) }
    var minPlays by remember { mutableStateOf("0") }
    var sortBy by remember { mutableStateOf(SmartSort.HIGHEST_RATED) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = SungColors.Card,
        title = { Text("New Smart Playlist", color = SungColors.TextHeading, fontWeight = FontWeight.Bold) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                SettingToggle("Minimum star rating", "Only include tracks rated ≥ %.1f★".format(minRating), useMinRating) { useMinRating = it }
                if (useMinRating) {
                    Slider(value = minRating, onValueChange = { minRating = (it * 2).toInt() / 2f }, valueRange = 0f..5f)
                }
                SettingToggle("Liked songs only", "Match songs you hearted", likedOnly) { likedOnly = it }
                OutlinedTextField(value = minPlays, onValueChange = { minPlays = it.filter(Char::isDigit) }, label = { Text("Min play count") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf(SmartSort.HIGHEST_RATED, SmartSort.TOP_PLAYED, SmartSort.RECENT, SmartSort.RANDOM).forEach { s ->
                        ModePill(s.label.take(8), sortBy == s) { sortBy = s }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                if (name.isNotBlank()) {
                    onCreate(
                        SmartPlaylist(
                            id = 0L,
                            name = name.trim(),
                            minRating = if (useMinRating) minRating.toDouble() else null,
                            likedOnly = likedOnly,
                            minPlays = minPlays.toIntOrNull() ?: 0,
                            sortBy = sortBy,
                        )
                    )
                }
                onDismiss()
            }) { Text("Create", color = SungColors.Ok) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = SungColors.TextMuted) } },
    )
}

@Composable
fun AddMusicServerDialog(
    onDismiss: () -> Unit,
    onSave: (MusicServerConfig) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var name by remember { mutableStateOf("Home Navidrome") }
    var type by remember { mutableStateOf(ServerType.SUBSONIC) }
    var url by remember { mutableStateOf("http://192.168.0.") }
    var username by remember { mutableStateOf("") }
    var secret by remember { mutableStateOf("") }
    var testResult by remember { mutableStateOf<String?>(null) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = SungColors.Card,
        title = { Text("Add Music Server", color = SungColors.TextHeading, fontWeight = FontWeight.Bold) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ServerType.entries.forEach { t -> ModePill(t.label, type == t) { type = t } }
                }
                OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = url, onValueChange = { url = it }, label = { Text("Server URL") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = username, onValueChange = { username = it }, label = { Text("Username") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = secret, onValueChange = { secret = it }, label = { Text(if (type == ServerType.SUBSONIC) "Password" else "Password or API Key") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                TextButton(onClick = {
                    val cfg = MusicServerConfig("test", name, type, url, username, secret)
                    testResult = "Testing…"
                    scope.launch {
                        MusicServerClient.testConnection(cfg)
                            .onSuccess { testResult = it }
                            .onFailure { testResult = "Error: ${it.message}" }
                    }
                }) { Text("Test Connection", color = SungColors.AccentCyan) }
                testResult?.let {
                    Text(it, color = if (it.startsWith("Connected")) SungColors.Ok else SungColors.Warn, fontSize = 11.sp)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                if (url.startsWith("http")) {
                    onSave(MusicServerConfig(System.currentTimeMillis().toString(), name.ifBlank { type.label }, type, url.trim(), username.trim(), secret.trim()))
                    onDismiss()
                }
            }) { Text("Save", color = SungColors.Ok) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = SungColors.TextMuted) } },
    )
}
