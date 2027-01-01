package com.sung.player.plus.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Public
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.catalog.SungCatalog
import com.sung.player.plus.model.*
import com.sung.player.plus.theme.SungColors
import kotlinx.coroutines.launch

/**
 * Discover tab: New Releases, Charts (68 countries), Moods & Genres, and Podcasts.
 * Ported from `sung-app/src/discover.rs` and `sung-catalog/src/explore.rs`.
 */
@Composable
fun DiscoverScreen(
    data: DiscoverData?,
    loading: Boolean,
    error: String?,
    countryCode: String,
    currentTrackId: String?,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    showInlineStars: Boolean,
    compactRows: Boolean,
    onRefresh: (String) -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onOpenMood: (MoodTile) -> Unit,
    onPlayTrack: (List<Track>, Int) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onRateTrack: (Track) -> Unit,
    onQuickRate: (Track, Double) -> Unit,
) {
    var countryMenu by remember { mutableStateOf(false) }
    val countryName = SungCatalog.CHART_COUNTRIES.firstOrNull { it.code == countryCode }?.name ?: countryCode

    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column {
                Text("Discover", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                Text("New releases, charts, moods & podcasts", color = SungColors.TextMuted, fontSize = 12.sp)
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box {
                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(SungColors.Card)
                            .border(1.dp, SungColors.CardBorder, RoundedCornerShape(999.dp))
                            .clickable { countryMenu = true }
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Rounded.Public, null, tint = SungColors.AccentCyan, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text(countryCode, color = SungColors.TextHeading, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    }
                    DropdownMenu(
                        expanded = countryMenu,
                        onDismissRequest = { countryMenu = false },
                        modifier = Modifier.heightIn(max = 360.dp).background(SungColors.Card),
                    ) {
                        SungCatalog.CHART_COUNTRIES.forEach { c ->
                            DropdownMenuItem(
                                text = {
                                    Text(
                                        "${c.code}  —  ${c.name}",
                                        color = if (c.code == countryCode) SungColors.AccentCyan else SungColors.TextPrimary,
                                        fontWeight = if (c.code == countryCode) FontWeight.Bold else FontWeight.Normal,
                                    )
                                },
                                onClick = {
                                    countryMenu = false
                                    onRefresh(c.code)
                                },
                            )
                        }
                    }
                }
                IconButton(onClick = { onRefresh(countryCode) }) {
                    Icon(Icons.Rounded.Refresh, "Refresh", tint = SungColors.TextPrimary)
                }
            }
        }

        when {
            loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = SungColors.AccentCyan)
            }
            error != null && data == null -> EmptyHint("Could not load Discover: $error")
            data != null -> LazyColumn(contentPadding = PaddingValues(bottom = 110.dp)) {
                if (data.newReleases.isNotEmpty()) {
                    item { SectionHeader("New Releases") }
                    item {
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = 16.dp),
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            items(data.newReleases.take(20)) { col ->
                                CollectionCard(col, onClick = { onOpenCollection(col) })
                            }
                        }
                        Spacer(Modifier.height(8.dp))
                    }
                }

                if (data.moods.isNotEmpty()) {
                    item { SectionHeader("Moods & Genres") }
                    item {
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = 16.dp),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            items(data.moods.take(30)) { mood ->
                                val stripe = Color(mood.colorHex or 0xFF000000L)
                                Row(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(10.dp))
                                        .background(SungColors.Card)
                                        .border(1.dp, SungColors.CardBorder, RoundedCornerShape(10.dp))
                                        .clickable { onOpenMood(mood) }
                                        .padding(end = 14.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Box(modifier = Modifier.width(6.dp).height(44.dp).background(stripe))
                                    Spacer(Modifier.width(12.dp))
                                    Text(mood.title, color = SungColors.TextHeading, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                                }
                            }
                        }
                        Spacer(Modifier.height(8.dp))
                    }
                }

                if (data.charts.isNotEmpty()) {
                    item { SectionHeader("Charts • $countryName") }
                    data.charts.forEach { shelf ->
                        item {
                            Text(
                                shelf.title,
                                color = SungColors.AccentCyan,
                                fontSize = 14.sp,
                                fontWeight = FontWeight.SemiBold,
                                modifier = Modifier.padding(horizontal = 16.dp, vertical = 6.dp),
                            )
                        }
                        if (shelf.collections.isNotEmpty()) {
                            item {
                                LazyRow(
                                    contentPadding = PaddingValues(horizontal = 16.dp),
                                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                                ) {
                                    items(shelf.collections) { col ->
                                        CollectionCard(col, onClick = { onOpenCollection(col) })
                                    }
                                }
                                Spacer(Modifier.height(8.dp))
                            }
                        }
                        items(shelf.tracks.take(15)) { track ->
                            TrackRow(
                                track = track,
                                isCurrent = track.videoId == currentTrackId,
                                isLiked = track.videoId in likedIds,
                                onClick = { onPlayTrack(shelf.tracks, shelf.tracks.indexOf(track).coerceAtLeast(0)) },
                                onToggleLike = { onToggleLike(track) },
                                onPlayNext = { onPlayNext(track) },
                                onStartRadio = { onStartRadio(track) },
                                onAddToPlaylist = { onAddToPlaylist(track) },
                                onRate = { onRateTrack(track) },
                                onQuickRate = { r -> onQuickRate(track, r) },
                                showInlineStars = showInlineStars,
                                compact = compactRows,
                                rating = ratingsMap[track.videoId],
                            )
                        }
                    }
                }

                if (data.podcasts.isNotEmpty()) {
                    item { SectionHeader("Podcasts") }
                    item {
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = 16.dp),
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            items(data.podcasts) { col ->
                                CollectionCard(col, onClick = { onOpenCollection(col) })
                            }
                        }
                    }
                }
            }
        }
    }
}
