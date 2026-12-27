package com.sung.player.playback

import android.app.PendingIntent
import android.content.Intent
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.sung.player.MainActivity
import com.sung.player.catalog.SungCatalog
import com.sung.player.catalog.SungPlayerResolver
import com.sung.player.model.PlaybackSnapshot
import com.sung.player.model.RepeatMode
import com.sung.player.model.Track
import com.sung.player.store.SungLibraryStore
import com.sung.player.sync.WatchSyncBridge
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit
import kotlin.math.pow

/**
 * Background Media3 playback engine for Sung Android.
 * Handles direct VISIONOS audio stream resolution, queue/radio continuation,
 * loudness normalization, notification/headset controls, and live Watch sync.
 */
class SungPlaybackService : MediaSessionService() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var player: ExoPlayer
    private var mediaSession: MediaSession? = null
    private lateinit var store: SungLibraryStore
    private lateinit var watchSync: WatchSyncBridge

    private var queue: MutableList<Track> = mutableListOf()
    private var currentIndex: Int = -1
    private var shuffle: Boolean = false
    private var repeatMode: RepeatMode = RepeatMode.OFF
    private var resolveJob: Job? = null
    private var tickerJob: Job? = null
    private var radioJob: Job? = null
    private var lastSyncMs = 0L

    private val httpFactory: OkHttpDataSource.Factory by lazy {
        val ok = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .followRedirects(true)
            .build()
        OkHttpDataSource.Factory(ok).setUserAgent(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
        )
    }

    override fun onCreate() {
        super.onCreate()
        instance = this
        store = SungLibraryStore(applicationContext)
        watchSync = WatchSyncBridge(applicationContext)

        val audioAttrs = AudioAttributes.Builder()
            .setUsage(C.USAGE_MEDIA)
            .setContentType(C.AUDIO_CONTENT_TYPE_MUSIC)
            .build()

        player = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(httpFactory))
            .setAudioAttributes(audioAttrs, true)
            .setHandleAudioBecomingNoisy(true)
            .build()

        player.addListener(object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                publishSnapshot(forceWatch = true)
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                if (playbackState == Player.STATE_ENDED) {
                    onTrackEnded()
                } else {
                    publishSnapshot(forceWatch = playbackState == Player.STATE_READY)
                }
            }

            override fun onPlayerError(error: PlaybackException) {
                _state.value = _state.value.copy(
                    isBuffering = false,
                    error = error.message ?: "Playback failed",
                )
            }
        })

        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        mediaSession = MediaSession.Builder(this, player)
            .setSessionActivity(openApp)
            .build()

        tickerJob = scope.launch {
            while (isActive) {
                val snap = _state.value
                if (snap.current != null) {
                    val pos = player.currentPosition.coerceAtLeast(0L)
                    val dur = player.duration.takeIf { it > 0 } ?: (snap.current.durationSec?.times(1000L) ?: 0L)
                    _state.value = snap.copy(
                        positionMs = pos,
                        durationMs = dur,
                        isPlaying = player.isPlaying,
                        isBuffering = player.playbackState == Player.STATE_BUFFERING,
                    )
                    if (player.isPlaying && System.currentTimeMillis() - lastSyncMs > 4000L) {
                        syncToWatch()
                    }
                }
                delay(500L)
            }
        }

        scope.launch {
            val nodes = watchSync.connectedNodeCount()
            _state.value = _state.value.copy(watchNodeCount = nodes)
        }
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = mediaSession

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_TOGGLE -> togglePlayPause()
            ACTION_NEXT -> skipNext()
            ACTION_PREV -> skipPrev()
            ACTION_FORCE_SYNC -> syncToWatch(forceCheckNodes = true)
        }
        return super.onStartCommand(intent, flags, startId)
    }

    override fun onDestroy() {
        instance = null
        tickerJob?.cancel()
        resolveJob?.cancel()
        radioJob?.cancel()
        scope.cancel()
        mediaSession?.release()
        mediaSession = null
        player.release()
        super.onDestroy()
    }

    fun playTracks(tracks: List<Track>, startIndex: Int = 0, autoExtendRadio: Boolean = true) {
        if (tracks.isEmpty()) return
        queue = tracks.toMutableList()
        currentIndex = startIndex.coerceIn(0, queue.lastIndex)
        loadCurrent()
        if (autoExtendRadio && tracks.size == 1 && store.autoRadio) {
            appendRadioFor(tracks[currentIndex])
        }
    }

    fun enqueueNext(track: Track) {
        if (queue.isEmpty()) {
            playTracks(listOf(track), 0)
            return
        }
        val insertAt = (currentIndex + 1).coerceAtMost(queue.size)
        queue.add(insertAt, track)
        publishSnapshot()
    }

    fun startRadio(track: Track) {
        queue = mutableListOf(track)
        currentIndex = 0
        loadCurrent()
        appendRadioFor(track)
    }

    fun jumpToIndex(index: Int) {
        if (index in queue.indices) {
            currentIndex = index
            loadCurrent()
        }
    }

    fun togglePlayPause() {
        if (_state.value.current == null && queue.isNotEmpty()) {
            loadCurrent()
            return
        }
        if (player.isPlaying) player.pause() else player.play()
        publishSnapshot(forceWatch = true)
    }

    fun skipNext() {
        if (queue.isEmpty()) return
        currentIndex = if (shuffle && queue.size > 1) {
            (queue.indices.filter { it != currentIndex }).random()
        } else if (currentIndex + 1 < queue.size) {
            currentIndex + 1
        } else if (repeatMode == RepeatMode.ALL) {
            0
        } else {
            val seed = queue.getOrNull(currentIndex)
            if (store.autoRadio && seed != null) {
                appendRadioFor(seed)
            }
            return
        }
        loadCurrent()
    }

    fun skipPrev() {
        if (player.currentPosition > 4000L) {
            player.seekTo(0L)
            publishSnapshot(forceWatch = true)
            return
        }
        if (currentIndex > 0) {
            currentIndex--
            loadCurrent()
        } else {
            player.seekTo(0L)
        }
    }

    fun seekTo(positionMs: Long) {
        player.seekTo(positionMs.coerceAtLeast(0L))
        _state.value = _state.value.copy(positionMs = positionMs.coerceAtLeast(0L))
        syncToWatch()
    }

    fun toggleShuffle() {
        shuffle = !shuffle
        publishSnapshot()
    }

    fun cycleRepeat() {
        repeatMode = when (repeatMode) {
            RepeatMode.OFF -> RepeatMode.ALL
            RepeatMode.ALL -> RepeatMode.ONE
            RepeatMode.ONE -> RepeatMode.OFF
        }
        publishSnapshot()
    }

    fun triggerWatchSync() = syncToWatch(forceCheckNodes = true)

    private fun onTrackEnded() {
        when (repeatMode) {
            RepeatMode.ONE -> {
                player.seekTo(0L)
                player.play()
            }
            RepeatMode.ALL -> skipNext()
            RepeatMode.OFF -> {
                if (currentIndex + 1 < queue.size) {
                    currentIndex++
                    loadCurrent()
                } else if (store.autoRadio && queue.isNotEmpty()) {
                    appendRadioFor(queue[currentIndex], playWhenLoaded = true)
                } else {
                    publishSnapshot(forceWatch = true)
                }
            }
        }
    }

    private fun appendRadioFor(seed: Track, playWhenLoaded: Boolean = false) {
        radioJob?.cancel()
        radioJob = scope.launch {
            runCatching { SungCatalog.watchQueue(seed.videoId) }.getOrNull()?.let { fetched ->
                val existing = queue.map { it.videoId }.toSet()
                val fresh = fetched.filter { it.videoId !in existing }
                if (fresh.isNotEmpty()) {
                    queue.addAll(fresh)
                    if (playWhenLoaded && currentIndex + 1 < queue.size) {
                        currentIndex++
                        loadCurrent()
                    } else {
                        publishSnapshot()
                    }
                }
            }
        }
    }

    private fun loadCurrent() {
        val track = queue.getOrNull(currentIndex) ?: return
        resolveJob?.cancel()
        _state.value = _state.value.copy(
            current = track,
            queue = queue.toList(),
            currentIndex = currentIndex,
            isBuffering = true,
            isPlaying = false,
            positionMs = 0L,
            durationMs = (track.durationSec ?: 0L) * 1000L,
            error = null,
            streamInfo = null,
            shuffle = shuffle,
            repeatMode = repeatMode,
        )
        syncToWatch()

        resolveJob = scope.launch {
            try {
                val stream = SungPlayerResolver.resolve(track.videoId, saver = store.audioSaver)
                httpFactory.setDefaultRequestProperties(stream.headers)

                // Sung-style loudness normalization: attenuate tracks louder than -14 LUFS.
                val volume = if (store.loudnessNormalize && stream.loudnessLufs != null) {
                    val deltaDb = (-14.0f - stream.loudnessLufs).coerceIn(-12.0f, 0.0f)
                    10.0.pow(deltaDb / 20.0).toFloat().coerceIn(0.15f, 1.0f)
                } else {
                    1.0f
                }
                player.volume = volume

                val meta = MediaMetadata.Builder()
                    .setTitle(track.title)
                    .setArtist(track.artist)
                    .setAlbumTitle(track.album)
                    .apply {
                        track.artUrl?.let { setArtworkUri(android.net.Uri.parse(it)) }
                    }
                    .build()

                val mediaItem = MediaItem.Builder()
                    .setMediaId(track.videoId)
                    .setUri(stream.url)
                    .setMediaMetadata(meta)
                    .build()

                player.setMediaItem(mediaItem)
                player.prepare()
                player.play()

                store.recordPlay(track.copy(durationSec = track.durationSec ?: stream.durationSec))

                _state.value = _state.value.copy(
                    streamInfo = stream,
                    durationMs = (stream.durationSec ?: track.durationSec ?: 0L) * 1000L,
                    error = null,
                )
                syncToWatch(forceCheckNodes = true)
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    isBuffering = false,
                    error = e.message ?: "Could not load stream",
                )
            }
        }
    }

    private fun publishSnapshot(forceWatch: Boolean = false) {
        val current = queue.getOrNull(currentIndex)
        _state.value = _state.value.copy(
            current = current,
            queue = queue.toList(),
            currentIndex = currentIndex,
            isPlaying = player.isPlaying,
            isBuffering = player.playbackState == Player.STATE_BUFFERING,
            positionMs = player.currentPosition.coerceAtLeast(0L),
            durationMs = player.duration.takeIf { it > 0 } ?: (current?.durationSec?.times(1000L) ?: 0L),
            shuffle = shuffle,
            repeatMode = repeatMode,
        )
        if (forceWatch) syncToWatch()
    }

    private fun syncToWatch(forceCheckNodes: Boolean = false) {
        lastSyncMs = System.currentTimeMillis()
        val snap = _state.value
        scope.launch {
            val nodes = if (forceCheckNodes || snap.watchNodeCount == 0) {
                watchSync.connectedNodeCount()
            } else {
                snap.watchNodeCount
            }
            val ok = watchSync.push(snap)
            _state.value = _state.value.copy(watchSynced = ok, watchNodeCount = nodes)
        }
    }

    companion object {
        const val ACTION_TOGGLE = "com.sung.player.action.TOGGLE"
        const val ACTION_NEXT = "com.sung.player.action.NEXT"
        const val ACTION_PREV = "com.sung.player.action.PREV"
        const val ACTION_FORCE_SYNC = "com.sung.player.action.FORCE_SYNC"

        private val _state = MutableStateFlow(PlaybackSnapshot())
        val state: StateFlow<PlaybackSnapshot> = _state.asStateFlow()

        @Volatile
        var instance: SungPlaybackService? = null
            private set
    }
}
