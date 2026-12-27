package com.sung.player.complication

import android.app.PendingIntent
import android.content.Intent
import android.graphics.drawable.Icon
import androidx.wear.watchface.complications.data.ComplicationData
import androidx.wear.watchface.complications.data.ComplicationType
import androidx.wear.watchface.complications.data.LongTextComplicationData
import androidx.wear.watchface.complications.data.MonochromaticImage
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.RangedValueComplicationData
import androidx.wear.watchface.complications.data.ShortTextComplicationData
import androidx.wear.watchface.complications.datasource.ComplicationRequest
import androidx.wear.watchface.complications.datasource.SuspendingComplicationDataSourceService
import com.sung.player.MainActivity
import com.sung.player.R
import com.sung.player.data.NowPlayingRepository
import com.sung.player.data.WatchConfig

/**
 * Watch Face Complication displaying the currently playing song from Sung Android or Linux Mint
 * directly on any Pixel Watch 5 watch face.
 */
class SungComplicationService : SuspendingComplicationDataSourceService() {

    override fun getPreviewData(type: ComplicationType): ComplicationData? = buildData(
        type = type,
        title = "Instant Crush",
        artist = "Daft Punk",
        badge = "PHONE",
        isPlaying = true,
        progress = 0.45f,
    )

    override suspend fun onComplicationRequest(request: ComplicationRequest): ComplicationData? {
        NowPlayingRepository.loadCached(applicationContext)
        NowPlayingRepository.readPhoneDataLayer(applicationContext)
        val cfg = WatchConfig(applicationContext)
        if (cfg.sourceMode != com.sung.player.data.SourceMode.PHONE && !NowPlayingRepository.active.value.isPlaying) {
            NowPlayingRepository.pollMint(applicationContext)
        }
        val state = NowPlayingRepository.active.value
        return if (state.hasTrack) {
            buildData(
                type = request.complicationType,
                title = state.title,
                artist = state.artist,
                badge = state.sourceBadge,
                isPlaying = state.isPlaying,
                progress = state.progress,
            )
        } else {
            buildData(
                type = request.complicationType,
                title = "Sung",
                artist = "Nothing playing",
                badge = "IDLE",
                isPlaying = false,
                progress = 0f,
            )
        }
    }

    private fun buildData(
        type: ComplicationType,
        title: String,
        artist: String,
        badge: String,
        isPlaying: Boolean,
        progress: Float,
    ): ComplicationData? {
        val tapIntent = PendingIntent.getActivity(
            applicationContext,
            0,
            Intent(applicationContext, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val icon = MonochromaticImage.Builder(
            Icon.createWithResource(applicationContext, R.drawable.ic_music_note)
        ).build()
        val shortTitle = if (isPlaying) "♪ $badge" else badge
        val shortText = title.take(16)
        val desc = PlainComplicationText.Builder("$title — $artist ($badge)").build()

        return when (type) {
            ComplicationType.SHORT_TEXT -> ShortTextComplicationData.Builder(
                text = PlainComplicationText.Builder(shortText).build(),
                contentDescription = desc,
            )
                .setTitle(PlainComplicationText.Builder(shortTitle).build())
                .setMonochromaticImage(icon)
                .setTapAction(tapIntent)
                .build()

            ComplicationType.LONG_TEXT -> LongTextComplicationData.Builder(
                text = PlainComplicationText.Builder(title).build(),
                contentDescription = desc,
            )
                .setTitle(PlainComplicationText.Builder(if (artist.isNotBlank()) "$artist • $badge" else badge).build())
                .setMonochromaticImage(icon)
                .setTapAction(tapIntent)
                .build()

            ComplicationType.RANGED_VALUE -> RangedValueComplicationData.Builder(
                value = progress.coerceIn(0f, 1f),
                min = 0f,
                max = 1f,
                contentDescription = desc,
            )
                .setText(PlainComplicationText.Builder(shortText).build())
                .setTitle(PlainComplicationText.Builder(shortTitle).build())
                .setMonochromaticImage(icon)
                .setTapAction(tapIntent)
                .build()

            else -> null
        }
    }
}
