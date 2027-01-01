package com.sung.player.plus.audio

import android.media.audiofx.BassBoost
import android.media.audiofx.Equalizer
import android.media.audiofx.LoudnessEnhancer
import android.media.audiofx.Virtualizer
import com.sung.player.plus.model.AudioEffectsSettings
import kotlin.math.roundToInt

/**
 * Native Android Audio DSP engine bound to ExoPlayer's audioSessionId.
 * Ports Sung's `sung-audio` tone/loudness/spatializer controls to Android 17 hardware DSP.
 */
class AudioEffectsEngine {
    private var equalizer: Equalizer? = null
    private var bassBoost: BassBoost? = null
    private var virtualizer: Virtualizer? = null
    private var loudness: LoudnessEnhancer? = null
    private var boundSessionId: Int = 0

    fun attachSession(audioSessionId: Int, settings: AudioEffectsSettings, loudnessLufs: Float? = null) {
        if (audioSessionId <= 0) return
        if (boundSessionId != audioSessionId) {
            release()
            boundSessionId = audioSessionId
            runCatching { equalizer = Equalizer(0, audioSessionId) }
            runCatching { bassBoost = BassBoost(0, audioSessionId) }
            runCatching { virtualizer = Virtualizer(0, audioSessionId) }
            runCatching { loudness = LoudnessEnhancer(audioSessionId) }
        }
        applySettings(settings, loudnessLufs)
    }

    fun applySettings(settings: AudioEffectsSettings, loudnessLufs: Float? = null) {
        runCatching {
            equalizer?.let { eq ->
                eq.enabled = settings.eqEnabled
                val bands = eq.numberOfBands.toInt()
                val range = eq.bandLevelRange
                val minMb = range[0].toInt()
                val maxMb = range[1].toInt()
                for (i in 0 until minOf(bands, settings.eqBandsDb.size)) {
                    val mb = (settings.eqBandsDb[i] * 100).coerceIn(minMb, maxMb).toShort()
                    eq.setBandLevel(i.toShort(), mb)
                }
            }
        }
        runCatching {
            bassBoost?.let { bb ->
                bb.enabled = settings.bassBoost > 0
                if (settings.bassBoost > 0) bb.setStrength(settings.bassBoost.coerceIn(0, 1000).toShort())
            }
        }
        runCatching {
            virtualizer?.let { vz ->
                vz.enabled = settings.virtualizer > 0
                if (settings.virtualizer > 0) vz.setStrength(settings.virtualizer.coerceIn(0, 1000).toShort())
            }
        }
        runCatching {
            loudness?.let { le ->
                if (settings.loudnessNormalize && loudnessLufs != null) {
                    val targetGainDb = (-14.0f - loudnessLufs).coerceIn(-10.0f, 8.0f)
                    val targetMb = (targetGainDb * 100f).roundToInt()
                    le.setTargetGain(targetMb)
                    le.enabled = targetMb != 0
                } else {
                    le.enabled = false
                }
            }
        }
    }

    fun release() {
        runCatching { equalizer?.release() }
        runCatching { bassBoost?.release() }
        runCatching { virtualizer?.release() }
        runCatching { loudness?.release() }
        equalizer = null
        bassBoost = null
        virtualizer = null
        loudness = null
        boundSessionId = 0
    }
}
