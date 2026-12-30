package com.sung.player.plus.playback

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
import com.sung.player.plus.MainActivity
import com.sung.player.plus.catalog.SungCatalog
import com.sung.player.plus.catalog.SungPlayerResolver
import com.sung.player.plus.discord.DiscordRpcManager
import com.sung.player.plus.model.DiscordSettings
import com.sung.player.plus.model.PlaybackSnapshot
import com.sung.player.plus.model.RepeatMode
import com.sung.player.plus.model.SleepTimerOption
import com.sung.player.plus.model.Track
import com.sung.player.plus.store.SungLibraryStore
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
 * Background Media3 playback engine for Sung+ Android.
 * Features direct VISIONOS + ANDROID_VR fallback audio resolution, radio queue continuation,
 * loudness normalization, sleep timer, queue management, and dual-mode Discord Rich Presence.
 */
class SungPlaybackService : MediaSessionService() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var player: ExoPlayer
    private var mediaSession: MediaSession? = null
    private lateinit var store: SungLibraryStore
    private lateinit var discordRpc: DiscordRpcManager

    private var queue: MutableList<Track> = mutableListOf()
    private var currentIndex: Int = -1
    private var shuffle: Boolean = false
    private var repeatMode: RepeatMode = RepeatMode.OFF
    private var resolveJob: Job? = null
    private var tickerJob: Job? = null
    private var radioJob: Job? = null
    private var sleepOption: SleepTimerOption = SleepTimerOption.OFF
    private var sleepDeadlineMs: Long = 0L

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
        discordRpc = DiscordRpcManager(store.discordSettings)

        scope.launch {
            discordRpc.status.collect { ds ->
                _state.value = _state.value.copy(discordStatus = ds)
            }
        }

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
                publishSnapshot(forceDiscord = true)
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                if (playbackState == Player.STATE_ENDED) {
                    onTrackEnded()
                } else {
                    publishSnapshot(forceDiscord = playbackState == Player.STATE_READY)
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
                val now = System.currentTimeMillis()
                var sleepRemaining: Long? = null
                if (sleepOption != SleepTimerOption.OFF && sleepOption != SleepTimerOption.END_OF_TRACK && sleepDeadlineMs > 0L) {
                    val left = sleepDeadlineMs - now
                    if (left <= 0L) {
                        player.pause()
                        sleepOption = SleepTimerOption.OFF
                        sleepDeadlineMs = 0L
                        publishSnapshot(forceDiscord = true)
                    } else {
                        sleepRemaining = left
                    }
                }

                val snap = _state.value
                if (snap.current != null) {
                    val pos = player.currentPosition.coerceAtLeast(0L)
                    val dur = player.duration.takeIf { it > 0 } ?: (snap.current.durationSec?.times(1000L) ?: 0L)
                    _state.value = snap.copy(
                        positionMs = pos,
                        durationMs = dur,
                        isPlaying = player.isPlaying,
                        isBuffering = player.playbackState == Player.STATE_BUFFERING,
                        sleepTimerOption = sleepOption,
                        sleepRemainingMs = sleepRemaining,
                    )
                    if (player.isPlaying) {
                        discordRpc.updatePlayback(snap.current, true, pos, dur)
                    }
                }
                delay(500L)
            }
        }
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = mediaSession

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_TOGGLE -> togglePlayPause()
            ACTION_NEXT -> skipNext()
            ACTION_PREV -> skipPrev()
        }
        return super.onStartCommand(intent, flags, startId)
    }

    override fun onDestroy() {
        instance = null
        discordRpc.clearAll()
        discordRpc.release()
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

    fun removeFromQueue(index: Int) {
        if (index !in queue.indices) return
        if (index == currentIndex) {
            queue.removeAt(index)
            if (queue.isEmpty()) {
                currentIndex = -1
                player.stop()
                player.clearMediaItems()
                discordRpc.clearAll()
                publishSnapshot()
            } else {
                currentIndex = currentIndex.coerceAtMost(queue.lastIndex)
                loadCurrent()
            }
        } else {
            queue.removeAt(index)
            if (index < currentIndex) currentIndex--
            publishSnapshot()
        }
    }

    fun clearQueueExceptCurrent() {
        val current = queue.getOrNull(currentIndex) ?: return
        queue = mutableListOf(current)
        currentIndex = 0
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
        publishSnapshot(forceDiscord = true)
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
                appendRadioFor(seed, playWhenLoaded = true)
            }
            return
        }
        loadCurrent()
    }

    fun skipPrev() {
        if (player.currentPosition > 4000L) {
            player.seekTo(0L)
            publishSnapshot(forceDiscord = true)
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
        val clamped = positionMs.coerceAtLeast(0L)
        player.seekTo(clamped)
        _state.value = _state.value.copy(positionMs = clamped)
        val cur = queue.getOrNull(currentIndex)
        val dur = player.duration.takeIf { it > 0 } ?: (cur?.durationSec?.times(1000L) ?: 0L)
        discordRpc.updatePlayback(cur, player.isPlaying, clamped, dur, force = true)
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

    fun setSleepTimer(option: SleepTimerOption) {
        sleepOption = option
        sleepDeadlineMs = when (val mins = option.minutes) {
            null, -1 -> 0L
            else -> System.currentTimeMillis() + mins * 60_000L
        }
        publishSnapshot()
    }

    fun applyDiscordSettings(newSettings: DiscordSettings) {
        store.discordSettings = newSettings
        discordRpc.updateSettings(newSettings)
        val cur = queue.getOrNull(currentIndex)
        val pos = player.currentPosition.coerceAtLeast(0L)
        val dur = player.duration.takeIf { it > 0 } ?: (cur?.durationSec?.times(1000L) ?: 0L)
        discordRpc.updatePlayback(cur, player.isPlaying, pos, dur, force = true)
    }

    fun sendDiscordTest() = discordRpc.sendTest()

    fun clearDiscordPresence() = discordRpc.clearAll()

    private fun onTrackEnded() {
        if (sleepOption == SleepTimerOption.END_OF_TRACK) {
            sleepOption = SleepTimerOption.OFF
            sleepDeadlineMs = 0L
            player.pause()
            publishSnapshot(forceDiscord = true)
            return
        }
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
                    publishSnapshot(forceDiscord = true)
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
            sleepTimerOption = sleepOption,
        )

        resolveJob = scope.launch {
            try {
                val stream = SungPlayerResolver.resolve(track.videoId, saver = store.audioSaver)
                httpFactory.setDefaultRequestProperties(stream.headers)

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

                val durMs = (stream.durationSec ?: track.durationSec ?: 0L) * 1000L
                store.recordPlay(track.copy(durationSec = track.durationSec ?: stream.durationSec))

                _state.value = _state.value.copy(
                    streamInfo = stream,
                    durationMs = durMs,
                    error = null,
                )
                discordRpc.updatePlayback(track, true, 0L, durMs, force = true)
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    isBuffering = false,
                    error = e.message ?: "Could not load stream",
                )
            }
        }
    }

    private fun publishSnapshot(forceDiscord: Boolean = false) {
        val current = queue.getOrNull(currentIndex)
        val pos = player.currentPosition.coerceAtLeast(0L)
        val dur = player.duration.takeIf { it > 0 } ?: (current?.durationSec?.times(1000L) ?: 0L)
        val rem = if (sleepOption != SleepTimerOption.OFF && sleepOption != SleepTimerOption.END_OF_TRACK && sleepDeadlineMs > 0L) {
            (sleepDeadlineMs - System.currentTimeMillis()).coerceAtLeast(0L)
        } else null

        _state.value = _state.value.copy(
            current = current,
            queue = queue.toList(),
            currentIndex = currentIndex,
            isPlaying = player.isPlaying,
            isBuffering = player.playbackState == Player.STATE_BUFFERING,
            positionMs = pos,
            durationMs = dur,
            shuffle = shuffle,
            repeatMode = repeatMode,
            sleepTimerOption = sleepOption,
            sleepRemainingMs = rem,
        )
        if (forceDiscord) {
            discordRpc.updatePlayback(current, player.isPlaying, pos, dur, force = true)
        }
    }

    companion object {
        const val ACTION_TOGGLE = "com.sung.player.plus.action.TOGGLE"
        const val ACTION_NEXT = "com.sung.player.plus.action.NEXT"
        const val ACTION_PREV = "com.sung.player.plus.action.PREV"

        private val _state = MutableStateFlow(PlaybackSnapshot())
        val state: StateFlow<PlaybackSnapshot> = _state.asStateFlow()

        @Volatile
        var instance: SungPlaybackService? = null
            private set
    }
}
