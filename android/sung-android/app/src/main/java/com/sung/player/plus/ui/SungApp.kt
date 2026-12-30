package com.sung.player.plus.ui

import android.content.Context
import android.content.Intent
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.QueueMusic
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.ClearAll
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.FavoriteBorder
import androidx.compose.material.icons.rounded.Folder
import androidx.compose.material.icons.rounded.Headset
import androidx.compose.material.icons.rounded.History
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.LibraryMusic
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Radio
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Repeat
import androidx.compose.material.icons.rounded.RepeatOne
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Share
import androidx.compose.material.icons.rounded.Shuffle
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.material.icons.rounded.Visibility
import androidx.compose.material.icons.rounded.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.BuildConfig
import com.sung.player.plus.catalog.SungCatalog
import com.sung.player.plus.discord.RatingSyncClient
import com.sung.player.plus.lyrics.SungLyrics
import com.sung.player.plus.model.CollectionDetail
import com.sung.player.plus.model.CollectionItem
import com.sung.player.plus.model.CollectionKind
import com.sung.player.plus.model.DiscordDisplayStyle
import com.sung.player.plus.model.DiscordMode
import com.sung.player.plus.model.DiscordStateKind
import com.sung.player.plus.model.LocalPlaylist
import com.sung.player.plus.model.Lyrics
import com.sung.player.plus.model.PlaybackSnapshot
import com.sung.player.plus.model.RatingTierPlaylist
import com.sung.player.plus.model.RepeatMode
import com.sung.player.plus.model.SearchFilter
import com.sung.player.plus.model.SearchResult
import com.sung.player.plus.model.Shelf
import com.sung.player.plus.model.SleepTimerOption
import com.sung.player.plus.model.TopTrackStat
import com.sung.player.plus.model.Track
import com.sung.player.plus.playback.SungPlaybackService
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungColors
import kotlinx.coroutines.launch

private enum class Tab(val label: String) {
    HOME("Home"),
    SEARCH("Search"),
    LIBRARY("Library"),
    SETTINGS("Settings"),
}

private sealed class DetailScreen {
    data class Remote(val item: CollectionItem) : DetailScreen()
    data class Local(val playlist: LocalPlaylist) : DetailScreen()
    data class RatingTier(val rating: Double, val label: String) : DetailScreen()
}

private fun shareTrack(context: Context, track: Track) {
    val text = "${track.title} — ${track.artist}\n${track.shareUrl}"
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_TEXT, text)
    }
    context.startActivity(Intent.createChooser(intent, "Share song"))
}

@Composable
fun SungApp(
    store: SungLibraryStore,
    onEnsureService: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val snapshot by SungPlaybackService.state.collectAsState()

    var tab by remember { mutableStateOf(Tab.HOME) }
    var detail by remember { mutableStateOf<DetailScreen?>(null) }
    var showNowPlaying by remember { mutableStateOf(false) }

    // Home state
    var homeShelves by remember { mutableStateOf<List<Shelf>>(emptyList()) }
    var homeLoading by remember { mutableStateOf(false) }
    var homeError by remember { mutableStateOf<String?>(null) }

    // Search state
    var query by remember { mutableStateOf("") }
    var searchFilter by remember { mutableStateOf(SearchFilter.ALL) }
    var searchResult by remember { mutableStateOf(SearchResult()) }
    var searchLoading by remember { mutableStateOf(false) }
    var searchError by remember { mutableStateOf<String?>(null) }
    var searchHistory by remember { mutableStateOf(store.searchHistory()) }

    // Library + Star Ratings state
    var likedIds by remember { mutableStateOf(store.likedIds()) }
    var likedTracks by remember { mutableStateOf(store.likedTracks()) }
    var recentTracks by remember { mutableStateOf(store.recentTracks()) }
    var topStats by remember { mutableStateOf(store.topStats()) }
    var localPlaylists by remember { mutableStateOf(store.playlists()) }
    var totalPlays by remember { mutableIntStateOf(store.totalPlays()) }
    var ratingsMap by remember { mutableStateOf(store.allRatingsMap()) }
    var ratingTiers by remember { mutableStateOf(store.ratingFolderPlaylists()) }
    var ratingSyncMsg by remember { mutableStateOf(store.lastSyncSummary) }
    var libraryRev by remember { mutableIntStateOf(0) }

    // Dialogs
    var playlistPickerTrack by remember { mutableStateOf<Track?>(null) }
    var rateDialogTrack by remember { mutableStateOf<Track?>(null) }
    var showNewPlaylistDialog by remember { mutableStateOf(false) }
    var renamePlaylistTarget by remember { mutableStateOf<LocalPlaylist?>(null) }
    var showSleepDialog by remember { mutableStateOf(false) }

    fun refreshLibrary() {
        likedIds = store.likedIds()
        likedTracks = store.likedTracks()
        recentTracks = store.recentTracks()
        topStats = store.topStats()
        localPlaylists = store.playlists()
        totalPlays = store.totalPlays()
        ratingsMap = store.allRatingsMap()
        ratingTiers = store.ratingFolderPlaylists()
        libraryRev++
    }

    fun rateTrackAndRefresh(track: Track, score: Double): String {
        val res = store.rateTrack(track, score)
        refreshLibrary()
        return if (res.removed) {
            "Removed rating (5m toggle)"
        } else {
            "Rated ${SungLibraryStore.formatTierLabel(res.canonical ?: score)}★ (${res.historyCount}x)"
        }
    }

    fun syncRatingsWithPc() {
        ratingSyncMsg = "Syncing ratings with PC..."
        scope.launch {
            val res = RatingSyncClient.syncWithPc(store)
            ratingSyncMsg = res.getOrElse { "Sync failed: ${it.message}" }
            refreshLibrary()
        }
    }

    fun loadHome() {
        homeLoading = true
        homeError = null
        scope.launch {
            runCatching { SungCatalog.home() }
                .onSuccess { homeShelves = it }
                .onFailure { homeError = it.message ?: "Could not load Home" }
            homeLoading = false
        }
    }

    fun play(tracks: List<Track>, index: Int = 0) {
        onEnsureService()
        scope.launch {
            var svc = SungPlaybackService.instance
            var tries = 0
            while (svc == null && tries < 20) {
                kotlinx.coroutines.delay(50)
                svc = SungPlaybackService.instance
                tries++
            }
            svc?.playTracks(tracks, index)
            refreshLibrary()
        }
    }

    fun runSearch(q: String = query, f: SearchFilter = searchFilter) {
        val trimmed = q.trim()
        if (trimmed.isEmpty()) return
        store.saveSearch(trimmed)
        searchHistory = store.searchHistory()
        searchLoading = true
        searchError = null
        scope.launch {
            runCatching { SungCatalog.search(trimmed, f) }
                .onSuccess { searchResult = it }
                .onFailure { searchError = it.message ?: "Search failed" }
            searchLoading = false
        }
    }

    LaunchedEffect(Unit) {
        loadHome()
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            store.writeSyncSnapshot()
        }
    }
    LaunchedEffect(Unit) {
        while (true) {
            val (processed, count) = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                store.consumeIncomingSync()
            }
            if (processed) {
                ratingSyncMsg = store.lastSyncSummary
                if (count > 0) refreshLibrary()
            }
            kotlinx.coroutines.delay(4000L)
        }
    }
    LaunchedEffect(snapshot.current?.videoId) { refreshLibrary() }

    if (showNowPlaying && snapshot.current != null) {
        val cur = snapshot.current!!
        NowPlayingScreen(
            snapshot = snapshot,
            isLiked = cur.videoId in likedIds,
            currentRating = ratingsMap[cur.videoId],
            halfStars = store.halfStarsEnabled,
            onRate = { score -> rateTrackAndRefresh(cur, score) },
            onDismiss = { showNowPlaying = false },
            onTogglePlay = { SungPlaybackService.instance?.togglePlayPause() },
            onPrev = { SungPlaybackService.instance?.skipPrev() },
            onNext = { SungPlaybackService.instance?.skipNext() },
            onSeek = { SungPlaybackService.instance?.seekTo(it) },
            onToggleShuffle = { SungPlaybackService.instance?.toggleShuffle() },
            onCycleRepeat = { SungPlaybackService.instance?.cycleRepeat() },
            onToggleLike = { store.toggleLike(cur); refreshLibrary() },
            onStartRadio = { SungPlaybackService.instance?.startRadio(cur) },
            onAddToPlaylist = { playlistPickerTrack = cur },
            onShare = { shareTrack(context, cur) },
            onOpenSleepTimer = { showSleepDialog = true },
            onJumpQueue = { SungPlaybackService.instance?.jumpToIndex(it) },
            onRemoveQueueItem = { SungPlaybackService.instance?.removeFromQueue(it) },
            onClearUpcoming = { SungPlaybackService.instance?.clearQueueExceptCurrent() },
        )
    } else {
        Scaffold(
            containerColor = SungColors.Base,
            bottomBar = {
                Column(modifier = Modifier.background(SungColors.Deep)) {
                    MiniPlayerBar(
                        snapshot = snapshot,
                        onOpen = { showNowPlaying = true },
                        onToggle = { SungPlaybackService.instance?.togglePlayPause() },
                        onNext = { SungPlaybackService.instance?.skipNext() },
                    )
                    NavigationBar(containerColor = SungColors.Deep, tonalElevation = 0.dp) {
                        Tab.entries.forEach { t ->
                            val icon = when (t) {
                                Tab.HOME -> Icons.Rounded.Home
                                Tab.SEARCH -> Icons.Rounded.Search
                                Tab.LIBRARY -> Icons.Rounded.LibraryMusic
                                Tab.SETTINGS -> Icons.Rounded.Settings
                            }
                            NavigationBarItem(
                                selected = tab == t && detail == null,
                                onClick = {
                                    detail = null
                                    tab = t
                                    if (t == Tab.LIBRARY) refreshLibrary()
                                },
                                icon = { Icon(icon, contentDescription = t.label) },
                                label = { Text(t.label, fontSize = 11.sp) },
                                colors = NavigationBarItemDefaults.colors(
                                    selectedIconColor = SungColors.AccentCyan,
                                    selectedTextColor = SungColors.AccentCyan,
                                    unselectedIconColor = SungColors.TextMuted,
                                    unselectedTextColor = SungColors.TextMuted,
                                    indicatorColor = SungColors.InfoBg,
                                ),
                            )
                        }
                    }
                }
            },
        ) { padding ->
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(padding)
                    .statusBarsPadding(),
            ) {
                when {
                    detail != null -> DetailView(
                        detail = detail!!,
                        store = store,
                        snapshot = snapshot,
                        likedIds = likedIds,
                        ratingsMap = ratingsMap,
                        libraryRev = libraryRev,
                        onBack = { detail = null },
                        onPlayTracks = { list, idx -> play(list, idx) },
                        onToggleLike = { store.toggleLike(it); refreshLibrary() },
                        onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                        onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                        onAddToPlaylist = { playlistPickerTrack = it },
                        onRate = { rateDialogTrack = it },
                        onShare = { shareTrack(context, it) },
                        onRenameLocalPlaylist = { renamePlaylistTarget = it },
                        onDeleteLocalPlaylist = { id ->
                            store.deletePlaylist(id)
                            refreshLibrary()
                            detail = null
                        },
                        onRemoveFromLocalPlaylist = { plId, videoId ->
                            store.removeTrackFromPlaylist(plId, videoId)
                            refreshLibrary()
                        },
                    )

                    tab == Tab.HOME -> HomeTab(
                        shelves = homeShelves,
                        loading = homeLoading,
                        error = homeError,
                        recent = recentTracks.take(10),
                        snapshot = snapshot,
                        likedIds = likedIds,
                        ratingsMap = ratingsMap,
                        onRefresh = { loadHome() },
                        onOpenDiscordSettings = { detail = null; tab = Tab.SETTINGS },
                        onPlay = { list, idx -> play(list, idx) },
                        onOpenCollection = { detail = DetailScreen.Remote(it) },
                        onToggleLike = { store.toggleLike(it); refreshLibrary() },
                        onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                        onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                        onAddToPlaylist = { playlistPickerTrack = it },
                        onRate = { rateDialogTrack = it },
                        onShare = { shareTrack(context, it) },
                    )

                    tab == Tab.SEARCH -> SearchTab(
                        query = query,
                        filter = searchFilter,
                        result = searchResult,
                        loading = searchLoading,
                        error = searchError,
                        history = searchHistory,
                        snapshot = snapshot,
                        likedIds = likedIds,
                        ratingsMap = ratingsMap,
                        onQueryChange = { query = it },
                        onFilterChange = { f ->
                            searchFilter = f
                            if (query.isNotBlank()) runSearch(query, f)
                        },
                        onSubmit = { runSearch() },
                        onHistoryTap = { q ->
                            query = q
                            runSearch(q, searchFilter)
                        },
                        onClearHistory = {
                            store.clearSearchHistory()
                            searchHistory = emptyList()
                        },
                        onPlay = { list, idx -> play(list, idx) },
                        onOpenCollection = { detail = DetailScreen.Remote(it) },
                        onToggleLike = { store.toggleLike(it); refreshLibrary() },
                        onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                        onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                        onAddToPlaylist = { playlistPickerTrack = it },
                        onRate = { rateDialogTrack = it },
                        onShare = { shareTrack(context, it) },
                    )

                    tab == Tab.LIBRARY -> LibraryTab(
                        liked = likedTracks,
                        recent = recentTracks,
                        topStats = topStats,
                        totalPlays = totalPlays,
                        playlists = localPlaylists,
                        ratingTiers = ratingTiers,
                        ratingSyncMsg = ratingSyncMsg,
                        snapshot = snapshot,
                        likedIds = likedIds,
                        ratingsMap = ratingsMap,
                        onPlay = { list, idx -> play(list, idx) },
                        onOpenLocalPlaylist = { detail = DetailScreen.Local(it) },
                        onOpenRatingTier = { tier -> detail = DetailScreen.RatingTier(tier.rating, tier.label) },
                        onPlayWeightedMix = {
                            val mix = store.buildWeightedMix(25, exponential = true)
                            if (mix.isNotEmpty()) play(mix, 0)
                            else ratingSyncMsg = "Rate a few songs first to play a weighted mix."
                        },
                        onSyncRatings = { syncRatingsWithPc() },
                        onNewPlaylist = { showNewPlaylistDialog = true },
                        onToggleLike = { store.toggleLike(it); refreshLibrary() },
                        onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                        onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                        onAddToPlaylist = { playlistPickerTrack = it },
                        onRate = { rateDialogTrack = it },
                        onShare = { shareTrack(context, it) },
                    )

                    tab == Tab.SETTINGS -> SettingsTab(
                        store = store,
                        snapshot = snapshot,
                        ratingSyncMsg = ratingSyncMsg,
                        onEnsureService = onEnsureService,
                        onRefreshLibrary = { refreshLibrary() },
                        onSyncRatings = { syncRatingsWithPc() },
                    )
                }
            }
        }
    }

    // Rate song dialog (accessible from any track's menu)
    rateDialogTrack?.let { track ->
        val current = ratingsMap[track.videoId]
        val info = remember(track.videoId, libraryRev) { store.ratingForTrack(track.videoId) }
        AlertDialog(
            onDismissRequest = { rateDialogTrack = null },
            containerColor = SungColors.Card,
            title = { Text("Rate Song", color = SungColors.TextHeading) },
            text = {
                Column(
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(track.title, color = SungColors.TextHeading, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(track.artist, color = SungColors.TextMuted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    StarRatingBar(
                        currentRating = current,
                        halfStars = store.halfStarsEnabled,
                        onRate = { score ->
                            rateTrackAndRefresh(track, score)
                            rateDialogTrack = null
                        },
                        starSize = 32.dp,
                    )
                    Text(
                        text = info?.let { "Current: ${SungLibraryStore.formatTierLabel(it.first)}★ (${it.second} historical)" }
                            ?: "Unrated • saved to Rating folder playlists",
                        color = SungColors.TextMuted,
                        fontSize = 11.sp,
                        textAlign = TextAlign.Center,
                    )
                }
            },
            confirmButton = {
                if (current != null) {
                    TextButton(onClick = {
                        store.clearRating(track.videoId)
                        refreshLibrary()
                        rateDialogTrack = null
                    }) { Text("Clear", color = SungColors.Error) }
                }
            },
            dismissButton = {
                TextButton(onClick = { rateDialogTrack = null }) {
                    Text("Close", color = SungColors.TextMuted)
                }
            },
        )
    }

    if (showSleepDialog) {
        AlertDialog(
            onDismissRequest = { showSleepDialog = false },
            containerColor = SungColors.Card,
            title = { Text("Sleep Timer", color = SungColors.TextHeading) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    SleepTimerOption.entries.forEach { opt ->
                        val selected = snapshot.sleepTimerOption == opt
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(10.dp))
                                .background(if (selected) SungColors.InfoBg else SungColors.Input)
                                .clickable {
                                    SungPlaybackService.instance?.setSleepTimer(opt)
                                    showSleepDialog = false
                                }
                                .padding(horizontal = 14.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(opt.label, color = if (selected) SungColors.AccentCyan else SungColors.TextPrimary, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal)
                            if (selected) Text("Active", color = SungColors.Ok, fontSize = 12.sp)
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { showSleepDialog = false }) {
                    Text("Close", color = SungColors.TextMuted)
                }
            },
        )
    }

    if (showNewPlaylistDialog) {
        var name by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showNewPlaylistDialog = false },
            containerColor = SungColors.Card,
            title = { Text("New Playlist", color = SungColors.TextHeading) },
            text = {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    placeholder = { Text("Playlist name", color = SungColors.TextMuted) },
                    singleLine = true,
                    colors = fieldColors(),
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    if (name.isNotBlank()) { store.createPlaylist(name); refreshLibrary() }
                    showNewPlaylistDialog = false
                }) { Text("Create", color = SungColors.AccentCyan) }
            },
            dismissButton = {
                TextButton(onClick = { showNewPlaylistDialog = false }) { Text("Cancel", color = SungColors.TextMuted) }
            },
        )
    }

    renamePlaylistTarget?.let { target ->
        var name by remember(target.id) { mutableStateOf(target.name) }
        AlertDialog(
            onDismissRequest = { renamePlaylistTarget = null },
            containerColor = SungColors.Card,
            title = { Text("Rename Playlist", color = SungColors.TextHeading) },
            text = {
                OutlinedTextField(value = name, onValueChange = { name = it }, singleLine = true, colors = fieldColors())
            },
            confirmButton = {
                TextButton(onClick = {
                    if (name.isNotBlank()) {
                        store.renamePlaylist(target.id, name)
                        refreshLibrary()
                        detail = DetailScreen.Local(target.copy(name = name.trim()))
                    }
                    renamePlaylistTarget = null
                }) { Text("Save", color = SungColors.AccentCyan) }
            },
            dismissButton = {
                TextButton(onClick = { renamePlaylistTarget = null }) { Text("Cancel", color = SungColors.TextMuted) }
            },
        )
    }

    playlistPickerTrack?.let { track ->
        AlertDialog(
            onDismissRequest = { playlistPickerTrack = null },
            containerColor = SungColors.Card,
            title = { Text("Add to playlist", color = SungColors.TextHeading) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (localPlaylists.isEmpty()) {
                        Text("No playlists yet. Create one first.", color = SungColors.TextMuted)
                    } else {
                        localPlaylists.forEach { pl ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clip(RoundedCornerShape(8.dp))
                                    .clickable {
                                        store.addTrackToPlaylist(pl.id, track)
                                        refreshLibrary()
                                        playlistPickerTrack = null
                                    }
                                    .padding(10.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Icon(Icons.AutoMirrored.Rounded.QueueMusic, null, tint = SungColors.AccentCyan)
                                Spacer(Modifier.width(10.dp))
                                Text(pl.name, color = SungColors.TextPrimary, fontSize = 15.sp)
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { playlistPickerTrack = null; showNewPlaylistDialog = true }) {
                    Text("New playlist", color = SungColors.AccentCyan)
                }
            },
            dismissButton = {
                TextButton(onClick = { playlistPickerTrack = null }) { Text("Close", color = SungColors.TextMuted) }
            },
        )
    }
}

@Composable
private fun HomeTab(
    shelves: List<Shelf>,
    loading: Boolean,
    error: String?,
    recent: List<Track>,
    snapshot: PlaybackSnapshot,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    onRefresh: () -> Unit,
    onOpenDiscordSettings: () -> Unit,
    onPlay: (List<Track>, Int) -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onRate: (Track) -> Unit,
    onShare: (Track) -> Unit,
) {
    LazyColumn(modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
        item {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("Sung+", color = SungColors.TextHeading, fontSize = 26.sp, fontWeight = FontWeight.Bold)
                    Text("YouTube Music • Star Ratings • Discord RPC", color = SungColors.TextMuted, fontSize = 12.sp)
                }
                val ds = snapshot.discordStatus
                val (badgeBg, badgeFg, badgeLabel) = when (ds.state) {
                    DiscordStateKind.CONNECTED -> Triple(SungColors.OkBg, SungColors.Ok, "Discord Live")
                    DiscordStateKind.CONNECTING -> Triple(SungColors.DiscordBg, SungColors.AccentCyan, "Discord")
                    DiscordStateKind.ERROR -> Triple(SungColors.ErrorBg, SungColors.Error, "Discord !")
                    DiscordStateKind.OFF -> Triple(SungColors.Card, SungColors.TextMuted, "Discord")
                }
                Row(
                    modifier = Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(badgeBg)
                        .clickable { onOpenDiscordSettings() }
                        .padding(horizontal = 10.dp, vertical = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Rounded.Headset, null, tint = badgeFg, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(badgeLabel, color = badgeFg, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                }
                IconButton(onClick = onRefresh) {
                    Icon(Icons.Rounded.Refresh, contentDescription = "Refresh", tint = SungColors.AccentCyan)
                }
            }
        }

        if (recent.isNotEmpty()) {
            item {
                SectionHeader("Recently Played")
                LazyRow(
                    contentPadding = PaddingValues(horizontal = 12.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    itemsIndexed(recent) { idx, track ->
                        Column(
                            modifier = Modifier
                                .width(132.dp)
                                .clip(RoundedCornerShape(10.dp))
                                .clickable { onPlay(recent, idx) }
                                .padding(4.dp),
                        ) {
                            ArtImage(url = track.artUrl, modifier = Modifier.size(124.dp), cornerRadius = 10.dp)
                            Spacer(Modifier.height(5.dp))
                            Text(track.title, color = SungColors.TextHeading, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text(track.artist, color = SungColors.TextMuted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
            }
        }

        if (loading) {
            item {
                Box(Modifier.fillMaxWidth().padding(36.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = SungColors.AccentCyan)
                }
            }
        } else if (error != null && shelves.isEmpty()) {
            item {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text(error, color = SungColors.Error, fontSize = 14.sp, textAlign = TextAlign.Center)
                    Spacer(Modifier.height(10.dp))
                    Button(onClick = onRefresh, colors = ButtonDefaults.buttonColors(containerColor = SungColors.Accent)) {
                        Text("Retry", color = Color(0xFF0B0D14))
                    }
                }
            }
        }

        shelves.forEach { shelf ->
            item { SectionHeader(shelf.title) }
            if (shelf.collections.isNotEmpty()) {
                item {
                    LazyRow(
                        contentPadding = PaddingValues(horizontal = 12.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        items(shelf.collections) { col -> CollectionCard(item = col, onClick = { onOpenCollection(col) }) }
                    }
                }
            }
            if (shelf.tracks.isNotEmpty()) {
                itemsIndexed(shelf.tracks.take(8)) { idx, track ->
                    TrackRow(
                        track = track,
                        isCurrent = snapshot.current?.videoId == track.videoId,
                        isLiked = track.videoId in likedIds,
                        rating = ratingsMap[track.videoId],
                        onClick = { onPlay(shelf.tracks, idx) },
                        onToggleLike = { onToggleLike(track) },
                        onPlayNext = { onPlayNext(track) },
                        onStartRadio = { onStartRadio(track) },
                        onAddToPlaylist = { onAddToPlaylist(track) },
                        onRate = { onRate(track) },
                        onShare = { onShare(track) },
                    )
                }
            }
        }
    }
}

@Composable
private fun SearchTab(
    query: String,
    filter: SearchFilter,
    result: SearchResult,
    loading: Boolean,
    error: String?,
    history: List<String>,
    snapshot: PlaybackSnapshot,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    onQueryChange: (String) -> Unit,
    onFilterChange: (SearchFilter) -> Unit,
    onSubmit: () -> Unit,
    onHistoryTap: (String) -> Unit,
    onClearHistory: () -> Unit,
    onPlay: (List<Track>, Int) -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onRate: (Track) -> Unit,
    onShare: (Track) -> Unit,
) {
    Column(modifier = Modifier.fillMaxSize()) {
        OutlinedTextField(
            value = query,
            onValueChange = onQueryChange,
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            placeholder = { Text("Search songs, albums, artists…", color = SungColors.TextMuted) },
            leadingIcon = { Icon(Icons.Rounded.Search, null, tint = SungColors.AccentCyan) },
            trailingIcon = {
                if (query.isNotEmpty()) {
                    IconButton(onClick = { onQueryChange("") }) { Icon(Icons.Rounded.Close, null, tint = SungColors.TextMuted) }
                }
            },
            singleLine = true,
            shape = RoundedCornerShape(12.dp),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { onSubmit() }),
            colors = fieldColors(),
        )

        LazyRow(
            contentPadding = PaddingValues(horizontal = 16.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(SearchFilter.entries) { f ->
                FilterChip(
                    selected = filter == f,
                    onClick = { onFilterChange(f) },
                    label = { Text(f.label, fontSize = 12.sp) },
                    colors = FilterChipDefaults.filterChipColors(
                        containerColor = SungColors.Card,
                        labelColor = SungColors.TextMuted,
                        selectedContainerColor = SungColors.InfoBg,
                        selectedLabelColor = SungColors.AccentCyan,
                    ),
                )
            }
        }

        LazyColumn(modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
            if (loading) {
                item { Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = SungColors.AccentCyan) } }
            } else if (error != null) {
                item { Text(error, color = SungColors.Error, modifier = Modifier.padding(16.dp)) }
            } else if (result.tracks.isEmpty() && result.collections.isEmpty()) {
                if (history.isNotEmpty()) {
                    item {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text("Recent Searches", color = SungColors.TextHeading, fontSize = 17.sp, fontWeight = FontWeight.Bold)
                            TextButton(onClick = onClearHistory) { Text("Clear", color = SungColors.TextMuted, fontSize = 12.sp) }
                        }
                    }
                    items(history) { h ->
                        Row(
                            modifier = Modifier.fillMaxWidth().clickable { onHistoryTap(h) }.padding(horizontal = 16.dp, vertical = 11.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Rounded.History, null, tint = SungColors.TextMuted, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(12.dp))
                            Text(h, color = SungColors.TextPrimary, fontSize = 15.sp)
                        }
                    }
                } else {
                    item {
                        Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) {
                            Text("Search YouTube Music directly — no login needed", color = SungColors.TextMuted, textAlign = TextAlign.Center)
                        }
                    }
                }
            } else {
                if (result.collections.isNotEmpty()) {
                    item { SectionHeader("Albums, Artists & Playlists") }
                    item {
                        LazyRow(contentPadding = PaddingValues(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            items(result.collections) { col -> CollectionCard(item = col, onClick = { onOpenCollection(col) }) }
                        }
                    }
                }
                if (result.tracks.isNotEmpty()) {
                    item { SectionHeader("Tracks") }
                    itemsIndexed(result.tracks) { idx, track ->
                        TrackRow(
                            track = track,
                            isCurrent = snapshot.current?.videoId == track.videoId,
                            isLiked = track.videoId in likedIds,
                            rating = ratingsMap[track.videoId],
                            onClick = { onPlay(result.tracks, idx) },
                            onToggleLike = { onToggleLike(track) },
                            onPlayNext = { onPlayNext(track) },
                            onStartRadio = { onStartRadio(track) },
                            onAddToPlaylist = { onAddToPlaylist(track) },
                            onRate = { onRate(track) },
                            onShare = { onShare(track) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun LibraryTab(
    liked: List<Track>,
    recent: List<Track>,
    topStats: List<TopTrackStat>,
    totalPlays: Int,
    playlists: List<LocalPlaylist>,
    ratingTiers: List<RatingTierPlaylist>,
    ratingSyncMsg: String,
    snapshot: PlaybackSnapshot,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    onPlay: (List<Track>, Int) -> Unit,
    onOpenLocalPlaylist: (LocalPlaylist) -> Unit,
    onOpenRatingTier: (RatingTierPlaylist) -> Unit,
    onPlayWeightedMix: () -> Unit,
    onSyncRatings: () -> Unit,
    onNewPlaylist: () -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onRate: (Track) -> Unit,
    onShare: (Track) -> Unit,
) {
    var section by remember { mutableIntStateOf(0) }
    val ratedTotal = ratingsMap.size
    val tabs = listOf("Rating ($ratedTotal)", "Likes (${liked.size})", "Playlists (${playlists.size})", "History", "Stats")

    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column {
                Text("Library", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                Text("$totalPlays plays • $ratedTotal rated songs", color = SungColors.TextMuted, fontSize = 12.sp)
            }
            IconButton(
                onClick = onNewPlaylist,
                modifier = Modifier.clip(CircleShape).background(SungColors.Card),
            ) {
                Icon(Icons.Rounded.Add, contentDescription = "New playlist", tint = SungColors.AccentCyan)
            }
        }

        LazyRow(
            contentPadding = PaddingValues(horizontal = 16.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            itemsIndexed(tabs) { idx, label ->
                FilterChip(
                    selected = section == idx,
                    onClick = { section = idx },
                    label = { Text(label, fontSize = 12.sp) },
                    colors = FilterChipDefaults.filterChipColors(
                        containerColor = SungColors.Card,
                        labelColor = SungColors.TextMuted,
                        selectedContainerColor = if (idx == 0) SungColors.WarnBg else SungColors.InfoBg,
                        selectedLabelColor = if (idx == 0) SungColors.Warn else SungColors.AccentCyan,
                    ),
                )
            }
        }

        LazyColumn(modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
            when (section) {
                0 -> {
                    item {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Icon(Icons.Rounded.Folder, null, tint = SungColors.Warn, modifier = Modifier.size(18.dp))
                            Text("Rating", color = SungColors.TextHeading, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                            OutlinedButton(onClick = onSyncRatings, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                                Icon(Icons.Rounded.Sync, null, tint = SungColors.AccentCyan, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Sync PC", color = SungColors.AccentCyan, fontSize = 11.sp)
                            }
                            Button(
                                onClick = onPlayWeightedMix,
                                colors = ButtonDefaults.buttonColors(containerColor = SungColors.Warn),
                                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                            ) { Text("Weighted", color = Color(0xFF0B0D14), fontSize = 11.sp, fontWeight = FontWeight.Bold) }
                        }
                        if (ratingSyncMsg.isNotBlank()) {
                            Text(ratingSyncMsg, color = SungColors.AccentCyan, fontSize = 11.sp, modifier = Modifier.padding(horizontal = 16.dp, vertical = 2.dp))
                        }
                    }
                    items(ratingTiers) { tier ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onOpenRatingTier(tier) }
                                .padding(horizontal = 16.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RatingCoverImage(rating = tier.rating, modifier = Modifier.size(54.dp), cornerRadius = 10.dp)
                            Spacer(Modifier.width(12.dp))
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    "${tier.label} ★",
                                    color = SungColors.TextHeading,
                                    fontSize = 15.sp,
                                    fontWeight = FontWeight.SemiBold,
                                )
                                Text(
                                    "${tier.tracks.size} ${if (tier.tracks.size == 1) "song" else "songs"}",
                                    color = SungColors.TextMuted,
                                    fontSize = 12.sp,
                                )
                            }
                            if (tier.tracks.isNotEmpty()) {
                                IconButton(onClick = { onPlay(tier.tracks, 0) }) {
                                    Icon(Icons.Rounded.PlayArrow, contentDescription = "Play", tint = SungColors.Warn)
                                }
                            }
                        }
                    }
                }
                1 -> {
                    if (liked.isEmpty()) item { EmptyHint("Heart a song to save it to your local library.") }
                    else itemsIndexed(liked) { idx, track ->
                        TrackRow(
                            track = track,
                            isCurrent = snapshot.current?.videoId == track.videoId,
                            isLiked = true,
                            rating = ratingsMap[track.videoId],
                            onClick = { onPlay(liked, idx) },
                            onToggleLike = { onToggleLike(track) },
                            onPlayNext = { onPlayNext(track) },
                            onStartRadio = { onStartRadio(track) },
                            onAddToPlaylist = { onAddToPlaylist(track) },
                            onRate = { onRate(track) },
                            onShare = { onShare(track) },
                        )
                    }
                }
                2 -> {
                    if (playlists.isEmpty()) item { EmptyHint("Tap + to create a local playlist.") }
                    else items(playlists) { pl ->
                        Row(
                            modifier = Modifier.fillMaxWidth().clickable { onOpenLocalPlaylist(pl) }.padding(horizontal = 16.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            ArtImage(url = pl.artUrl, modifier = Modifier.size(52.dp), cornerRadius = 8.dp)
                            Spacer(Modifier.width(12.dp))
                            Column {
                                Text(pl.name, color = SungColors.TextHeading, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                Text("${pl.trackCount} songs", color = SungColors.TextMuted, fontSize = 12.sp)
                            }
                        }
                    }
                }
                3 -> {
                    if (recent.isEmpty()) item { EmptyHint("Play a song to start your history.") }
                    else itemsIndexed(recent) { idx, track ->
                        TrackRow(
                            track = track,
                            isCurrent = snapshot.current?.videoId == track.videoId,
                            isLiked = track.videoId in likedIds,
                            rating = ratingsMap[track.videoId],
                            onClick = { onPlay(recent, idx) },
                            onToggleLike = { onToggleLike(track) },
                            onPlayNext = { onPlayNext(track) },
                            onStartRadio = { onStartRadio(track) },
                            onAddToPlaylist = { onAddToPlaylist(track) },
                            onRate = { onRate(track) },
                            onShare = { onShare(track) },
                        )
                    }
                }
                4 -> {
                    if (topStats.isEmpty()) item { EmptyHint("Top played tracks will appear here.") }
                    else itemsIndexed(topStats) { idx, stat ->
                        TrackRow(
                            track = stat.track,
                            isCurrent = snapshot.current?.videoId == stat.track.videoId,
                            isLiked = stat.track.videoId in likedIds,
                            rating = ratingsMap[stat.track.videoId],
                            trailingExtra = "${stat.playCount} plays",
                            onClick = { onPlay(topStats.map { it.track }, idx) },
                            onToggleLike = { onToggleLike(stat.track) },
                            onPlayNext = { onPlayNext(stat.track) },
                            onStartRadio = { onStartRadio(stat.track) },
                            onAddToPlaylist = { onAddToPlaylist(stat.track) },
                            onRate = { onRate(stat.track) },
                            onShare = { onShare(stat.track) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun DetailView(
    detail: DetailScreen,
    store: SungLibraryStore,
    snapshot: PlaybackSnapshot,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    libraryRev: Int,
    onBack: () -> Unit,
    onPlayTracks: (List<Track>, Int) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onRate: (Track) -> Unit,
    onShare: (Track) -> Unit,
    onRenameLocalPlaylist: (LocalPlaylist) -> Unit,
    onDeleteLocalPlaylist: (Long) -> Unit,
    onRemoveFromLocalPlaylist: (Long, String) -> Unit,
) {
    var remoteDetail by remember(detail) { mutableStateOf<CollectionDetail?>(null) }
    var loading by remember(detail) { mutableStateOf(detail is DetailScreen.Remote) }
    var error by remember(detail) { mutableStateOf<String?>(null) }

    LaunchedEffect(detail) {
        if (detail is DetailScreen.Remote) {
            loading = true
            error = null
            runCatching {
                when (detail.item.kind) {
                    CollectionKind.ALBUM -> SungCatalog.album(detail.item.id)
                    CollectionKind.ARTIST -> SungCatalog.artist(detail.item.id)
                    else -> SungCatalog.playlist(detail.item.id)
                }
            }.onSuccess { remoteDetail = it }
                .onFailure { error = it.message ?: "Could not load page" }
            loading = false
        }
    }

    val tracks: List<Track> = remember(detail, remoteDetail, libraryRev) {
        when (detail) {
            is DetailScreen.Local -> store.playlistTracks(detail.playlist.id)
            is DetailScreen.RatingTier -> store.ratingFolderPlaylists()
                .firstOrNull { it.rating == detail.rating }?.tracks.orEmpty()
            is DetailScreen.Remote -> remoteDetail?.tracks ?: emptyList()
        }
    }

    val title: String
    val subtitle: String
    val artUrl: String?

    when (detail) {
        is DetailScreen.Local -> {
            title = detail.playlist.name
            subtitle = "${tracks.size} songs • Local playlist"
            artUrl = tracks.firstOrNull()?.artUrl
        }
        is DetailScreen.RatingTier -> {
            title = "${detail.label} ★"
            subtitle = "${tracks.size} songs • Rating folder"
            artUrl = null
        }
        is DetailScreen.Remote -> {
            title = remoteDetail?.item?.title ?: detail.item.title
            subtitle = remoteDetail?.item?.subtitle ?: detail.item.subtitle
            artUrl = remoteDetail?.item?.artUrl ?: detail.item.artUrl
        }
    }

    LazyColumn(modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
        item {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                IconButton(onClick = onBack) {
                    Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "Back", tint = SungColors.TextHeading)
                }
                if (detail is DetailScreen.Local) {
                    Row {
                        IconButton(onClick = { onRenameLocalPlaylist(detail.playlist) }) {
                            Icon(Icons.Rounded.Edit, contentDescription = "Rename", tint = SungColors.AccentCyan)
                        }
                        IconButton(onClick = { onDeleteLocalPlaylist(detail.playlist.id) }) {
                            Icon(Icons.Rounded.Delete, contentDescription = "Delete", tint = SungColors.Error)
                        }
                    }
                }
            }
            Column(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                if (detail is DetailScreen.RatingTier) {
                    RatingCoverImage(rating = detail.rating, modifier = Modifier.size(180.dp), cornerRadius = 16.dp)
                } else {
                    ArtImage(url = artUrl, modifier = Modifier.size(180.dp), cornerRadius = 14.dp)
                }
                Spacer(Modifier.height(14.dp))
                Text(title, color = SungColors.TextHeading, fontSize = 22.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
                Spacer(Modifier.height(4.dp))
                Text(subtitle, color = SungColors.TextMuted, fontSize = 13.sp, textAlign = TextAlign.Center)
                Spacer(Modifier.height(14.dp))
                if (tracks.isNotEmpty()) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Button(onClick = { onPlayTracks(tracks, 0) }, colors = ButtonDefaults.buttonColors(containerColor = SungColors.Accent)) {
                            Icon(Icons.Rounded.PlayArrow, null, tint = Color(0xFF0B0D14))
                            Spacer(Modifier.width(4.dp))
                            Text("Play", color = Color(0xFF0B0D14), fontWeight = FontWeight.SemiBold)
                        }
                        Button(onClick = { onPlayTracks(tracks.shuffled(), 0) }, colors = ButtonDefaults.buttonColors(containerColor = SungColors.Card)) {
                            Icon(Icons.Rounded.Shuffle, null, tint = SungColors.AccentCyan)
                            Spacer(Modifier.width(4.dp))
                            Text("Shuffle", color = SungColors.AccentCyan)
                        }
                    }
                }
                Spacer(Modifier.height(12.dp))
            }
        }

        if (loading) {
            item { Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = SungColors.AccentCyan) } }
        } else if (error != null) {
            item { Text(error!!, color = SungColors.Error, modifier = Modifier.padding(16.dp)) }
        } else if (tracks.isEmpty()) {
            item { EmptyHint("No songs in this playlist yet.") }
        } else {
            itemsIndexed(tracks) { idx, track ->
                TrackRow(
                    track = track,
                    isCurrent = snapshot.current?.videoId == track.videoId,
                    isLiked = track.videoId in likedIds,
                    rating = ratingsMap[track.videoId],
                    onClick = { onPlayTracks(tracks, idx) },
                    onToggleLike = { onToggleLike(track) },
                    onPlayNext = { onPlayNext(track) },
                    onStartRadio = { onStartRadio(track) },
                    onAddToPlaylist = { onAddToPlaylist(track) },
                    onRate = { onRate(track) },
                    onShare = { onShare(track) },
                    onRemoveFromPlaylist = if (detail is DetailScreen.Local) {
                        { onRemoveFromLocalPlaylist(detail.playlist.id, track.videoId) }
                    } else null,
                )
            }
        }
    }
}

@Composable
private fun SettingsTab(
    store: SungLibraryStore,
    snapshot: PlaybackSnapshot,
    ratingSyncMsg: String,
    onEnsureService: () -> Unit,
    onRefreshLibrary: () -> Unit,
    onSyncRatings: () -> Unit,
) {
    var saver by remember { mutableStateOf(store.audioSaver) }
    var normalize by remember { mutableStateOf(store.loudnessNormalize) }
    var autoRadio by remember { mutableStateOf(store.autoRadio) }

    var halfStars by remember { mutableStateOf(store.halfStarsEnabled) }
    var averaging by remember { mutableStateOf(store.ratingAveragingEnabled) }

    val initialDiscord = remember { store.discordSettings }
    var discordEnabled by remember { mutableStateOf(initialDiscord.enabled) }
    var discordMode by remember { mutableStateOf(initialDiscord.mode) }
    var relayUrl by remember { mutableStateOf(initialDiscord.relayUrl) }
    var appId by remember { mutableStateOf(initialDiscord.applicationId) }
    var gatewayToken by remember { mutableStateOf(initialDiscord.gatewayToken) }
    var showToken by remember { mutableStateOf(false) }
    var displayStyle by remember { mutableStateOf(initialDiscord.displayStyle) }
    var showTimestamps by remember { mutableStateOf(initialDiscord.showTimestamps) }
    var showPaused by remember { mutableStateOf(initialDiscord.showWhenPaused) }
    var showArtwork by remember { mutableStateOf(initialDiscord.showArtwork) }
    var savedBanner by remember { mutableStateOf("") }

    fun pushDiscordConfig(enabledOverride: Boolean = discordEnabled) {
        onEnsureService()
        val updated = initialDiscord.copy(
            enabled = enabledOverride,
            mode = discordMode,
            relayUrl = relayUrl.trim(),
            applicationId = appId.trim(),
            gatewayToken = gatewayToken.trim(),
            displayStyle = displayStyle,
            showTimestamps = showTimestamps,
            showWhenPaused = showPaused,
            showArtwork = showArtwork,
        )
        store.discordSettings = updated
        SungPlaybackService.instance?.applyDiscordSettings(updated)
        savedBanner = "Saved!"
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        contentPadding = PaddingValues(vertical = 16.dp),
    ) {
        item { Text("Settings", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold) }

        item {
            SettingsCard("Star Ratings (spicetify-star-ratings)") {
                SettingToggle("Half-Star Ratings", "Allow 0.5, 1.5, 2.5, 3.5, and 4.5 star playlists", halfStars) {
                    halfStars = it; store.halfStarsEnabled = it; onRefreshLibrary()
                }
                SettingToggle("Time-Weighted Averaging", "Average re-ratings after the 5-minute safeguard window", averaging) {
                    averaging = it; store.ratingAveragingEnabled = it; onRefreshLibrary()
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = onSyncRatings,
                        colors = ButtonDefaults.buttonColors(containerColor = SungColors.Warn),
                        modifier = Modifier.weight(1f),
                    ) { Text("Sync Ratings with PC", color = Color(0xFF0B0D14), fontWeight = FontWeight.Bold) }
                }
                if (ratingSyncMsg.isNotBlank()) {
                    Text(ratingSyncMsg, color = SungColors.AccentCyan, fontSize = 11.sp)
                }
            }
        }

        item {
            SettingsCard("Discord Rich Presence") {
                val ds = snapshot.discordStatus
                val (sBg, sFg) = when (ds.state) {
                    DiscordStateKind.CONNECTED -> SungColors.OkBg to SungColors.Ok
                    DiscordStateKind.CONNECTING -> SungColors.DiscordBg to SungColors.AccentCyan
                    DiscordStateKind.ERROR -> SungColors.ErrorBg to SungColors.Error
                    DiscordStateKind.OFF -> SungColors.Input to SungColors.TextMuted
                }
                Row(
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(sBg).padding(horizontal = 12.dp, vertical = 9.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(ds.message, color = sFg, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                        if (ds.lastTrack.isNotBlank()) {
                            Text(ds.lastTrack, color = SungColors.TextMuted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                    }
                    Icon(Icons.Rounded.Headset, null, tint = sFg, modifier = Modifier.size(18.dp))
                }

                SettingToggle("Enable Discord Status", "Show \"Listening to Sung\" on your Discord profile", discordEnabled) {
                    discordEnabled = it; pushDiscordConfig(enabledOverride = it)
                }

                Text("Connection Mode", color = SungColors.TextMuted, fontSize = 12.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    DiscordMode.entries.forEach { m ->
                        FilterChip(
                            selected = discordMode == m,
                            onClick = { discordMode = m },
                            label = { Text(m.label, fontSize = 11.sp) },
                            colors = FilterChipDefaults.filterChipColors(
                                containerColor = SungColors.Input,
                                labelColor = SungColors.TextMuted,
                                selectedContainerColor = SungColors.DiscordBg,
                                selectedLabelColor = SungColors.AccentCyan,
                            ),
                        )
                    }
                }

                Text("Member List Display", color = SungColors.TextMuted, fontSize = 12.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    DiscordDisplayStyle.entries.forEach { style ->
                        FilterChip(
                            selected = displayStyle == style,
                            onClick = { displayStyle = style },
                            label = { Text(style.label, fontSize = 11.sp) },
                            colors = FilterChipDefaults.filterChipColors(
                                containerColor = SungColors.Input,
                                labelColor = SungColors.TextMuted,
                                selectedContainerColor = SungColors.InfoBg,
                                selectedLabelColor = SungColors.AccentCyan,
                            ),
                        )
                    }
                }

                if (discordMode == DiscordMode.RELAY || discordMode == DiscordMode.BOTH) {
                    OutlinedTextField(
                        value = relayUrl,
                        onValueChange = { relayUrl = it; savedBanner = "" },
                        label = { Text("PC Relay URL (zero token, official IPC)", fontSize = 12.sp) },
                        placeholder = { Text(BuildConfig.DEFAULT_DISCORD_RELAY_URL) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        colors = fieldColors(),
                    )
                }

                OutlinedTextField(
                    value = appId,
                    onValueChange = { appId = it; savedBanner = "" },
                    label = { Text("Discord Application ID (optional for artwork proxy)", fontSize = 12.sp) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    colors = fieldColors(),
                )

                if (discordMode == DiscordMode.GATEWAY || discordMode == DiscordMode.BOTH) {
                    OutlinedTextField(
                        value = gatewayToken,
                        onValueChange = { gatewayToken = it; savedBanner = "" },
                        label = { Text("Discord Token (optional, phone-only mode)", fontSize = 12.sp) },
                        singleLine = true,
                        visualTransformation = if (showToken) VisualTransformation.None else PasswordVisualTransformation(),
                        trailingIcon = {
                            IconButton(onClick = { showToken = !showToken }) {
                                Icon(if (showToken) Icons.Rounded.VisibilityOff else Icons.Rounded.Visibility, "Toggle token", tint = SungColors.TextMuted)
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                        colors = fieldColors(),
                    )
                    Text(
                        "Stored locally on this device only (never logged). Direct Gateway uses an unofficial user session; PC Relay uses Discord's official desktop IPC.",
                        color = SungColors.Warn,
                        fontSize = 11.sp,
                    )
                }

                SettingToggle("Live Progress Bar", "Send start/end timestamps", showTimestamps) { showTimestamps = it }
                SettingToggle("Show When Paused", "Keep status visible while paused", showPaused) { showPaused = it }
                SettingToggle("Album Cover Art", "Use cover art (with iTunes HTTPS lookup)", showArtwork) { showArtwork = it }

                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = { pushDiscordConfig() },
                        colors = ButtonDefaults.buttonColors(containerColor = SungColors.Discord),
                        modifier = Modifier.weight(1f),
                    ) { Text(savedBanner.ifBlank { "Save" }, color = Color.White) }
                    OutlinedButton(
                        onClick = {
                            pushDiscordConfig(enabledOverride = true)
                            discordEnabled = true
                            SungPlaybackService.instance?.sendDiscordTest()
                        },
                        modifier = Modifier.weight(1f),
                    ) { Text("Test", color = SungColors.AccentCyan) }
                    OutlinedButton(onClick = { SungPlaybackService.instance?.clearDiscordPresence() }) {
                        Text("Clear", color = SungColors.TextMuted)
                    }
                }
            }
        }

        item {
            SettingsCard("Audio & Playback") {
                SettingToggle("Loudness Normalization", "Attenuates loud songs toward -14 LUFS", normalize) {
                    normalize = it; store.loudnessNormalize = it
                }
                SettingToggle("Data Saver Audio", "Prefers streams ≤ 80 kbps for mobile data", saver) {
                    saver = it; store.audioSaver = it
                }
                SettingToggle("Auto Radio Queue", "Automatically appends similar tracks when queue ends", autoRadio) {
                    autoRadio = it; store.autoRadio = it
                }
            }
        }

        item {
            SettingsCard("About Sung+") {
                Text(
                    text = "Sung+ v${BuildConfig.VERSION_NAME} (${BuildConfig.APPLICATION_ID})\nUpgraded custom Android edition of yappologistic/Sung with spicetify-star-ratings Rating folder playlists, time-weighted averaging, PC↔Pixel sync, dual-mode Discord Rich Presence, multi-client audio resolver, and sleep timer.\nTheme: TokyoNight-Sapphire dark.",
                    color = SungColors.TextMuted,
                    fontSize = 12.sp,
                )
            }
        }
    }
}

@Composable
private fun fieldColors() = OutlinedTextFieldDefaults.colors(
    focusedContainerColor = SungColors.Input,
    unfocusedContainerColor = SungColors.Input,
    focusedBorderColor = SungColors.AccentCyan,
    unfocusedBorderColor = SungColors.InputBorder,
    focusedTextColor = SungColors.TextHeading,
    unfocusedTextColor = SungColors.TextPrimary,
    focusedLabelColor = SungColors.AccentCyan,
    unfocusedLabelColor = SungColors.TextMuted,
)

@Composable
private fun NowPlayingScreen(
    snapshot: PlaybackSnapshot,
    isLiked: Boolean,
    currentRating: Double?,
    halfStars: Boolean,
    onRate: (Double) -> String,
    onDismiss: () -> Unit,
    onTogglePlay: () -> Unit,
    onPrev: () -> Unit,
    onNext: () -> Unit,
    onSeek: (Long) -> Unit,
    onToggleShuffle: () -> Unit,
    onCycleRepeat: () -> Unit,
    onToggleLike: () -> Unit,
    onStartRadio: () -> Unit,
    onAddToPlaylist: () -> Unit,
    onShare: () -> Unit,
    onOpenSleepTimer: () -> Unit,
    onJumpQueue: (Int) -> Unit,
    onRemoveQueueItem: (Int) -> Unit,
    onClearUpcoming: () -> Unit,
) {
    val track = snapshot.current ?: return
    var mode by remember { mutableIntStateOf(0) }
    var coverAccent by remember { mutableStateOf(SungColors.Accent) }
    val glow by animateColorAsState(coverAccent, label = "coverGlow")
    var ratingHint by remember(track.videoId) { mutableStateOf("") }

    var lyrics by remember(track.videoId) { mutableStateOf<Lyrics?>(null) }
    var lyricsLoading by remember(track.videoId) { mutableStateOf(false) }

    LaunchedEffect(track.videoId, mode) {
        if (mode == 1 && lyrics == null) {
            lyricsLoading = true
            lyrics = SungLyrics.find(track)
            lyricsLoading = false
        }
    }

    val dur = snapshot.durationMs.coerceAtLeast(1L)
    var dragging by remember { mutableStateOf(false) }
    var dragPos by remember { mutableStateOf(0f) }
    val sliderVal = if (dragging) dragPos else (snapshot.positionMs.toFloat() / dur.toFloat()).coerceIn(0f, 1f)

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(glow.copy(alpha = 0.28f), SungColors.Base, SungColors.Deep)))
            .statusBarsPadding()
            .padding(horizontal = 20.dp, vertical = 10.dp),
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onDismiss) { Icon(Icons.Rounded.Close, "Close", tint = SungColors.TextHeading) }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ModePill("Cover", mode == 0) { mode = 0 }
                    ModePill("Lyrics", mode == 1) { mode = 1 }
                    ModePill("Queue (${snapshot.queue.size})", mode == 2) { mode = 2 }
                }
                IconButton(onClick = onOpenSleepTimer) {
                    Icon(
                        Icons.Rounded.Bedtime,
                        "Sleep Timer",
                        tint = if (snapshot.sleepTimerOption != SleepTimerOption.OFF) SungColors.Warn else SungColors.TextHeading,
                    )
                }
            }

            if (snapshot.sleepTimerOption != SleepTimerOption.OFF) {
                val label = snapshot.sleepRemainingMs?.let { "Sleep in ${formatMs(it)}" } ?: "Sleep: ${snapshot.sleepTimerOption.label}"
                Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                    Text(
                        label,
                        color = SungColors.Warn,
                        fontSize = 11.sp,
                        modifier = Modifier.clip(RoundedCornerShape(999.dp)).background(SungColors.WarnBg).clickable { onOpenSleepTimer() }.padding(horizontal = 10.dp, vertical = 3.dp),
                    )
                }
            }

            Spacer(Modifier.height(8.dp))

            Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                when (mode) {
                    0 -> ArtImage(
                        url = track.artUrl,
                        modifier = Modifier.fillMaxWidth(0.88f).aspectRatio(1f),
                        cornerRadius = 18.dp,
                        onBitmapLoaded = { coverAccent = ImageCache.accentColor(it) },
                    )
                    1 -> {
                        if (lyricsLoading) CircularProgressIndicator(color = SungColors.AccentCyan)
                        else if (lyrics == null || lyrics!!.lines.isEmpty()) Text("No lyrics found on LRCLib", color = SungColors.TextMuted)
                        else {
                            val listState = rememberLazyListState()
                            val activeIdx = if (lyrics!!.synced) {
                                lyrics!!.lines.indexOfLast { (it.startMs ?: Long.MAX_VALUE) <= snapshot.positionMs }
                            } else -1
                            LaunchedEffect(activeIdx) {
                                if (activeIdx >= 0) listState.animateScrollToItem((activeIdx - 2).coerceAtLeast(0))
                            }
                            LazyColumn(
                                state = listState,
                                modifier = Modifier.fillMaxSize(),
                                contentPadding = PaddingValues(vertical = 24.dp),
                                verticalArrangement = Arrangement.spacedBy(12.dp),
                            ) {
                                itemsIndexed(lyrics!!.lines) { idx, line ->
                                    val active = idx == activeIdx
                                    Text(
                                        text = line.text.ifBlank { "♪" },
                                        color = if (active) SungColors.TextHeading else SungColors.TextMuted.copy(alpha = 0.65f),
                                        fontSize = if (active) 21.sp else 17.sp,
                                        fontWeight = if (active) FontWeight.Bold else FontWeight.Normal,
                                        modifier = Modifier.fillMaxWidth().clickable(enabled = line.startMs != null) { line.startMs?.let(onSeek) },
                                    )
                                }
                            }
                        }
                    }
                    2 -> {
                        Column(modifier = Modifier.fillMaxSize()) {
                            if (snapshot.queue.size > 1) {
                                Row(modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp), horizontalArrangement = Arrangement.End) {
                                    TextButton(onClick = onClearUpcoming) {
                                        Icon(Icons.Rounded.ClearAll, null, tint = SungColors.TextMuted, modifier = Modifier.size(16.dp))
                                        Spacer(Modifier.width(4.dp))
                                        Text("Keep current only", color = SungColors.TextMuted, fontSize = 12.sp)
                                    }
                                }
                            }
                            LazyColumn(modifier = Modifier.fillMaxSize()) {
                                itemsIndexed(snapshot.queue) { idx, qTrack ->
                                    val isCur = idx == snapshot.currentIndex
                                    Row(
                                        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp))
                                            .background(if (isCur) SungColors.InfoBg.copy(alpha = 0.55f) else Color.Transparent)
                                            .clickable { onJumpQueue(idx) }.padding(8.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        ArtImage(url = qTrack.artUrl, modifier = Modifier.size(44.dp), cornerRadius = 8.dp)
                                        Spacer(Modifier.width(10.dp))
                                        Column(modifier = Modifier.weight(1f)) {
                                            Text(qTrack.title, color = if (isCur) SungColors.AccentCyan else SungColors.TextHeading, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                            Text(qTrack.artist, color = SungColors.TextMuted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        }
                                        IconButton(onClick = { onRemoveQueueItem(idx) }, modifier = Modifier.size(32.dp)) {
                                            Icon(Icons.Rounded.Close, "Remove", tint = SungColors.TextMuted, modifier = Modifier.size(16.dp))
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(10.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(track.title, color = SungColors.TextHeading, fontSize = 21.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(track.subtitle.ifBlank { track.artist }, color = SungColors.TextMuted, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    snapshot.streamInfo?.let { st ->
                        val kbps = (st.bitrateBps / 1000).coerceAtLeast(1)
                        val codec = if (st.mimeType.contains("opus")) "OPUS" else "AAC"
                        val lufs = st.loudnessLufs?.let { " • %.1f LUFS".format(it) }.orEmpty()
                        Text("$codec • ${kbps} kbps$lufs • ${st.clientUsed}", color = SungColors.AccentCyan.copy(alpha = 0.85f), fontSize = 11.sp)
                    }
                }
                IconButton(onClick = onToggleLike, modifier = Modifier.size(36.dp)) {
                    Icon(if (isLiked) Icons.Rounded.Favorite else Icons.Rounded.FavoriteBorder, "Like", tint = if (isLiked) SungColors.Error else SungColors.TextMuted)
                }
                IconButton(onClick = onStartRadio, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Rounded.Radio, "Radio", tint = SungColors.AccentCyan)
                }
                IconButton(onClick = onShare, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Rounded.Share, "Share", tint = SungColors.TextMuted)
                }
                IconButton(onClick = onAddToPlaylist, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Rounded.Add, "Add", tint = SungColors.TextHeading)
                }
            }

            // Interactive Star Rating bar (spicetify-star-ratings style)
            Row(
                modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                StarRatingBar(
                    currentRating = currentRating,
                    halfStars = halfStars,
                    onRate = { score -> ratingHint = onRate(score) },
                    starSize = 24.dp,
                )
                Text(
                    text = ratingHint.ifBlank {
                        currentRating?.let { "${SungLibraryStore.formatTierLabel(it)}★" } ?: "Rate"
                    },
                    color = SungColors.Warn,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                )
            }

            snapshot.error?.let {
                Spacer(Modifier.height(4.dp))
                Text(it, color = SungColors.Error, fontSize = 12.sp)
            }

            Slider(
                value = sliderVal,
                onValueChange = { dragging = true; dragPos = it },
                onValueChangeFinished = { onSeek((dragPos * dur).toLong()); dragging = false },
                colors = SliderDefaults.colors(
                    thumbColor = SungColors.AccentCyan,
                    activeTrackColor = SungColors.AccentCyan,
                    inactiveTrackColor = SungColors.CardBorder,
                ),
            )

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(formatMs(if (dragging) (dragPos * dur).toLong() else snapshot.positionMs), color = SungColors.TextMuted, fontSize = 12.sp)
                Text(formatMs(snapshot.durationMs), color = SungColors.TextMuted, fontSize = 12.sp)
            }

            Spacer(Modifier.height(8.dp))

            Row(
                modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                IconButton(onClick = onToggleShuffle) {
                    Icon(Icons.Rounded.Shuffle, "Shuffle", tint = if (snapshot.shuffle) SungColors.AccentCyan else SungColors.TextMuted)
                }
                IconButton(onClick = onPrev, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Rounded.SkipPrevious, "Previous", tint = SungColors.TextHeading, modifier = Modifier.size(34.dp))
                }
                Box(
                    modifier = Modifier.size(66.dp).clip(CircleShape).background(SungColors.AccentCyan).clickable(onClick = onTogglePlay),
                    contentAlignment = Alignment.Center,
                ) {
                    if (snapshot.isBuffering) CircularProgressIndicator(color = Color(0xFF0B0D14), strokeWidth = 2.5.dp, modifier = Modifier.size(28.dp))
                    else Icon(if (snapshot.isPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, "Play/Pause", tint = Color(0xFF0B0D14), modifier = Modifier.size(36.dp))
                }
                IconButton(onClick = onNext, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Rounded.SkipNext, "Next", tint = SungColors.TextHeading, modifier = Modifier.size(34.dp))
                }
                IconButton(onClick = onCycleRepeat) {
                    Icon(
                        if (snapshot.repeatMode == RepeatMode.ONE) Icons.Rounded.RepeatOne else Icons.Rounded.Repeat,
                        "Repeat",
                        tint = if (snapshot.repeatMode != RepeatMode.OFF) SungColors.AccentCyan else SungColors.TextMuted,
                    )
                }
            }
        }
    }
}

@Composable
private fun SectionHeader(title: String) {
    Text(
        text = title,
        color = SungColors.TextHeading,
        fontSize = 18.sp,
        fontWeight = FontWeight.Bold,
        modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 8.dp),
    )
}

@Composable
private fun EmptyHint(text: String) {
    Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) {
        Text(text, color = SungColors.TextMuted, fontSize = 14.sp, textAlign = TextAlign.Center)
    }
}

@Composable
private fun SettingsCard(title: String, content: @Composable () -> Unit) {
    Column(
        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(SungColors.Card)
            .border(1.dp, SungColors.CardBorder, RoundedCornerShape(14.dp)).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(title, color = SungColors.AccentCyan, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        content()
    }
}

@Composable
private fun SettingToggle(title: String, desc: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 10.dp)) {
            Text(title, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            Text(desc, color = SungColors.TextMuted, fontSize = 12.sp)
        }
        Switch(
            checked = checked,
            onCheckedChange = onChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = Color(0xFF0B0D14),
                checkedTrackColor = SungColors.AccentCyan,
                uncheckedTrackColor = SungColors.Input,
            ),
        )
    }
}

@Composable
private fun ModePill(label: String, selected: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier.clip(RoundedCornerShape(999.dp))
            .background(if (selected) SungColors.InfoBg else SungColors.Card.copy(alpha = 0.65f))
            .clickable(onClick = onClick).padding(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Text(label, color = if (selected) SungColors.AccentCyan else SungColors.TextMuted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
    }
}

private fun formatMs(ms: Long): String {
    val total = (ms / 1000L).coerceAtLeast(0L)
    return "%d:%02d".format(total / 60, total % 60)
}
