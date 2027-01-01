package com.sung.player.plus.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.BuildConfig
import com.sung.player.plus.audio.OfflineCacheManager
import com.sung.player.plus.sync.RatingSyncClient
import com.sung.player.plus.model.*
import com.sung.player.plus.playback.SungPlaybackService
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungColors
import kotlinx.coroutines.launch

/**
 * Full Settings screen covering every Sung Linux settings category:
 *   Appearance & Stages • Playback & Sound/EQ • Lyrics • Star Ratings
 *   Downloads & Offline • Music Servers • PC Sync • About
 */
@Composable
fun SettingsScreen(
    store: SungLibraryStore,
    snapshot: PlaybackSnapshot,
    appearance: AppearanceSettings,
    onAppearanceChange: (AppearanceSettings) -> Unit,
    onRatingsSettingsChanged: () -> Unit,
    onOpenServerDialog: () -> Unit,
    serversVersion: Int,
    onServersChanged: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val svc = SungPlaybackService.instance

    var fx by remember { mutableStateOf(store.audioEffectsSettings) }
    var autoRadio by remember { mutableStateOf(store.autoRadio) }
    var halfStars by remember { mutableStateOf(store.halfStarsEnabled) }
    var ratingAvg by remember { mutableStateOf(store.ratingAveragingEnabled) }
    var pcSyncUrl by remember { mutableStateOf(store.pcSyncUrl) }
    var syncStatus by remember { mutableStateOf(store.lastSyncSummary) }
    var storageUsed by remember { mutableStateOf(OfflineCacheManager.formatSizeMb(OfflineCacheManager.totalSizeBytes(context))) }
    val servers = remember(serversVersion) { store.musicServers() }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 10.dp, bottom = 120.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Column {
                Text("Settings", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                Text("Sung+ v${BuildConfig.VERSION_NAME} • ${BuildConfig.TARGET_DEVICE}", color = SungColors.TextMuted, fontSize = 11.sp)
            }
        }

        // 1. Appearance & Stages
        item {
            SettingsCard("Appearance & Stages") {
                Text("Theme", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    ThemePreset.entries.forEach { t ->
                        ModePill(t.label, appearance.themePreset == t) {
                            onAppearanceChange(appearance.copy(themePreset = t))
                        }
                    }
                }
                Spacer(Modifier.height(10.dp))
                Text("Accent Color", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                    AccentPreset.entries.take(4).forEach { a ->
                        ModePill(a.label, appearance.accentPreset == a) { onAppearanceChange(appearance.copy(accentPreset = a)) }
                    }
                }
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    AccentPreset.entries.drop(4).forEach { a ->
                        ModePill(a.label, appearance.accentPreset == a) { onAppearanceChange(appearance.copy(accentPreset = a)) }
                    }
                }
                Spacer(Modifier.height(10.dp))
                Text("Default Now Playing Stage", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    StageStyle.entries.take(3).forEach { s -> ModePill(s.label, appearance.stageStyle == s) { onAppearanceChange(appearance.copy(stageStyle = s)) } }
                }
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    StageStyle.entries.drop(3).forEach { s -> ModePill(s.label, appearance.stageStyle == s) { onAppearanceChange(appearance.copy(stageStyle = s)) } }
                }
                Spacer(Modifier.height(10.dp))
                Text("Seasonal Particles", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    SeasonEffect.entries.take(3).forEach { s -> ModePill(s.label, appearance.seasonEffect == s) { onAppearanceChange(appearance.copy(seasonEffect = s)) } }
                }
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    SeasonEffect.entries.drop(3).forEach { s -> ModePill(s.label, appearance.seasonEffect == s) { onAppearanceChange(appearance.copy(seasonEffect = s)) } }
                }
                Spacer(Modifier.height(8.dp))
                SettingToggle("Dynamic Cover Backdrop", "Color Now Playing glow from album art", appearance.dynamicBackdrop) {
                    onAppearanceChange(appearance.copy(dynamicBackdrop = it))
                }
                SettingToggle("Compact Track Rows", "Fit more songs per screen", appearance.compactRows) {
                    onAppearanceChange(appearance.copy(compactRows = it))
                }
            }
        }

        // 2. Playback & Sound
        item {
            SettingsCard("Playback & Sound") {
                SettingToggle("Auto Radio", "Keep playing similar songs when queue ends", autoRadio) {
                    autoRadio = it; store.autoRadio = it
                }
                SettingToggle("Loudness Normalization", "Level quiet & loud tracks to -14 LUFS", fx.loudnessNormalize) {
                    fx = fx.copy(loudnessNormalize = it); svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx
                }
                SettingToggle("Audio Saver", "Prefer lower-bitrate streams (~80 kbps)", fx.audioSaver) {
                    fx = fx.copy(audioSaver = it); svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx
                }
                SettingToggle("5-Band Equalizer", "Hardware EQ on Pixel 10 audio session", fx.eqEnabled) {
                    fx = fx.copy(eqEnabled = it); svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx
                }
                Spacer(Modifier.height(6.dp))
                Text("EQ Presets", color = SungColors.TextMuted, fontSize = 12.sp)
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    EqualizerPreset.entries.take(3).forEach { p ->
                        ModePill(p.label, fx.eqPreset == p) {
                            fx = fx.copy(eqEnabled = p != EqualizerPreset.FLAT, eqPreset = p, eqBandsDb = p.bandsDb)
                            svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx
                        }
                    }
                }
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    EqualizerPreset.entries.drop(3).take(3).forEach { p ->
                        ModePill(p.label, fx.eqPreset == p) {
                            fx = fx.copy(eqEnabled = true, eqPreset = p, eqBandsDb = p.bandsDb)
                            svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                Text("Crossfade: ${fx.crossfadeSec}s", color = SungColors.TextPrimary, fontSize = 12.sp)
                Slider(value = fx.crossfadeSec.toFloat(), onValueChange = { fx = fx.copy(crossfadeSec = it.toInt()); svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx }, valueRange = 0f..12f)
                Text("Speed: %.2fx  •  Pitch: %.2fx".format(fx.speed, fx.pitch), color = SungColors.TextPrimary, fontSize = 12.sp)
                Slider(value = fx.speed, onValueChange = { fx = fx.copy(speed = it); svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx }, valueRange = 0.5f..2.0f)
            }
        }

        // 3. Lyrics
        item {
            SettingsCard("Lyrics") {
                SettingToggle("Romanization (Latin letters)", "Transliterate Korean, Japanese, Cyrillic & Greek lyrics offline", appearance.showRomanization) {
                    onAppearanceChange(appearance.copy(showRomanization = it))
                }
            }
        }

        // 4. Star Ratings (from 0001-inline-five-stars.patch & sung-star-ratings)
        item {
            SettingsCard("Star Ratings") {
                SettingToggle("Inline 5-Star Bar in Mini Player", "Rate the current track directly from the player bar", appearance.starsInBar) {
                    onAppearanceChange(appearance.copy(starsInBar = it))
                }
                SettingToggle("Inline Stars on Song Rows", "Show clickable 5-star ratings under every song", appearance.starsInRows) {
                    onAppearanceChange(appearance.copy(starsInRows = it))
                }
                SettingToggle("Half-Star Precision", "Enable 0.5-star increments (0.0–5.0)", halfStars) {
                    halfStars = it; store.halfStarsEnabled = it; onRatingsSettingsChanged()
                }
                SettingToggle("Time-Weighted Averaging", "Average re-ratings after the 5-min safeguard window", ratingAvg) {
                    ratingAvg = it; store.ratingAveragingEnabled = it; onRatingsSettingsChanged()
                }
                Spacer(Modifier.height(6.dp))
                Button(onClick = {
                    syncStatus = "Syncing ratings with PC…"
                    scope.launch {
                        RatingSyncClient.syncWithPc(store)
                            .onSuccess { syncStatus = it; onRatingsSettingsChanged() }
                            .onFailure { syncStatus = "Sync failed: ${it.message}" }
                    }
                }) {
                    Icon(Icons.Rounded.Sync, null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Sync Ratings Now")
                }
                Text(syncStatus, color = SungColors.TextMuted, fontSize = 11.sp, modifier = Modifier.padding(top = 4.dp))
            }
        }

        // 5. Offline Cache & Downloads
        item {
            SettingsCard("Offline Cache & Downloads") {
                SettingToggle("Keep Played Songs Offline", "Automatically cache YouTube Music songs you play", fx.keepPlayedOffline) {
                    fx = fx.copy(keepPlayedOffline = it); svc?.applyAudioEffects(fx); store.audioEffectsSettings = fx
                }
                Text("Cache limit: ${fx.offlineLimitMb} MB (currently $storageUsed)", color = SungColors.TextMuted, fontSize = 12.sp)
                Slider(value = fx.offlineLimitMb.toFloat(), onValueChange = { fx = fx.copy(offlineLimitMb = it.toInt()); store.audioEffectsSettings = fx }, valueRange = 256f..4096f)
                OutlinedButton(onClick = {
                    OfflineCacheManager.clearAll(context)
                    storageUsed = OfflineCacheManager.formatSizeMb(0L)
                }) { Text("Clear Offline Cache", color = SungColors.Error) }
            }
        }

        // 6. Music Servers (Subsonic / Navidrome & Jellyfin)
        item {
            SettingsCard("Music Servers") {
                if (servers.isEmpty()) {
                    Text("No Subsonic/Navidrome or Jellyfin servers configured.", color = SungColors.TextMuted, fontSize = 12.sp)
                } else {
                    servers.forEach { srv ->
                        Row(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(srv.name, color = SungColors.TextHeading, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                                Text("${srv.type.label} • ${srv.url}", color = SungColors.TextMuted, fontSize = 11.sp)
                            }
                            IconButton(onClick = { store.deleteMusicServer(srv.id); onServersChanged() }) {
                                Icon(Icons.Rounded.Delete, "Remove", tint = SungColors.Error, modifier = Modifier.size(18.dp))
                            }
                        }
                    }
                }
                Spacer(Modifier.height(6.dp))
                Button(onClick = onOpenServerDialog) {
                    Icon(Icons.Rounded.Add, null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Add Server")
                }
            }
        }

        // 7. PC Sync
        item {
            SettingsCard("PC Sync") {
                OutlinedTextField(
                    value = pcSyncUrl,
                    onValueChange = { pcSyncUrl = it },
                    label = { Text("PC Sync Server URL (Ratings & spotDL)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(6.dp))
                Button(onClick = { store.pcSyncUrl = pcSyncUrl }) { Text("Save") }
            }
        }
    }
}
