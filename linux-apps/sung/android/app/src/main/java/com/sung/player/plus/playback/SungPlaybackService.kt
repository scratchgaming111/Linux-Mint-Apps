package com.sung.player.plus.playback

import android.app.PendingIntent
import android.content.Intent
import android.net.Uri
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.PlaybackParameters
import androidx.media3.common.Player
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.sung.player.plus.MainActivity
import com.sung.player.plus.audio.AudioEffectsEngine
import com.sung.player.plus.audio.OfflineCacheManager
import com.sung.player.plus.catalog.SungCatalog
import com.sung.player.plus.catalog.SungPlayerResolver
import com.sung.player.plus.model.*
import com.sung.player.plus.store.SungLibraryStore
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import okhttp3.OkHttpClient
import java.util.Calendar
import java.util.concurrent.TimeUnit
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.pow
import kotlin.math.sin
import kotlin.random.Random

/**
 * Upgraded Media3 background playback service for Sung+ Pixel 10 (Android 17).
 * Supports YouTube Music, Local files, Offline cache, Subsonic/Navidrome, Jellyfin,
 * real EQ/Bass/Virtualizer/LoudnessEnhancer, Speed/Pitch, Crossfade, Stop-at-time-of-day,
 * Not-for-me filtering, Queue reordering, and Save/Restore Sessions.
 */
class SungPlaybackService : MediaSessionService() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var player: ExoPlayer
    private var mediaSession: MediaSession? = null
    private lateinit var store: SungLibraryStore
    private val fxEngine = AudioEffectsEngine()

    private var queue: MutableList<Track> = mutableListOf()
    private var currentIndex: Int = -1
    private var shuffle: Boolean = false
    private var repeatMode: RepeatMode = RepeatMode.OFF
    private var resolveJob: Job? = null
    private var tickerJob: Job? = null
    private var radioJob: Job? = null
    private var fadeJob: Job? = null
    private var sleepOption: SleepTimerOption = SleepTimerOption.OFF
    private var sleepDeadlineMs: Long = 0L
    private var stopAtTimeLabel: String? = null
    private var currentStream: StreamInfo? = null
    private var baseVolume: Float = 1.0f
    private var effects: AudioEffectsSettings = AudioEffectsSettings()
    private var animPhase: Float = 0f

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
        effects = store.audioEffectsSettings

        val audioAttrs = AudioAttributes.Builder()
            .setUsage(C.USAGE_MEDIA)
            .setContentType(C.AUDIO_CONTENT_TYPE_MUSIC)
            .build()

        val dataSourceFactory = DefaultDataSource.Factory(this, httpFactory)

        player = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(dataSourceFactory))
            .setAudioAttributes(audioAttrs, true)
            .setHandleAudioBecomingNoisy(true)
            .build()

        player.playbackParameters = PlaybackParameters(effects.speed, effects.pitch)

        player.addListener(object : Player.Listener {
            override fun onAudioSessionIdChanged(audioSessionId: Int) {
                fxEngine.attachSession(audioSessionId, effects, currentStream?.loudnessLufs)
            }

            override fun onIsPlayingChanged(isPlaying: Boolean) {
                publishSnapshot()
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                if (playbackState == Player.STATE_ENDED) onTrackEnded()
                else publishSnapshot()
            }

            override fun onPlayerError(error: PlaybackException) {
                _state.value = _state.value.copy(
                    isBuffering = false,
                    error = error.message ?: "Playback failed",
                )
            }
        })

        val openApp = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        mediaSession = MediaSession.Builder(this, player).setSessionActivity(openApp).build()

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
                        stopAtTimeLabel = null
                        publishSnapshot()
                    } else {
                        sleepRemaining = left
                    }
                } else if (stopAtTimeLabel != null && sleepDeadlineMs > 0L) {
                    val left = sleepDeadlineMs - now
                    if (left <= 0L) {
                        player.pause()
                        stopAtTimeLabel = null
                        sleepDeadlineMs = 0L
                        publishSnapshot()
                    } else {
                        sleepRemaining = left
                    }
                }

                val snap = _state.value
                val playing = player.isPlaying
                val pos = player.currentPosition.coerceAtLeast(0L)
                val dur = player.duration.takeIf { it > 0 } ?: (snap.current?.durationSec?.times(1000L) ?: 0L)

                // Reactive visualizer spectrum envelope
                animPhase += if (playing) 0.42f else 0.08f
                val bands = List(24) { i ->
                    if (!playing) {
                        (0.06f + 0.04f * abs(sin(animPhase + i * 0.5f)))
                    } else {
                        val wave1 = abs(sin(animPhase * 1.15f + i * 0.42f))
                        val wave2 = abs(sin(animPhase * 0.63f - i * 0.29f))
                        val bassBoost = if (i < 6) 0.20f else 0f
                        val jitter = Random.nextFloat() * 0.18f
                        (0.14f + wave1 * 0.42f + wave2 * 0.24f + bassBoost + jitter).coerceIn(0.08f, 1.0f)
                    }
                }

                if (snap.current != null) {
                    _state.value = snap.copy(
                        positionMs = pos,
                        durationMs = dur,
                        isPlaying = playing,
                        isBuffering = player.playbackState == Player.STATE_BUFFERING,
                        sleepTimerOption = sleepOption,
                        sleepRemainingMs = sleepRemaining,
                        stopAtTimeLabel = stopAtTimeLabel,
                        audioEffects = effects,
                        visualizerBands = bands,
                    )
                }
                delay(200L)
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
        fxEngine.release()
        tickerJob?.cancel()
        resolveJob?.cancel()
        radioJob?.cancel()
        fadeJob?.cancel()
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
        if (autoExtendRadio && tracks.size == 1 && store.autoRadio && tracks[0].source == TrackSource.YOUTUBE) {
            appendRadioFor(tracks[currentIndex])
        }
    }

    fun enqueueNext(track: Track) {
        if (queue.isEmpty()) { playTracks(listOf(track), 0); return }
        queue.add((currentIndex + 1).coerceAtMost(queue.size), track)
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

    fun moveQueueItem(from: Int, to: Int) {
        if (from !in queue.indices || to !in queue.indices || from == to) return
        val item = queue.removeAt(from)
        queue.add(to, item)
        currentIndex = when (currentIndex) {
            from -> to
            in (minOf(from, to))..(maxOf(from, to)) -> if (from < to) currentIndex - 1 else currentIndex + 1
            else -> currentIndex
        }
        publishSnapshot()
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
        if (track.source == TrackSource.YOUTUBE) appendRadioFor(track)
    }

    fun jumpToIndex(index: Int) {
        if (index in queue.indices) {
            currentIndex = index
            loadCurrent()
        }
    }

    fun togglePlayPause() {
        if (_state.value.current == null && queue.isNotEmpty()) { loadCurrent(); return }
        if (player.isPlaying) player.pause() else player.play()
        publishSnapshot()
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
            if (store.autoRadio && seed != null && seed.source == TrackSource.YOUTUBE) {
                appendRadioFor(seed, playWhenLoaded = true)
            }
            return
        }
        loadCurrent()
    }

    fun skipPrev() {
        if (player.currentPosition > 4000L) {
            player.seekTo(0L)
            publishSnapshot()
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
    }

    fun toggleShuffle() { shuffle = !shuffle; publishSnapshot() }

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
        stopAtTimeLabel = null
        sleepDeadlineMs = when (val mins = option.minutes) {
            null, -1 -> 0L
            else -> System.currentTimeMillis() + mins * 60_000L
        }
        publishSnapshot()
    }

    fun setStopAtTime(hour24: Int, minute: Int) {
        sleepOption = SleepTimerOption.OFF
        val cal = Calendar.getInstance().apply {
            set(Calendar.HOUR_OF_DAY, hour24)
            set(Calendar.MINUTE, minute)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
            if (timeInMillis <= System.currentTimeMillis()) add(Calendar.DAY_OF_MONTH, 1)
        }
        sleepDeadlineMs = cal.timeInMillis
        stopAtTimeLabel = "%02d:%02d".format(hour24, minute)
        publishSnapshot()
    }

    fun clearStopAtTime() {
        stopAtTimeLabel = null
        if (sleepOption == SleepTimerOption.OFF) sleepDeadlineMs = 0L
        publishSnapshot()
    }

    fun applyAudioEffects(newFx: AudioEffectsSettings) {
        effects = newFx
        store.audioEffectsSettings = newFx
        player.playbackParameters = PlaybackParameters(newFx.speed.coerceIn(0.5f, 2.0f), newFx.pitch.coerceIn(0.75f, 1.5f))
        fxEngine.applySettings(newFx, currentStream?.loudnessLufs)
        publishSnapshot()
    }

    private fun onTrackEnded() {
        if (sleepOption == SleepTimerOption.END_OF_TRACK) {
            sleepOption = SleepTimerOption.OFF
            sleepDeadlineMs = 0L
            player.pause()
            publishSnapshot()
            return
        }
        when (repeatMode) {
            RepeatMode.ONE -> { player.seekTo(0L); player.play() }
            RepeatMode.ALL -> skipNext()
            RepeatMode.OFF -> {
                if (currentIndex + 1 < queue.size) {
                    currentIndex++
                    loadCurrent()
                } else if (store.autoRadio && queue.isNotEmpty() && queue[currentIndex].source == TrackSource.YOUTUBE) {
                    appendRadioFor(queue[currentIndex], playWhenLoaded = true)
                } else {
                    publishSnapshot()
                }
            }
        }
    }

    private fun appendRadioFor(seed: Track, playWhenLoaded: Boolean = false) {
        radioJob?.cancel()
        radioJob = scope.launch {
            runCatching { SungCatalog.watchQueue(seed.videoId) }.getOrNull()?.let { fetched ->
                val blocked = store.blockedIds()
                val existing = queue.map { it.videoId }.toSet()
                val fresh = fetched.filter { it.videoId !in existing && it.videoId !in blocked }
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

    private fun fadeInVolume() {
        fadeJob?.cancel()
        val fadeSec = effects.crossfadeSec
        if (fadeSec <= 0) {
            player.volume = baseVolume
            return
        }
        fadeJob = scope.launch {
            val steps = 16
            val stepMs = (fadeSec * 250L / steps).coerceAtLeast(30L)
            for (i in 1..steps) {
                player.volume = (baseVolume * (i.toFloat() / steps)).coerceIn(0f, 1f)
                delay(stepMs)
            }
            player.volume = baseVolume
        }
    }

    private fun loadCurrent() {
        val track = queue.getOrNull(currentIndex) ?: return
        resolveJob?.cancel()
        currentStream = null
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
            audioEffects = effects,
        )

        resolveJob = scope.launch {
            try {
                val offlineFile = OfflineCacheManager.localFileFor(applicationContext, track.videoId)
                val uri: Uri
                val streamInfo: StreamInfo?

                when {
                    offlineFile != null -> {
                        uri = Uri.fromFile(offlineFile)
                        streamInfo = StreamInfo(uri.toString(), "audio/*", emptyMap(), track.durationSec, null, 0L, "OFFLINE")
                    }
                    !track.directUri.isNullOrBlank() && track.source in listOf(TrackSource.LOCAL, TrackSource.OFFLINE, TrackSource.SUBSONIC, TrackSource.JELLYFIN) -> {
                        uri = Uri.parse(track.directUri)
                        httpFactory.setDefaultRequestProperties(emptyMap())
                        streamInfo = StreamInfo(track.directUri, "audio/*", emptyMap(), track.durationSec, null, 0L, track.source.badge)
                    }
                    else -> {
                        val resolved = SungPlayerResolver.resolve(track.videoId, saver = store.audioSaver)
                        httpFactory.setDefaultRequestProperties(resolved.headers)
                        uri = Uri.parse(resolved.url)
                        streamInfo = resolved
                    }
                }

                currentStream = streamInfo
                baseVolume = if (store.loudnessNormalize && streamInfo.loudnessLufs != null) {
                    val deltaDb = (-14.0f - streamInfo.loudnessLufs).coerceIn(-12.0f, 0.0f)
                    10.0.pow(deltaDb / 20.0).toFloat().coerceIn(0.18f, 1.0f)
                } else 1.0f

                val meta = MediaMetadata.Builder()
                    .setTitle(track.title)
                    .setArtist(track.artist)
                    .setAlbumTitle(track.album)
                    .apply { track.artUrl?.let { setArtworkUri(Uri.parse(it)) } }
                    .build()

                player.setMediaItem(
                    MediaItem.Builder().setMediaId(track.videoId).setUri(uri).setMediaMetadata(meta).build()
                )
                player.playbackParameters = PlaybackParameters(effects.speed.coerceIn(0.5f, 2.0f), effects.pitch.coerceIn(0.75f, 1.5f))
                player.prepare()
                fadeInVolume()
                player.play()
                fxEngine.attachSession(player.audioSessionId, effects, streamInfo.loudnessLufs)

                val durMs = (streamInfo.durationSec ?: track.durationSec ?: 0L) * 1000L
                store.recordPlay(track.copy(durationSec = track.durationSec ?: streamInfo.durationSec))

                if (effects.keepPlayedOffline && offlineFile == null && track.source == TrackSource.YOUTUBE) {
                    scope.launch(Dispatchers.IO) {
                        OfflineCacheManager.downloadTrack(applicationContext, track, saver = store.audioSaver)
                        OfflineCacheManager.enforceLimit(applicationContext, effects.offlineLimitMb)
                    }
                }

                _state.value = _state.value.copy(streamInfo = streamInfo, durationMs = durMs, error = null)
            } catch (e: Exception) {
                _state.value = _state.value.copy(isBuffering = false, error = e.message ?: "Could not load stream")
            }
        }
    }

    private fun publishSnapshot() {
        val current = queue.getOrNull(currentIndex)
        val pos = player.currentPosition.coerceAtLeast(0L)
        val dur = player.duration.takeIf { it > 0 } ?: (current?.durationSec?.times(1000L) ?: 0L)
        val rem = if ((sleepOption != SleepTimerOption.OFF && sleepOption != SleepTimerOption.END_OF_TRACK || stopAtTimeLabel != null) && sleepDeadlineMs > 0L) {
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
            stopAtTimeLabel = stopAtTimeLabel,
            audioEffects = effects,
        )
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
