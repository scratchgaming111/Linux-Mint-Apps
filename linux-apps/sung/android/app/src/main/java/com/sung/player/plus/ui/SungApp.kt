package com.sung.player.plus.ui

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.audio.OfflineCacheManager
import com.sung.player.plus.catalog.LocalMediaScanner
import com.sung.player.plus.catalog.MusicServerClient
import com.sung.player.plus.catalog.SpotdlEngine
import com.sung.player.plus.catalog.SungCatalog
import com.sung.player.plus.model.*
import com.sung.player.plus.playback.SungPlaybackService
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungColors
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private enum class Tab(val label: String) {
    HOME("Home"),
    DISCOVER("Discover"),
    SEARCH("Search"),
    LIBRARY("Library"),
    SPOTDL("spotDL"),
    SETTINGS("Settings"),
}

private sealed class DetailScreen {
    data class Remote(val item: CollectionItem) : DetailScreen()
    data class Mood(val tile: MoodTile) : DetailScreen()
    data class Local(val playlist: LocalPlaylist) : DetailScreen()
    data class Smart(val smart: SmartPlaylist) : DetailScreen()
    data class RatingTier(val tier: RatingTierPlaylist) : DetailScreen()
    data class Server(val cfg: MusicServerConfig) : DetailScreen()
    data object Liked : DetailScreen()
    data object Recent : DetailScreen()
    data object Stats : DetailScreen()
    data object LocalFiles : DetailScreen()
    data object Sessions : DetailScreen()
    data object Blocked : DetailScreen()
    data object Following : DetailScreen()
}

private fun shareTrack(context: Context, track: Track) {
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_TEXT, "${track.title} — ${track.artist}\n${track.shareUrl}")
    }
    context.startActivity(Intent.createChooser(intent, "Share track"))
}

@Composable
fun SungApp(
    store: SungLibraryStore,
    onEnsureService: () -> Unit,
    incomingShareUrl: String = "",
    onConsumeShareUrl: () -> Unit = {},
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val snapshot by SungPlaybackService.state.collectAsState()

    var tab by remember { mutableStateOf(Tab.HOME) }
    var detail by remember { mutableStateOf<DetailScreen?>(null) }
    var nowPlayingOpen by remember { mutableStateOf(false) }

    var appearance by remember { mutableStateOf(store.appearanceSettings) }
    var coverAccent by remember { mutableStateOf<Color?>(null) }
    LaunchedEffect(appearance, coverAccent) {
        SungColors.applyTheme(appearance.themePreset, appearance.accentPreset, coverAccent)
    }

    // Home state
    var homeShelves by remember { mutableStateOf<List<Shelf>>(emptyList()) }
    var homeLoading by remember { mutableStateOf(true) }
    var homeError by remember { mutableStateOf<String?>(null) }

    // Discover state
    var discoverData by remember { mutableStateOf<DiscoverData?>(null) }
    var discoverLoading by remember { mutableStateOf(false) }
    var discoverError by remember { mutableStateOf<String?>(null) }
    var chartCountry by remember { mutableStateOf(store.chartCountry) }

    // Search state
    var searchQuery by remember { mutableStateOf("") }
    var searchFilter by remember { mutableStateOf(SearchFilter.ALL) }
    var searchResult by remember { mutableStateOf(SearchResult()) }
    var searchLoading by remember { mutableStateOf(false) }

    // Library & Reactive Counters
    var libVersion by remember { mutableIntStateOf(0) }
    var serversVersion by remember { mutableIntStateOf(0) }
    var pendingSpotdlUrl by remember { mutableStateOf("") }
    val likedIds = remember(libVersion) { store.likedIds() }
    val ratingsMap = remember(libVersion) { store.allRatingsMap() }

    // Dialogs
    var playlistTargetTrack by remember { mutableStateOf<Track?>(null) }
    var ratingTargetTrack by remember { mutableStateOf<Track?>(null) }
    var showCreatePlaylist by remember { mutableStateOf(false) }
    var showCreateSmartPlaylist by remember { mutableStateOf(false) }
    var showCreateFolder by remember { mutableStateOf(false) }
    var showAddServer by remember { mutableStateOf(false) }
    var snackText by remember { mutableStateOf<String?>(null) }

    fun toast(msg: String) { snackText = msg }

    fun loadHome() {
        scope.launch {
            homeLoading = true; homeError = null
            runCatching { SungCatalog.home() }
                .onSuccess { homeShelves = it }
                .onFailure { homeError = it.message }
            homeLoading = false
        }
    }

    fun loadDiscover(country: String) {
        chartCountry = country
        store.chartCountry = country
        scope.launch {
            discoverLoading = true; discoverError = null
            runCatching { SungCatalog.discover(country) }
                .onSuccess { discoverData = it }
                .onFailure { discoverError = it.message }
            discoverLoading = false
        }
    }

    fun playTracks(tracks: List<Track>, index: Int) {
        onEnsureService()
        SungPlaybackService.instance?.playTracks(tracks, index)
    }

    fun saveOffline(track: Track) {
        toast("Saving ${track.title} offline…")
        scope.launch {
            OfflineCacheManager.downloadTrack(context, track, saver = store.audioSaver)
                .onSuccess { toast("Saved offline: ${track.title}"); libVersion++ }
                .onFailure { toast("Offline save failed: ${it.message}") }
        }
    }

    fun handleQuickRate(track: Track, r: Double) {
        val res = store.rateTrack(track, r)
        libVersion++
        toast(if (res.removed) "Removed rating for ${track.title}" else "Rated ${track.title}: ${SungLibraryStore.formatTierLabel(res.canonical ?: r)}★")
    }

    // Handle deep links / Android share sheet URLs
    LaunchedEffect(incomingShareUrl) {
        if (incomingShareUrl.isNotBlank()) {
            when {
                SpotdlEngine.isSpotifyUrl(incomingShareUrl) -> {
                    pendingSpotdlUrl = SpotdlEngine.extractSpotifyUrl(incomingShareUrl) ?: incomingShareUrl
                    tab = Tab.SPOTDL
                    detail = null
                }
                incomingShareUrl.contains("music.youtube.com") || incomingShareUrl.contains("youtu.be") -> {
                    val vid = Regex("""(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})""").find(incomingShareUrl)?.groupValues?.get(1)
                    if (vid != null) {
                        searchQuery = vid
                        tab = Tab.SEARCH
                        detail = null
                    }
                }
            }
            onConsumeShareUrl()
        }
    }

    // Initial loads + live ADB wireless sync listener
    LaunchedEffect(Unit) {
        store.writeSyncSnapshot()
        loadHome()
        while (true) {
            val (synced, changed) = store.consumeIncomingSync()
            if (synced && changed > 0) {
                libVersion++
                toast("Synced $changed update(s) from PC")
            }
            delay(3500L)
        }
    }

    LaunchedEffect(tab) {
        if (tab == Tab.DISCOVER && discoverData == null && !discoverLoading) loadDiscover(chartCountry)
    }

    LaunchedEffect(snackText) {
        if (snackText != null) { delay(2400L); snackText = null }
    }

    Box(modifier = Modifier.fillMaxSize().background(SungColors.Base)) {
        if (nowPlayingOpen && snapshot.current != null) {
            NowPlayingScreen(
                snapshot = snapshot,
                store = store,
                appearance = appearance,
                currentRating = ratingsMap[snapshot.current!!.videoId],
                isLiked = snapshot.current!!.videoId in likedIds,
                onDismiss = { nowPlayingOpen = false },
                onStageChange = { st -> appearance = appearance.copy(stageStyle = st); store.appearanceSettings = appearance },
                onToggleLike = { store.toggleLike(it); libVersion++ },
                onRate = { t, r -> handleQuickRate(t, r) },
                onShare = { shareTrack(context, it) },
                onAddToPlaylist = { playlistTargetTrack = it },
                onSaveOffline = { saveOffline(it) },
                onCoverAccent = { c -> coverAccent = c },
            )
        } else {
            Scaffold(
                containerColor = SungColors.Base,
                bottomBar = {
                    Column(modifier = Modifier.background(SungColors.Deep).windowInsetsPadding(WindowInsets.navigationBars)) {
                        if (snapshot.current != null) {
                            MiniPlayer(
                                snapshot = snapshot,
                                currentRating = ratingsMap[snapshot.current!!.videoId],
                                showInlineStars = appearance.starsInBar,
                                onQuickRate = { r -> handleQuickRate(snapshot.current!!, r) },
                                onOpen = { nowPlayingOpen = true },
                                onTogglePlay = { onEnsureService(); SungPlaybackService.instance?.togglePlayPause() },
                                onNext = { onEnsureService(); SungPlaybackService.instance?.skipNext() },
                            )
                        }
                        NavigationBar(containerColor = SungColors.Deep, tonalElevation = 0.dp) {
                            listOf(
                                Triple(Tab.HOME, Icons.Rounded.Home, "Home"),
                                Triple(Tab.DISCOVER, Icons.Rounded.Explore, "Discover"),
                                Triple(Tab.SEARCH, Icons.Rounded.Search, "Search"),
                                Triple(Tab.LIBRARY, Icons.Rounded.LibraryMusic, "Library"),
                                Triple(Tab.SPOTDL, Icons.Rounded.Download, "spotDL"),
                            ).forEach { (t, icon, label) ->
                                NavigationBarItem(
                                    selected = tab == t && detail == null,
                                    onClick = { detail = null; tab = t },
                                    icon = { Icon(icon, label) },
                                    label = { Text(label, fontSize = 10.sp, maxLines = 1) },
                                    colors = NavigationBarItemDefaults.colors(
                                        selectedIconColor = Color(0xFF0B0D14),
                                        selectedTextColor = SungColors.AccentCyan,
                                        indicatorColor = SungColors.Accent,
                                        unselectedIconColor = SungColors.TextMuted,
                                        unselectedTextColor = SungColors.TextMuted,
                                    ),
                                )
                            }
                        }
                    }
                },
            ) { innerPad ->
                Box(modifier = Modifier.fillMaxSize().padding(innerPad).windowInsetsPadding(WindowInsets.statusBars)) {
                    SeasonParticlesOverlay(effect = appearance.seasonEffect)

                    val activeDetail = detail
                    if (activeDetail != null) {
                        DetailHost(
                            detail = activeDetail,
                            store = store,
                            currentTrackId = snapshot.current?.videoId,
                            likedIds = likedIds,
                            ratingsMap = ratingsMap,
                            showInlineStars = appearance.starsInRows,
                            compactRows = appearance.compactRows,
                            onBack = { detail = null },
                            onOpenCollection = { detail = DetailScreen.Remote(it) },
                            onPlayTracks = ::playTracks,
                            onToggleLike = { store.toggleLike(it); libVersion++ },
                            onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                            onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                            onAddToPlaylist = { playlistTargetTrack = it },
                            onSaveOffline = ::saveOffline,
                            onToggleBlock = { t -> val b = store.toggleBlock(t); libVersion++; toast(if (b) "Blocked from radio" else "Unblocked") },
                            onRate = { ratingTargetTrack = it },
                            onQuickRate = ::handleQuickRate,
                            onShare = { shareTrack(context, it) },
                            onChanged = { libVersion++ },
                        )
                    } else {
                        when (tab) {
                            Tab.HOME -> HomeView(
                                shelves = homeShelves,
                                pinned = remember(libVersion) { store.pinnedItems() },
                                loading = homeLoading,
                                error = homeError,
                                currentTrackId = snapshot.current?.videoId,
                                likedIds = likedIds,
                                ratingsMap = ratingsMap,
                                showInlineStars = appearance.starsInRows,
                                compactRows = appearance.compactRows,
                                onRefresh = ::loadHome,
                                onOpenSettings = { tab = Tab.SETTINGS },
                                onOpenCollection = { detail = DetailScreen.Remote(it) },
                                onOpenPinned = { p -> detail = DetailScreen.Remote(CollectionItem(p.itemId, p.kind, p.title, p.subtitle, p.artUrl)) },
                                onPlayTracks = ::playTracks,
                                onToggleLike = { store.toggleLike(it); libVersion++ },
                                onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                                onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                                onAddToPlaylist = { playlistTargetTrack = it },
                                onSaveOffline = ::saveOffline,
                                onRate = { ratingTargetTrack = it },
                                onQuickRate = ::handleQuickRate,
                                onShare = { shareTrack(context, it) },
                            )
                            Tab.DISCOVER -> DiscoverScreen(
                                data = discoverData,
                                loading = discoverLoading,
                                error = discoverError,
                                countryCode = chartCountry,
                                currentTrackId = snapshot.current?.videoId,
                                likedIds = likedIds,
                                ratingsMap = ratingsMap,
                                showInlineStars = appearance.starsInRows,
                                compactRows = appearance.compactRows,
                                onRefresh = ::loadDiscover,
                                onOpenCollection = { detail = DetailScreen.Remote(it) },
                                onOpenMood = { detail = DetailScreen.Mood(it) },
                                onPlayTrack = ::playTracks,
                                onToggleLike = { store.toggleLike(it); libVersion++ },
                                onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                                onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                                onAddToPlaylist = { playlistTargetTrack = it },
                                onRateTrack = { ratingTargetTrack = it },
                                onQuickRate = ::handleQuickRate,
                            )
                            Tab.SEARCH -> SearchView(
                                query = searchQuery,
                                filter = searchFilter,
                                result = searchResult,
                                loading = searchLoading,
                                history = remember(libVersion) { store.searchHistory() },
                                currentTrackId = snapshot.current?.videoId,
                                likedIds = likedIds,
                                ratingsMap = ratingsMap,
                                showInlineStars = appearance.starsInRows,
                                compactRows = appearance.compactRows,
                                onQueryChange = { searchQuery = it },
                                onFilterChange = { f -> searchFilter = f },
                                onSearch = { q ->
                                    if (q.isNotBlank()) {
                                        store.saveSearch(q); libVersion++
                                        scope.launch {
                                            searchLoading = true
                                            searchResult = runCatching { SungCatalog.search(q, searchFilter) }.getOrDefault(SearchResult())
                                            searchLoading = false
                                        }
                                    }
                                },
                                onClearHistory = { store.clearSearchHistory(); libVersion++ },
                                onOpenCollection = { detail = DetailScreen.Remote(it) },
                                onPlayTracks = ::playTracks,
                                onToggleLike = { store.toggleLike(it); libVersion++ },
                                onPlayNext = { onEnsureService(); SungPlaybackService.instance?.enqueueNext(it) },
                                onStartRadio = { onEnsureService(); SungPlaybackService.instance?.startRadio(it) },
                                onAddToPlaylist = { playlistTargetTrack = it },
                                onSaveOffline = ::saveOffline,
                                onRate = { ratingTargetTrack = it },
                                onQuickRate = ::handleQuickRate,
                                onShare = { shareTrack(context, it) },
                            )
                            Tab.LIBRARY -> LibraryView(
                                store = store,
                                libVersion = libVersion,
                                serversVersion = serversVersion,
                                onOpenLiked = { detail = DetailScreen.Liked },
                                onOpenRecent = { detail = DetailScreen.Recent },
                                onOpenStats = { detail = DetailScreen.Stats },
                                onOpenLocalFiles = { detail = DetailScreen.LocalFiles },
                                onOpenSessions = { detail = DetailScreen.Sessions },
                                onOpenBlocked = { detail = DetailScreen.Blocked },
                                onOpenFollowing = { detail = DetailScreen.Following },
                                onOpenPlaylist = { detail = DetailScreen.Local(it) },
                                onOpenSmart = { detail = DetailScreen.Smart(it) },
                                onOpenRatingTier = { detail = DetailScreen.RatingTier(it) },
                                onOpenServer = { detail = DetailScreen.Server(it) },
                                onWeightedMix = {
                                    val mix = store.buildWeightedMix(25)
                                    if (mix.isEmpty()) toast("Rate some songs first to generate a Weighted Mix!")
                                    else { playTracks(mix, 0); toast("Playing ${mix.size}-track Weighted Mix") }
                                },
                                onCreatePlaylist = { showCreatePlaylist = true },
                                onCreateSmart = { showCreateSmartPlaylist = true },
                                onCreateFolder = { showCreateFolder = true },
                                onAddServer = { showAddServer = true },
                                onOpenSettings = { tab = Tab.SETTINGS },
                                onChanged = { libVersion++ },
                            )
                            Tab.SPOTDL -> SpotdlScreen(
                                store = store,
                                initialUrl = pendingSpotdlUrl,
                                onClearInitialUrl = { pendingSpotdlUrl = "" },
                                currentTrackId = snapshot.current?.videoId,
                                likedIds = likedIds,
                                onPlayTracks = ::playTracks,
                                onToggleLike = { store.toggleLike(it); libVersion++ },
                                onAddToPlaylist = { playlistTargetTrack = it },
                                onOfflineChanged = { libVersion++ },
                            )
                            Tab.SETTINGS -> SettingsScreen(
                                store = store,
                                snapshot = snapshot,
                                appearance = appearance,
                                onAppearanceChange = { a -> appearance = a; store.appearanceSettings = a },
                                onRatingsSettingsChanged = { libVersion++ },
                                onOpenServerDialog = { showAddServer = true },
                                serversVersion = serversVersion,
                                onServersChanged = { serversVersion++ },
                            )
                        }
                    }
                }
            }
        }

        snackText?.let { msg ->
            Box(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .padding(top = 56.dp, start = 20.dp, end = 20.dp)
                    .clip(RoundedCornerShape(999.dp))
                    .background(SungColors.Card)
                    .border(1.dp, SungColors.AccentCyan.copy(alpha = 0.6f), RoundedCornerShape(999.dp))
                    .padding(horizontal = 16.dp, vertical = 9.dp),
            ) {
                Text(msg, color = SungColors.TextHeading, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }

    // Dialogs
    playlistTargetTrack?.let { t ->
        val pls = remember(libVersion) { store.playlists() }
        AlertDialog(
            onDismissRequest = { playlistTargetTrack = null },
            containerColor = SungColors.Card,
            title = { Text("Add to Playlist", color = SungColors.TextHeading) },
            text = {
                Column {
                    if (pls.isEmpty()) Text("No playlists yet — create one in Library.", color = SungColors.TextMuted)
                    pls.forEach { pl ->
                        Row(
                            modifier = Modifier.fillMaxWidth().clickable {
                                store.addTrackToPlaylist(pl.id, t); libVersion++; playlistTargetTrack = null; toast("Added to ${pl.name}")
                            }.padding(vertical = 10.dp),
                        ) { Text(pl.name, color = SungColors.TextHeading, fontSize = 14.sp) }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { playlistTargetTrack = null }) { Text("Close", color = SungColors.AccentCyan) } },
        )
    }

    ratingTargetTrack?.let { t ->
        AlertDialog(
            onDismissRequest = { ratingTargetTrack = null },
            containerColor = SungColors.Card,
            title = { Text("Rate ${t.title}", color = SungColors.TextHeading, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            text = {
                Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                    StarRatingBar(
                        currentRating = ratingsMap[t.videoId],
                        halfStars = store.halfStarsEnabled,
                        onRate = { r -> handleQuickRate(t, r); ratingTargetTrack = null },
                    )
                    Spacer(Modifier.height(8.dp))
                    TextButton(onClick = { store.clearRating(t.videoId); libVersion++; ratingTargetTrack = null }) {
                        Text("Clear Rating", color = SungColors.Error)
                    }
                }
            },
            confirmButton = { TextButton(onClick = { ratingTargetTrack = null }) { Text("Close", color = SungColors.AccentCyan) } },
        )
    }

    if (showCreatePlaylist) {
        var name by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showCreatePlaylist = false },
            containerColor = SungColors.Card,
            title = { Text("New Playlist", color = SungColors.TextHeading) },
            text = { OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Playlist name") }, singleLine = true) },
            confirmButton = { TextButton(onClick = { if (name.isNotBlank()) { store.createPlaylist(name); libVersion++ }; showCreatePlaylist = false }) { Text("Create", color = SungColors.Ok) } },
            dismissButton = { TextButton(onClick = { showCreatePlaylist = false }) { Text("Cancel", color = SungColors.TextMuted) } },
        )
    }

    if (showCreateFolder) {
        var name by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showCreateFolder = false },
            containerColor = SungColors.Card,
            title = { Text("New Playlist Folder", color = SungColors.TextHeading) },
            text = { OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Folder name") }, singleLine = true) },
            confirmButton = { TextButton(onClick = { if (name.isNotBlank()) { store.createFolder(name); libVersion++ }; showCreateFolder = false }) { Text("Create", color = SungColors.Ok) } },
            dismissButton = { TextButton(onClick = { showCreateFolder = false }) { Text("Cancel", color = SungColors.TextMuted) } },
        )
    }

    if (showCreateSmartPlaylist) {
        CreateSmartPlaylistDialog(
            onDismiss = { showCreateSmartPlaylist = false },
            onCreate = { sp -> store.createSmartPlaylist(sp); libVersion++; toast("Created ${sp.name}") },
        )
    }

    if (showAddServer) {
        AddMusicServerDialog(
            onDismiss = { showAddServer = false },
            onSave = { cfg -> store.saveMusicServer(cfg); serversVersion++; toast("Added ${cfg.name}") },
        )
    }
}

@Composable
private fun HomeView(
    shelves: List<Shelf>,
    pinned: List<PinnedItem>,
    loading: Boolean,
    error: String?,
    currentTrackId: String?,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    showInlineStars: Boolean,
    compactRows: Boolean,
    onRefresh: () -> Unit,
    onOpenSettings: () -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onOpenPinned: (PinnedItem) -> Unit,
    onPlayTracks: (List<Track>, Int) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onSaveOffline: (Track) -> Unit,
    onRate: (Track) -> Unit,
    onQuickRate: (Track, Double) -> Unit,
    onShare: (Track) -> Unit,
) {
    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column {
                Text("Sung+", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                Text(
                    "Google Pixel 10 • Android 17",
                    color = SungColors.TextMuted,
                    fontSize = 11.sp,
                )
            }
            Row {
                IconButton(onClick = onRefresh) { Icon(Icons.Rounded.Refresh, "Refresh", tint = SungColors.TextPrimary) }
                IconButton(onClick = onOpenSettings) { Icon(Icons.Rounded.Settings, "Settings", tint = SungColors.TextPrimary) }
            }
        }
        when {
            loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = SungColors.AccentCyan) }
            error != null && shelves.isEmpty() -> EmptyHint("Offline or error: $error")
            else -> LazyColumn(contentPadding = PaddingValues(bottom = 120.dp)) {
                if (pinned.isNotEmpty()) {
                    item { SectionHeader("Pinned") }
                    item {
                        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            items(pinned) { p ->
                                CollectionCard(CollectionItem(p.itemId, p.kind, p.title, p.subtitle, p.artUrl), onClick = { onOpenPinned(p) }, width = 124.dp)
                            }
                        }
                    }
                }
                shelves.forEach { shelf ->
                    item { SectionHeader(shelf.title) }
                    if (shelf.collections.isNotEmpty()) {
                        item {
                            LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                items(shelf.collections) { col -> CollectionCard(col, onClick = { onOpenCollection(col) }) }
                            }
                            Spacer(Modifier.height(6.dp))
                        }
                    }
                    items(shelf.tracks) { track ->
                        TrackRow(
                            track = track,
                            isCurrent = track.videoId == currentTrackId,
                            isLiked = track.videoId in likedIds,
                            onClick = { onPlayTracks(shelf.tracks, shelf.tracks.indexOf(track).coerceAtLeast(0)) },
                            onToggleLike = { onToggleLike(track) },
                            onPlayNext = { onPlayNext(track) },
                            onStartRadio = { onStartRadio(track) },
                            onAddToPlaylist = { onAddToPlaylist(track) },
                            onShare = { onShare(track) },
                            onSaveOffline = { onSaveOffline(track) },
                            onRate = { onRate(track) },
                            onQuickRate = { r -> onQuickRate(track, r) },
                            showInlineStars = showInlineStars,
                            compact = compactRows,
                            rating = ratingsMap[track.videoId],
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SearchView(
    query: String,
    filter: SearchFilter,
    result: SearchResult,
    loading: Boolean,
    history: List<String>,
    currentTrackId: String?,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    showInlineStars: Boolean,
    compactRows: Boolean,
    onQueryChange: (String) -> Unit,
    onFilterChange: (SearchFilter) -> Unit,
    onSearch: (String) -> Unit,
    onClearHistory: () -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onPlayTracks: (List<Track>, Int) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onSaveOffline: (Track) -> Unit,
    onRate: (Track) -> Unit,
    onQuickRate: (Track, Double) -> Unit,
    onShare: (Track) -> Unit,
) {
    Column(modifier = Modifier.fillMaxSize()) {
        Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = query,
                onValueChange = onQueryChange,
                placeholder = { Text("Search songs, albums, artists, podcasts…", color = SungColors.TextMuted) },
                singleLine = true,
                trailingIcon = { IconButton(onClick = { onSearch(query) }) { Icon(Icons.Rounded.Search, "Search", tint = SungColors.AccentCyan) } },
                modifier = Modifier.fillMaxWidth(),
            )
        }
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(SearchFilter.entries) { f ->
                ModePill(f.label, filter == f) { onFilterChange(f); if (query.isNotBlank()) onSearch(query) }
            }
        }
        Spacer(Modifier.height(6.dp))
        when {
            loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = SungColors.AccentCyan) }
            result.tracks.isEmpty() && result.collections.isEmpty() -> LazyColumn(contentPadding = PaddingValues(16.dp)) {
                if (history.isNotEmpty()) {
                    item {
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                            Text("Recent Searches", color = SungColors.TextHeading, fontWeight = FontWeight.Bold)
                            TextButton(onClick = onClearHistory) { Text("Clear", color = SungColors.Error) }
                        }
                    }
                    items(history) { q ->
                        Row(modifier = Modifier.fillMaxWidth().clickable { onQueryChange(q); onSearch(q) }.padding(vertical = 10.dp)) {
                            Icon(Icons.Rounded.History, null, tint = SungColors.TextMuted, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(10.dp))
                            Text(q, color = SungColors.TextPrimary, fontSize = 14.sp)
                        }
                    }
                } else {
                    item { EmptyHint("Search YouTube Music directly — no account required.") }
                }
            }
            else -> LazyColumn(contentPadding = PaddingValues(bottom = 120.dp)) {
                if (result.collections.isNotEmpty()) {
                    item {
                        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp, vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            items(result.collections) { col -> CollectionCard(col, onClick = { onOpenCollection(col) }, width = 132.dp) }
                        }
                    }
                }
                items(result.tracks) { track ->
                    TrackRow(
                        track = track,
                        isCurrent = track.videoId == currentTrackId,
                        isLiked = track.videoId in likedIds,
                        onClick = { onPlayTracks(result.tracks, result.tracks.indexOf(track).coerceAtLeast(0)) },
                        onToggleLike = { onToggleLike(track) },
                        onPlayNext = { onPlayNext(track) },
                        onStartRadio = { onStartRadio(track) },
                        onAddToPlaylist = { onAddToPlaylist(track) },
                        onShare = { onShare(track) },
                        onSaveOffline = { onSaveOffline(track) },
                        onRate = { onRate(track) },
                        onQuickRate = { r -> onQuickRate(track, r) },
                        showInlineStars = showInlineStars,
                        compact = compactRows,
                        rating = ratingsMap[track.videoId],
                    )
                }
            }
        }
    }
}

@Composable
private fun LibraryView(
    store: SungLibraryStore,
    libVersion: Int,
    serversVersion: Int,
    onOpenLiked: () -> Unit,
    onOpenRecent: () -> Unit,
    onOpenStats: () -> Unit,
    onOpenLocalFiles: () -> Unit,
    onOpenSessions: () -> Unit,
    onOpenBlocked: () -> Unit,
    onOpenFollowing: () -> Unit,
    onOpenPlaylist: (LocalPlaylist) -> Unit,
    onOpenSmart: (SmartPlaylist) -> Unit,
    onOpenRatingTier: (RatingTierPlaylist) -> Unit,
    onOpenServer: (MusicServerConfig) -> Unit,
    onWeightedMix: () -> Unit,
    onCreatePlaylist: () -> Unit,
    onCreateSmart: () -> Unit,
    onCreateFolder: () -> Unit,
    onAddServer: () -> Unit,
    onOpenSettings: () -> Unit,
    onChanged: () -> Unit,
) {
    val playlists = remember(libVersion) { store.playlists() }
    val smartPlaylists = remember(libVersion) { store.smartPlaylists() }
    val folders = remember(libVersion) { store.folders() }
    val ratingTiers = remember(libVersion) { store.ratingFolderPlaylists() }
    val servers = remember(serversVersion) { store.musicServers() }
    val likedCount = remember(libVersion) { store.likedIds().size }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(bottom = 120.dp),
    ) {
        item {
            Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("Library", color = SungColors.TextHeading, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                IconButton(onClick = onOpenSettings) { Icon(Icons.Rounded.Settings, "Settings", tint = SungColors.TextPrimary) }
            }
        }
        item {
            Column(modifier = Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    QuickTile("Liked", "$likedCount songs", Icons.Rounded.Favorite, SungColors.Error, Modifier.weight(1f), onOpenLiked)
                    QuickTile("Recent", "History", Icons.Rounded.History, SungColors.AccentCyan, Modifier.weight(1f), onOpenRecent)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    QuickTile("Local Files", "On Pixel 10", Icons.Rounded.Folder, SungColors.Ok, Modifier.weight(1f), onOpenLocalFiles)
                    QuickTile("Statistics", "Insights", Icons.Rounded.BarChart, SungColors.Accent, Modifier.weight(1f), onOpenStats)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    QuickTile("Sessions", "Saved queues", Icons.Rounded.Bookmarks, SungColors.Warn, Modifier.weight(1f), onOpenSessions)
                    QuickTile("Following", "Artists", Icons.Rounded.PersonAdd, SungColors.AccentCyan, Modifier.weight(1f), onOpenFollowing)
                }
            }
        }

        // Rating Folder (spicetify-star-ratings)
        item {
            Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("Rating Folder", color = SungColors.TextHeading, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                Button(onClick = onWeightedMix, colors = ButtonDefaults.buttonColors(containerColor = SungColors.Warn, contentColor = Color(0xFF0B0D14))) {
                    Icon(Icons.Rounded.Shuffle, null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("Weighted Mix", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
            }
            LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                items(ratingTiers) { tier ->
                    Column(modifier = Modifier.width(86.dp).clickable { onOpenRatingTier(tier) }, horizontalAlignment = Alignment.CenterHorizontally) {
                        RatingCoverImage(tier.rating, modifier = Modifier.size(86.dp))
                        Text("${tier.label}★", color = SungColors.TextHeading, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                        Text("${tier.tracks.size}", color = SungColors.TextMuted, fontSize = 10.sp)
                    }
                }
            }
        }

        // Smart Playlists
        item {
            Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("Smart Playlists", color = SungColors.TextHeading, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onCreateSmart) { Text("+ Rule", color = SungColors.AccentCyan) }
            }
        }
        items(smartPlaylists) { sp ->
            val count = remember(libVersion, sp) { store.evaluateSmartPlaylist(sp).size }
            Row(modifier = Modifier.fillMaxWidth().clickable { onOpenSmart(sp) }.padding(horizontal = 16.dp, vertical = 9.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Rounded.AutoAwesome, null, tint = SungColors.AccentCyan)
                Spacer(Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(sp.name, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                    Text("$count matching tracks • ${sp.sortBy.label}", color = SungColors.TextMuted, fontSize = 11.sp)
                }
                IconButton(onClick = { store.deleteSmartPlaylist(sp.id); onChanged() }) {
                    Icon(Icons.Rounded.Delete, null, tint = SungColors.Error, modifier = Modifier.size(18.dp))
                }
            }
        }

        // Music Servers
        item {
            Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("Music Servers", color = SungColors.TextHeading, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onAddServer) { Text("+ Server", color = SungColors.AccentCyan) }
            }
        }
        items(servers) { srv ->
            Row(modifier = Modifier.fillMaxWidth().clickable { onOpenServer(srv) }.padding(horizontal = 16.dp, vertical = 9.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Rounded.Dns, null, tint = SungColors.Accent)
                Spacer(Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(srv.name, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                    Text(srv.type.label, color = SungColors.TextMuted, fontSize = 11.sp)
                }
            }
        }

        // Custom Playlists & Folders
        item {
            Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("Playlists & Folders", color = SungColors.TextHeading, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                Row {
                    TextButton(onClick = onCreateFolder) { Text("+ Folder", color = SungColors.TextMuted, fontSize = 12.sp) }
                    TextButton(onClick = onCreatePlaylist) { Text("+ Playlist", color = SungColors.AccentCyan, fontSize = 12.sp) }
                }
            }
        }
        items(folders) { f ->
            Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Rounded.FolderOpen, null, tint = SungColors.Warn, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(10.dp))
                Text("${f.name} (${f.playlistCount})", color = SungColors.TextPrimary, fontSize = 13.sp, modifier = Modifier.weight(1f))
                IconButton(onClick = { store.deleteFolder(f.id); onChanged() }, modifier = Modifier.size(28.dp)) {
                    Icon(Icons.Rounded.Close, null, tint = SungColors.TextMuted, modifier = Modifier.size(16.dp))
                }
            }
        }
        items(playlists) { pl ->
            Row(modifier = Modifier.fillMaxWidth().clickable { onOpenPlaylist(pl) }.padding(horizontal = 16.dp, vertical = 9.dp), verticalAlignment = Alignment.CenterVertically) {
                ArtImage(url = pl.artUrl, modifier = Modifier.size(46.dp), cornerRadius = 8.dp)
                Spacer(Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f)) {
                    Text(pl.name, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                    Text("${pl.trackCount} songs", color = SungColors.TextMuted, fontSize = 11.sp)
                }
                IconButton(onClick = { store.deletePlaylist(pl.id); onChanged() }) {
                    Icon(Icons.Rounded.Delete, null, tint = SungColors.Error, modifier = Modifier.size(18.dp))
                }
            }
        }
        item {
            TextButton(onClick = onOpenBlocked, modifier = Modifier.padding(horizontal = 12.dp)) {
                Icon(Icons.Rounded.Block, null, tint = SungColors.TextMuted, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text("Manage \"Not for me\" blocked songs", color = SungColors.TextMuted, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun QuickTile(title: String, sub: String, icon: androidx.compose.ui.graphics.vector.ImageVector, tint: Color, modifier: Modifier, onClick: () -> Unit) {
    Row(
        modifier = modifier.clip(RoundedCornerShape(12.dp)).background(SungColors.Card).border(1.dp, SungColors.CardBorder, RoundedCornerShape(12.dp)).clickable(onClick = onClick).padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = tint, modifier = Modifier.size(22.dp))
        Spacer(Modifier.width(10.dp))
        Column {
            Text(title, color = SungColors.TextHeading, fontSize = 13.sp, fontWeight = FontWeight.Bold)
            Text(sub, color = SungColors.TextMuted, fontSize = 10.sp)
        }
    }
}

@Composable
private fun DetailHost(
    detail: DetailScreen,
    store: SungLibraryStore,
    currentTrackId: String?,
    likedIds: Set<String>,
    ratingsMap: Map<String, Double>,
    showInlineStars: Boolean,
    compactRows: Boolean,
    onBack: () -> Unit,
    onOpenCollection: (CollectionItem) -> Unit,
    onPlayTracks: (List<Track>, Int) -> Unit,
    onToggleLike: (Track) -> Unit,
    onPlayNext: (Track) -> Unit,
    onStartRadio: (Track) -> Unit,
    onAddToPlaylist: (Track) -> Unit,
    onSaveOffline: (Track) -> Unit,
    onToggleBlock: (Track) -> Unit,
    onRate: (Track) -> Unit,
    onQuickRate: (Track, Double) -> Unit,
    onShare: (Track) -> Unit,
    onChanged: () -> Unit,
) {
    val context = LocalContext.current
    var tracks by remember(detail) { mutableStateOf<List<Track>>(emptyList()) }
    var subCols by remember(detail) { mutableStateOf<List<CollectionItem>>(emptyList()) }
    var title by remember(detail) { mutableStateOf("") }
    var loading by remember(detail) { mutableStateOf(false) }

    LaunchedEffect(detail) {
        when (detail) {
            is DetailScreen.Remote -> {
                title = detail.item.title
                loading = true
                val srv = detail.item.serverId?.let { sid -> store.musicServers().firstOrNull { it.id == sid } }
                val res = runCatching {
                    when {
                        srv != null && detail.item.kind == CollectionKind.SERVER_ALBUM -> MusicServerClient.albumDetail(srv, detail.item.id)
                        srv != null && detail.item.kind == CollectionKind.SERVER_PLAYLIST -> MusicServerClient.playlistDetail(srv, detail.item.id)
                        detail.item.kind == CollectionKind.ALBUM -> SungCatalog.album(detail.item.id)
                        detail.item.kind == CollectionKind.ARTIST -> SungCatalog.artist(detail.item.id)
                        else -> SungCatalog.playlist(detail.item.id)
                    }
                }.getOrNull()
                tracks = res?.tracks.orEmpty(); subCols = res?.subCollections.orEmpty(); loading = false
            }
            is DetailScreen.Mood -> {
                title = detail.tile.title; loading = true
                val res = runCatching { SungCatalog.moodDetail(detail.tile) }.getOrNull()
                tracks = res?.tracks.orEmpty(); subCols = res?.subCollections.orEmpty(); loading = false
            }
            is DetailScreen.Local -> { title = detail.playlist.name; tracks = store.playlistTracks(detail.playlist.id) }
            is DetailScreen.Smart -> { title = detail.smart.name; tracks = store.evaluateSmartPlaylist(detail.smart) }
            is DetailScreen.RatingTier -> { title = "${detail.tier.label}★ Songs"; tracks = detail.tier.tracks }
            is DetailScreen.Server -> {
                title = detail.cfg.name; loading = true
                val albums = runCatching { MusicServerClient.browseAlbums(detail.cfg) }.getOrDefault(emptyList())
                val pls = runCatching { MusicServerClient.browsePlaylists(detail.cfg) }.getOrDefault(emptyList())
                subCols = albums + pls; loading = false
            }
            DetailScreen.Liked -> { title = "Liked Songs"; tracks = store.likedTracks() }
            DetailScreen.Recent -> { title = "Recently Played"; tracks = store.recentTracks(60) }
            DetailScreen.Stats -> title = "Statistics"
            DetailScreen.LocalFiles -> { title = "Local Audio Files"; loading = true; tracks = LocalMediaScanner.scanAudio(context); loading = false }
            DetailScreen.Sessions -> title = "Saved Queue Sessions"
            DetailScreen.Blocked -> { title = "Not for me"; tracks = store.blockedTracks() }
            DetailScreen.Following -> { title = "Following"; subCols = store.followedItems() }
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back", tint = SungColors.TextHeading) }
            Text(title, color = SungColors.TextHeading, fontSize = 18.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (detail is DetailScreen.Remote) {
                val pinned = store.isPinned(detail.item.id)
                IconButton(onClick = { store.togglePin(detail.item); onChanged() }) {
                    Icon(Icons.Rounded.PushPin, "Pin", tint = if (pinned) SungColors.Warn else SungColors.TextMuted)
                }
                if (detail.item.kind in listOf(CollectionKind.ARTIST, CollectionKind.PODCAST)) {
                    val fol = store.isFollowed(detail.item.id)
                    IconButton(onClick = { store.toggleFollow(detail.item); onChanged() }) {
                        Icon(Icons.Rounded.PersonAdd, "Follow", tint = if (fol) SungColors.Ok else SungColors.TextMuted)
                    }
                }
            }
            if (tracks.isNotEmpty()) {
                IconButton(onClick = { onPlayTracks(tracks, 0) }) { Icon(Icons.Rounded.PlayArrow, "Play All", tint = SungColors.AccentCyan) }
            }
        }
        when {
            detail is DetailScreen.Stats -> LazyColumn(contentPadding = PaddingValues(bottom = 120.dp)) { item { StatsSection(store) } }
            detail is DetailScreen.Sessions -> {
                val sessions = remember { store.savedSessions() }
                LazyColumn(contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 120.dp)) {
                    if (sessions.isEmpty()) item { EmptyHint("Save your current queue from Now Playing → Queue → Save.") }
                    items(sessions) { s ->
                        Row(modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(s.name, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                                Text("${s.trackCount} tracks", color = SungColors.TextMuted, fontSize = 11.sp)
                            }
                            Button(onClick = {
                                val (st, idx) = store.loadSessionTracks(s.id)
                                if (st.isNotEmpty()) onPlayTracks(st, idx.coerceIn(0, st.lastIndex))
                            }) { Text("Load") }
                            IconButton(onClick = { store.deleteSession(s.id); onChanged() }) {
                                Icon(Icons.Rounded.Delete, null, tint = SungColors.Error)
                            }
                        }
                    }
                }
            }
            loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = SungColors.AccentCyan) }
            else -> LazyColumn(contentPadding = PaddingValues(bottom = 120.dp)) {
                if (subCols.isNotEmpty()) {
                    item {
                        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            items(subCols) { col -> CollectionCard(col, onClick = { onOpenCollection(col) }) }
                        }
                    }
                }
                if (tracks.isEmpty() && subCols.isEmpty()) item { EmptyHint("Nothing here yet.") }
                items(tracks) { track ->
                    TrackRow(
                        track = track,
                        isCurrent = track.videoId == currentTrackId,
                        isLiked = track.videoId in likedIds,
                        onClick = { onPlayTracks(tracks, tracks.indexOf(track).coerceAtLeast(0)) },
                        onToggleLike = { onToggleLike(track) },
                        onPlayNext = { onPlayNext(track) },
                        onStartRadio = { onStartRadio(track) },
                        onAddToPlaylist = { onAddToPlaylist(track) },
                        onShare = { onShare(track) },
                        onSaveOffline = { onSaveOffline(track) },
                        onToggleBlock = { onToggleBlock(track) },
                        onRemoveFromPlaylist = if (detail is DetailScreen.Local) ({
                            store.removeTrackFromPlaylist(detail.playlist.id, track.videoId)
                            tracks = store.playlistTracks(detail.playlist.id)
                            onChanged()
                        }) else null,
                        onRate = { onRate(track) },
                        onQuickRate = { r -> onQuickRate(track, r) },
                        showInlineStars = showInlineStars,
                        compact = compactRows,
                        rating = ratingsMap[track.videoId],
                    )
                }
            }
        }
    }
}
