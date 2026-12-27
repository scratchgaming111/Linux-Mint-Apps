package com.sung.player.ui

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
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.FavoriteBorder
import androidx.compose.material.icons.rounded.History
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.LibraryMusic
import androidx.compose.material.icons.rounded.Lyrics
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.QueueMusic
import androidx.compose.material.icons.rounded.Radio
import androidx.compose.material.icons.rounded.Repeat
import androidx.compose.material.icons.rounded.RepeatOne
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Shuffle
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material.icons.rounded.Sync
import androidx.compose.material.icons.rounded.Watch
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.catalog.SungCatalog
import com.sung.player.lyrics.SungLyrics
import com.sung.player.model.CollectionDetail
import com.sung.player.model.CollectionItem
import com.sung.player.model.CollectionKind
import com.sung.player.model.LocalPlaylist
import com.sung.player.model.Lyrics
import com.sung.player.model.PlaybackSnapshot
import com.sung.player.model.RepeatMode
import com.sung.player.model.SearchFilter
import com.sung.player.model.SearchResult
import com.sung.player.model.Shelf
import com.sung.player.model.TopTrackStat
import com.sung.player.model.Track
import com.sung.player.playback.SungPlaybackService
import com.sung.player.store.SungLibraryStore
import com.sung.player.theme.SungColors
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
}

@Composable
fun SungApp(
    store: SungLibraryStore,
    onEnsureService: () -> Unit,
) {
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

    // Library state
    var likedIds by remember { mutableStateOf(store.likedIds()) }
    var likedTracks by remember { mutableStateOf(store.likedTracks()) }
    var recentTracks by remember { mutableStateOf(store.recentTracks()) }
    var topStats by remember { mutableStateOf(store.topStats()) }
    var localPlaylists by remember { mutableStateOf(store.playlists()) }
    var totalPlays by remember { mutableIntStateOf(store.totalPlays()) }

    // Dialogs
    var playlistPickerTrack by remember { mutableStateOf<Track?>(null) }
    var showNewPlaylistDialog by remember { mutableStateOf(false) }

    fun refreshLibrary() {
        likedIds = store.likedIds()
        likedTracks = store.likedTracks()
        recentTracks = store.recentTracks()
        topStats = store.topStats()
        localPlaylists = store.playlists()
        totalPlays = store.totalPlays()
    }

    fun play(tracks: List<Track>, index: Int = 0) {
        onEnsureService()
        scope.launch {
            // Wait briefly if service is still spinning up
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
        homeLoading = true
        homeError = null
        runCatching { SungCatalog.home() }
            .onSuccess { homeShelves = it }
            .onFailure { homeError = it.message ?: "Could not load Home" }
        homeLoading = false
    }

    // Refresh recent plays when current track changes
    LaunchedEffect(snapshot.current?.videoId) {
        refreshLibrary()
    }

    if (showNowPlaying && snapshot.current != null) {
        NowPlayingScreen(
            snapshot = snapshot,
            isLiked = snapshot.current!!.videoId in likedIds,
            onDismiss = { showNowPlaying = false },
            onTogglePlay = { SungPlaybackService.instance?.togglePlayPause() },
            onPrev = { SungPlaybackService.instance?.skipPrev() },
            onNext = { SungPlaybackService.instance?.skipNext() },
            onSeek = { SungPlaybackService.instance?.seekTo(it) },
            onToggleShuffle = { SungPlaybackService.instance?.toggleShuffle() },
            onCycleRepeat = { SungPlaybackService.instance?.cycleRepeat() },
            onToggleLike = {
                snapshot.current?.let { store.toggleLike(it); refreshLibrary() }
            },
            onStartRadio = {
                snapshot.current?.let { SungPlaybackService.instance?.startRadio(it) }
            },
            onAddToPlaylist = { playlistPickerTrack = snapshot.current },
            onJumpQueue = { SungPlaybackService.instance?.jumpToIndex(it) },
        )
        return
    }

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
                detail != null -> {
                    DetailView(
                        detail = detail!!,
                        store = store,
                        snapshot = snapshot,
                        likedIds = likedIds,
                        onBack = { detail = null },
                        onPlayTracks = { list, idx -> play(list, idx) },
                        onToggleLike = { store.toggleLike(it); refreshLibrary() },
                        onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                        onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                        onAddToPlaylist = { playlistPickerTrack = it },
                        onDeleteLocalPlaylist = { id ->
                            store.deletePlaylist(id)
                            refreshLibrary()
                            detail = null
                        },
                    )
                }

                tab == Tab.HOME -> HomeTab(
                    shelves = homeShelves,
                    loading = homeLoading,
                    error = homeError,
                    recent = recentTracks.take(10),
                    snapshot = snapshot,
                    likedIds = likedIds,
                    onRetry = {
                        homeLoading = true
                        homeError = null
                        scope.launch {
                            runCatching { SungCatalog.home() }
                                .onSuccess { homeShelves = it }
                                .onFailure { homeError = it.message ?: "Failed" }
                            homeLoading = false
                        }
                    },
                    onPlay = { list, idx -> play(list, idx) },
                    onOpenCollection = { detail = DetailScreen.Remote(it) },
                    onToggleLike = { store.toggleLike(it); refreshLibrary() },
                    onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                    onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                    onAddToPlaylist = { playlistPickerTrack = it },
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
                    onPlay = { list, idx -> play(list, idx) },
                    onOpenCollection = { detail = DetailScreen.Remote(it) },
                    onToggleLike = { store.toggleLike(it); refreshLibrary() },
                    onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                    onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                    onAddToPlaylist = { playlistPickerTrack = it },
                )

                tab == Tab.LIBRARY -> LibraryTab(
                    liked = likedTracks,
                    recent = recentTracks,
                    topStats = topStats,
                    totalPlays = totalPlays,
                    playlists = localPlaylists,
                    snapshot = snapshot,
                    likedIds = likedIds,
                    onPlay = { list, idx -> play(list, idx) },
                    onOpenLocalPlaylist = { detail = DetailScreen.Local(it) },
                    onNewPlaylist = { showNewPlaylistDialog = true },
                    onToggleLike = { store.toggleLike(it); refreshLibrary() },
                    onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                    onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                    onAddToPlaylist = { playlistPickerTrack = it },
                )

                tab == Tab.SETTINGS -> SettingsTab(
                    store = store,
                    snapshot = snapshot,
                    onSyncWatch = {
                        onEnsureService()
                        SungPlaybackService.instance?.triggerWatchSync()
                    },
                )
            }
        }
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
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = SungColors.TextPrimary,
                        unfocusedTextColor = SungColors.TextPrimary,
                        focusedBorderColor = SungColors.AccentCyan,
                        unfocusedBorderColor = SungColors.InputBorder,
                    ),
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    if (name.isNotBlank()) {
                        store.createPlaylist(name)
                        refreshLibrary()
                    }
                    showNewPlaylistDialog = false
                }) {
                    Text("Create", color = SungColors.AccentCyan)
                }
            },
            dismissButton = {
                TextButton(onClick = { showNewPlaylistDialog = false }) {
                    Text("Cancel", color = SungColors.TextMuted)
                }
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
                                Icon(Icons.Rounded.QueueMusic, null, tint = SungColors.AccentCyan)
                                Spacer(Modifier.width(10.dp))
                                Text(pl.name, color = SungColors.TextPrimary, fontSize = 15.sp)
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    playlistPickerTrack = null
                    showNewPlaylistDialog = true
                }) {
                    Text("New playlist", color = SungColors.AccentCyan)
                }
            },
            dismissButton = {
                TextButton(onClick = { playlistPickerTrack = null }) {
                    Text("Close", color = SungColors.TextMuted)
                }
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
    onRetry: () -> Unit,
    onPlay: (List<Track>, Int) -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(bottom = 16.dp),
    ) {
        item {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column {
                    Text("Sung", color = SungColors.TextHeading, fontSize = 26.sp, fontWeight = FontWeight.Bold)
                    Text("Native YouTube Music • Zero ads • Watch sync", color = SungColors.TextMuted, fontSize = 12.sp)
                }
                if (snapshot.watchNodeCount > 0) {
                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(SungColors.OkBg)
                            .padding(horizontal = 10.dp, vertical = 5.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Rounded.Watch, null, tint = SungColors.Ok, modifier = Modifier.size(14.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Watch", color = SungColors.Ok, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                    }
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
                    Button(
                        onClick = onRetry,
                        colors = ButtonDefaults.buttonColors(containerColor = SungColors.Accent),
                    ) {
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
                        items(shelf.collections) { col ->
                            CollectionCard(item = col, onClick = { onOpenCollection(col) })
                        }
                    }
                }
            }
            if (shelf.tracks.isNotEmpty()) {
                itemsIndexed(shelf.tracks.take(8)) { idx, track ->
                    TrackRow(
                        track = track,
                        isCurrent = snapshot.current?.videoId == track.videoId,
                        isLiked = track.videoId in likedIds,
                        onClick = { onPlay(shelf.tracks, idx) },
                        onToggleLike = { onToggleLike(track) },
                        onPlayNext = { onPlayNext(track) },
                        onStartRadio = { onStartRadio(track) },
                        onAddToPlaylist = { onAddToPlaylist(track) },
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
    onQueryChange: (String) -> Unit,
    onFilterChange: (SearchFilter) -> Unit,
    onSubmit: () -> Unit,
    onHistoryTap: (String) -> Unit,
    onPlay: (List<Track>, Int) -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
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
                    IconButton(onClick = { onQueryChange("") }) {
                        Icon(Icons.Rounded.Close, null, tint = SungColors.TextMuted)
                    }
                }
            },
            singleLine = true,
            shape = RoundedCornerShape(12.dp),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { onSubmit() }),
            colors = OutlinedTextFieldDefaults.colors(
                focusedContainerColor = SungColors.Input,
                unfocusedContainerColor = SungColors.Input,
                focusedBorderColor = SungColors.AccentCyan,
                unfocusedBorderColor = SungColors.InputBorder,
                focusedTextColor = SungColors.TextHeading,
                unfocusedTextColor = SungColors.TextPrimary,
            ),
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
                item {
                    Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(color = SungColors.AccentCyan)
                    }
                }
            } else if (error != null) {
                item {
                    Text(error, color = SungColors.Error, modifier = Modifier.padding(16.dp))
                }
            } else if (result.tracks.isEmpty() && result.collections.isEmpty()) {
                if (history.isNotEmpty()) {
                    item { SectionHeader("Recent Searches") }
                    items(history) { h ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onHistoryTap(h) }
                                .padding(horizontal = 16.dp, vertical = 11.dp),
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
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = 12.dp),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            items(result.collections) { col ->
                                CollectionCard(item = col, onClick = { onOpenCollection(col) })
                            }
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
                            onClick = { onPlay(result.tracks, idx) },
                            onToggleLike = { onToggleLike(track) },
                            onPlayNext = { onPlayNext(track) },
                            onStartRadio = { onStartRadio(track) },
                            onAddToPlaylist = { onAddToPlaylist(track) },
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
    snapshot: PlaybackSnapshot,
    likedIds: Set<String>,
    onPlay: (List<Track>, Int) -> Unit,
    onOpenLocalPlaylist: (LocalPlaylist) -> Unit,
    onNewPlaylist: () -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
) {
    var section by remember { mutableIntStateOf(0) }
    val tabs = listOf("Likes (${liked.size})", "Playlists (${playlists.size})", "History", "Stats")

    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column {
                Text("Library", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                Text("$totalPlays total plays stored locally", color = SungColors.TextMuted, fontSize = 12.sp)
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
                        selectedContainerColor = SungColors.InfoBg,
                        selectedLabelColor = SungColors.AccentCyan,
                    ),
                )
            }
        }

        LazyColumn(modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
            when (section) {
                0 -> {
                    if (liked.isEmpty()) {
                        item { EmptyHint("Heart a song to save it to your local library.") }
                    } else {
                        itemsIndexed(liked) { idx, track ->
                            TrackRow(
                                track = track,
                                isCurrent = snapshot.current?.videoId == track.videoId,
                                isLiked = true,
                                onClick = { onPlay(liked, idx) },
                                onToggleLike = { onToggleLike(track) },
                                onPlayNext = { onPlayNext(track) },
                                onStartRadio = { onStartRadio(track) },
                                onAddToPlaylist = { onAddToPlaylist(track) },
                            )
                        }
                    }
                }

                1 -> {
                    if (playlists.isEmpty()) {
                        item { EmptyHint("Tap + to create a local playlist.") }
                    } else {
                        items(playlists) { pl ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable { onOpenLocalPlaylist(pl) }
                                    .padding(horizontal = 16.dp, vertical = 10.dp),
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
                }

                2 -> {
                    if (recent.isEmpty()) {
                        item { EmptyHint("Play a song to start your history.") }
                    } else {
                        itemsIndexed(recent) { idx, track ->
                            TrackRow(
                                track = track,
                                isCurrent = snapshot.current?.videoId == track.videoId,
                                isLiked = track.videoId in likedIds,
                                onClick = { onPlay(recent, idx) },
                                onToggleLike = { onToggleLike(track) },
                                onPlayNext = { onPlayNext(track) },
                                onStartRadio = { onStartRadio(track) },
                                onAddToPlaylist = { onAddToPlaylist(track) },
                            )
                        }
                    }
                }

                3 -> {
                    if (topStats.isEmpty()) {
                        item { EmptyHint("Top played tracks will appear here.") }
                    } else {
                        itemsIndexed(topStats) { idx, stat ->
                            TrackRow(
                                track = stat.track,
                                isCurrent = snapshot.current?.videoId == stat.track.videoId,
                                isLiked = stat.track.videoId in likedIds,
                                trailingExtra = "${stat.playCount} plays",
                                onClick = { onPlay(topStats.map { it.track }, idx) },
                                onToggleLike = { onToggleLike(stat.track) },
                                onPlayNext = { onPlayNext(stat.track) },
                                onStartRadio = { onStartRadio(stat.track) },
                                onAddToPlaylist = { onAddToPlaylist(stat.track) },
                            )
                        }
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
    onBack: () -> Unit,
    onPlayTracks: (List<Track>, Int) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onDeleteLocalPlaylist: (Long) -> Unit,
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

    val title: String
    val subtitle: String
    val artUrl: String?
    val tracks: List<Track>

    when (detail) {
        is DetailScreen.Local -> {
            title = detail.playlist.name
            tracks = store.playlistTracks(detail.playlist.id)
            subtitle = "${tracks.size} songs • Local playlist"
            artUrl = tracks.firstOrNull()?.artUrl
        }
        is DetailScreen.Remote -> {
            title = remoteDetail?.item?.title ?: detail.item.title
            subtitle = remoteDetail?.item?.subtitle ?: detail.item.subtitle
            artUrl = remoteDetail?.item?.artUrl ?: detail.item.artUrl
            tracks = remoteDetail?.tracks ?: emptyList()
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
                    Icon(Icons.Rounded.ArrowBack, contentDescription = "Back", tint = SungColors.TextHeading)
                }
                if (detail is DetailScreen.Local) {
                    IconButton(onClick = { onDeleteLocalPlaylist(detail.playlist.id) }) {
                        Icon(Icons.Rounded.Delete, contentDescription = "Delete", tint = SungColors.Error)
                    }
                }
            }
            Column(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                ArtImage(url = artUrl, modifier = Modifier.size(180.dp), cornerRadius = 14.dp)
                Spacer(Modifier.height(14.dp))
                Text(title, color = SungColors.TextHeading, fontSize = 22.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
                Spacer(Modifier.height(4.dp))
                Text(subtitle, color = SungColors.TextMuted, fontSize = 13.sp, textAlign = TextAlign.Center)
                Spacer(Modifier.height(14.dp))
                if (tracks.isNotEmpty()) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Button(
                            onClick = { onPlayTracks(tracks, 0) },
                            colors = ButtonDefaults.buttonColors(containerColor = SungColors.Accent),
                        ) {
                            Icon(Icons.Rounded.PlayArrow, null, tint = Color(0xFF0B0D14))
                            Spacer(Modifier.width(4.dp))
                            Text("Play", color = Color(0xFF0B0D14), fontWeight = FontWeight.SemiBold)
                        }
                        Button(
                            onClick = { onPlayTracks(tracks.shuffled(), 0) },
                            colors = ButtonDefaults.buttonColors(containerColor = SungColors.Card),
                        ) {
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
            item {
                Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = SungColors.AccentCyan)
                }
            }
        } else if (error != null) {
            item { Text(error!!, color = SungColors.Error, modifier = Modifier.padding(16.dp)) }
        } else {
            itemsIndexed(tracks) { idx, track ->
                TrackRow(
                    track = track,
                    isCurrent = snapshot.current?.videoId == track.videoId,
                    isLiked = track.videoId in likedIds,
                    onClick = { onPlayTracks(tracks, idx) },
                    onToggleLike = { onToggleLike(track) },
                    onPlayNext = { onPlayNext(track) },
                    onStartRadio = { onStartRadio(track) },
                    onAddToPlaylist = { onAddToPlaylist(track) },
                )
            }
        }
    }
}

@Composable
private fun SettingsTab(
    store: SungLibraryStore,
    snapshot: PlaybackSnapshot,
    onSyncWatch: () -> Unit,
) {
    var saver by remember { mutableStateOf(store.audioSaver) }
    var normalize by remember { mutableStateOf(store.loudnessNormalize) }
    var autoRadio by remember { mutableStateOf(store.autoRadio) }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        contentPadding = PaddingValues(vertical = 16.dp),
    ) {
        item {
            Text("Settings", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
        }

        item {
            SettingsCard("Audio & Playback") {
                SettingToggle("Loudness Normalization", "Attenuates loud songs toward -14 LUFS (Sung default)", normalize) {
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
            SettingsCard("Pixel Watch Sync") {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = if (snapshot.watchNodeCount > 0) "Watch connected (${snapshot.watchNodeCount} node)" else "No watch connected yet",
                            color = if (snapshot.watchNodeCount > 0) SungColors.Ok else SungColors.Warn,
                            fontSize = 14.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Text(
                            text = "Pushes track, artist, cover art, and play state over Wearable Data Layer (works over Bluetooth).",
                            color = SungColors.TextMuted,
                            fontSize = 12.sp,
                        )
                    }
                    IconButton(onClick = onSyncWatch) {
                        Icon(Icons.Rounded.Sync, contentDescription = "Sync now", tint = SungColors.AccentCyan)
                    }
                }
            }
        }

        item {
            SettingsCard("About Sung Android") {
                Text(
                    text = "Powered by Sung's direct YouTube Music Innertube engine (WEB_REMIX + VISIONOS direct streams) and LRCLib synced lyrics. Built in TokyoNight-Sapphire dark theme.",
                    color = SungColors.TextMuted,
                    fontSize = 13.sp,
                )
            }
        }
    }
}

@Composable
private fun NowPlayingScreen(
    snapshot: PlaybackSnapshot,
    isLiked: Boolean,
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
    onJumpQueue: (Int) -> Unit,
) {
    val track = snapshot.current ?: return
    var mode by remember { mutableIntStateOf(0) } // 0 = Cover, 1 = Lyrics, 2 = Queue
    var coverAccent by remember { mutableStateOf(SungColors.Accent) }
    val glow by animateColorAsState(coverAccent, label = "coverGlow")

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
            .background(
                Brush.verticalGradient(
                    listOf(glow.copy(alpha = 0.28f), SungColors.Base, SungColors.Deep)
                )
            )
            .statusBarsPadding()
            .padding(horizontal = 20.dp, vertical = 10.dp),
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Rounded.Close, contentDescription = "Close", tint = SungColors.TextHeading)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ModePill("Cover", mode == 0) { mode = 0 }
                    ModePill("Lyrics", mode == 1) { mode = 1 }
                    ModePill("Queue", mode == 2) { mode = 2 }
                }
                IconButton(onClick = onAddToPlaylist) {
                    Icon(Icons.Rounded.Add, contentDescription = "Add", tint = SungColors.TextHeading)
                }
            }

            Spacer(Modifier.height(14.dp))

            Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                when (mode) {
                    0 -> ArtImage(
                        url = track.artUrl,
                        modifier = Modifier.fillMaxWidth(0.9f).aspectRatio(1f),
                        cornerRadius = 18.dp,
                        onBitmapLoaded = { coverAccent = ImageCache.accentColor(it) },
                    )

                    1 -> {
                        if (lyricsLoading) {
                            CircularProgressIndicator(color = SungColors.AccentCyan)
                        } else if (lyrics == null || lyrics!!.lines.isEmpty()) {
                            Text("No lyrics found on LRCLib", color = SungColors.TextMuted)
                        } else {
                            val listState = rememberLazyListState()
                            val activeIdx = if (lyrics!!.synced) {
                                lyrics!!.lines.indexOfLast { (it.startMs ?: Long.MAX_VALUE) <= snapshot.positionMs }
                            } else -1
                            LaunchedEffect(activeIdx) {
                                if (activeIdx >= 0) {
                                    listState.animateScrollToItem((activeIdx - 2).coerceAtLeast(0))
                                }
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
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable(enabled = line.startMs != null) {
                                                line.startMs?.let(onSeek)
                                            },
                                    )
                                }
                            }
                        }
                    }

                    2 -> {
                        LazyColumn(modifier = Modifier.fillMaxSize()) {
                            itemsIndexed(snapshot.queue) { idx, qTrack ->
                                val isCur = idx == snapshot.currentIndex
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clip(RoundedCornerShape(10.dp))
                                        .background(if (isCur) SungColors.InfoBg.copy(alpha = 0.55f) else Color.Transparent)
                                        .clickable { onJumpQueue(idx) }
                                        .padding(8.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    ArtImage(url = qTrack.artUrl, modifier = Modifier.size(44.dp), cornerRadius = 8.dp)
                                    Spacer(Modifier.width(10.dp))
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(
                                            qTrack.title,
                                            color = if (isCur) SungColors.AccentCyan else SungColors.TextHeading,
                                            fontSize = 14.sp,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                        Text(
                                            qTrack.artist,
                                            color = SungColors.TextMuted,
                                            fontSize = 12.sp,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(14.dp))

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
                        Text("$codec • ${kbps} kbps", color = SungColors.AccentCyan.copy(alpha = 0.85f), fontSize = 11.sp)
                    }
                }
                IconButton(onClick = onToggleLike) {
                    Icon(
                        if (isLiked) Icons.Rounded.Favorite else Icons.Rounded.FavoriteBorder,
                        contentDescription = "Like",
                        tint = if (isLiked) SungColors.Error else SungColors.TextMuted,
                    )
                }
                IconButton(onClick = onStartRadio) {
                    Icon(Icons.Rounded.Radio, contentDescription = "Radio", tint = SungColors.AccentCyan)
                }
            }

            snapshot.error?.let {
                Spacer(Modifier.height(4.dp))
                Text(it, color = SungColors.Error, fontSize = 12.sp)
            }

            Slider(
                value = sliderVal,
                onValueChange = { dragging = true; dragPos = it },
                onValueChangeFinished = {
                    onSeek((dragPos * dur).toLong())
                    dragging = false
                },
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

            Spacer(Modifier.height(10.dp))

            Row(
                modifier = Modifier.fillMaxWidth().padding(bottom = 18.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                IconButton(onClick = onToggleShuffle) {
                    Icon(
                        Icons.Rounded.Shuffle,
                        contentDescription = "Shuffle",
                        tint = if (snapshot.shuffle) SungColors.AccentCyan else SungColors.TextMuted,
                    )
                }
                IconButton(onClick = onPrev, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Rounded.SkipPrevious, contentDescription = "Previous", tint = SungColors.TextHeading, modifier = Modifier.size(34.dp))
                }
                Box(
                    modifier = Modifier
                        .size(66.dp)
                        .clip(CircleShape)
                        .background(SungColors.AccentCyan)
                        .clickable(onClick = onTogglePlay),
                    contentAlignment = Alignment.Center,
                ) {
                    if (snapshot.isBuffering) {
                        CircularProgressIndicator(color = Color(0xFF0B0D14), strokeWidth = 2.5.dp, modifier = Modifier.size(28.dp))
                    } else {
                        Icon(
                            if (snapshot.isPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                            contentDescription = "Play/Pause",
                            tint = Color(0xFF0B0D14),
                            modifier = Modifier.size(36.dp),
                        )
                    }
                }
                IconButton(onClick = onNext, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Rounded.SkipNext, contentDescription = "Next", tint = SungColors.TextHeading, modifier = Modifier.size(34.dp))
                }
                IconButton(onClick = onCycleRepeat) {
                    Icon(
                        if (snapshot.repeatMode == RepeatMode.ONE) Icons.Rounded.RepeatOne else Icons.Rounded.Repeat,
                        contentDescription = "Repeat",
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
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(SungColors.Card)
            .border(1.dp, SungColors.CardBorder, RoundedCornerShape(14.dp))
            .padding(14.dp),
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
        modifier = Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(if (selected) SungColors.InfoBg else SungColors.Card.copy(alpha = 0.65f))
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Text(
            text = label,
            color = if (selected) SungColors.AccentCyan else SungColors.TextMuted,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
        )
    }
}

private fun formatMs(ms: Long): String {
    val total = (ms / 1000L).coerceAtLeast(0L)
    val m = total / 60
    val s = total % 60
    return "%d:%02d".format(m, s)
}
