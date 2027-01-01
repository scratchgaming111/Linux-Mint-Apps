package com.sung.player.plus.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.palette.graphics.Palette
import com.sung.player.plus.model.CollectionItem
import com.sung.player.plus.model.PlaybackSnapshot
import com.sung.player.plus.model.Track
import com.sung.player.plus.model.TrackSource
import com.sung.player.plus.theme.SungColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

object ImageCache {
    private val cache = object : LruCache<String, Bitmap>(32 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Bitmap): Int = value.byteCount
    }
    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS)
        .build()

    suspend fun load(url: String?): Bitmap? {
        if (url.isNullOrBlank() || !url.startsWith("http")) return null
        cache.get(url)?.let { return it }
        return withContext(Dispatchers.IO) {
            runCatching {
                client.newCall(Request.Builder().url(url).build()).execute().use { resp ->
                    if (!resp.isSuccessful) return@use null
                    val bytes = resp.body?.bytes() ?: return@use null
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.also { cache.put(url, it) }
                }
            }.getOrNull()
        }
    }

    fun accentColor(bitmap: Bitmap?): Color {
        if (bitmap == null) return SungColors.Accent
        val palette = Palette.from(bitmap).generate()
        val rgb = palette.getVibrantColor(palette.getLightVibrantColor(palette.getMutedColor(0xFF7AA2F7.toInt())))
        return Color(rgb)
    }
}

@Composable
fun ArtImage(
    url: String?,
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 10.dp,
    onBitmapLoaded: ((Bitmap?) -> Unit)? = null,
) {
    val context = LocalContext.current
    var bmp by remember(url) { mutableStateOf<Bitmap?>(null) }
    LaunchedEffect(url) {
        val loaded = when {
            url.isNullOrBlank() -> null
            url.startsWith("http") -> ImageCache.load(url)
            url.startsWith("content://") -> withContext(Dispatchers.IO) {
                runCatching {
                    context.contentResolver.openInputStream(android.net.Uri.parse(url))?.use {
                        BitmapFactory.decodeStream(it)
                    }
                }.getOrNull()
            }
            else -> null
        }
        bmp = loaded
        onBitmapLoaded?.invoke(loaded)
    }
    Box(
        modifier = modifier.clip(RoundedCornerShape(cornerRadius)).background(SungColors.Card),
        contentAlignment = Alignment.Center,
    ) {
        if (bmp != null) {
            Image(bitmap = bmp!!.asImageBitmap(), contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.matchParentSize())
        } else {
            Icon(Icons.Rounded.MusicNote, null, tint = SungColors.TextMuted.copy(alpha = 0.6f), modifier = Modifier.size(24.dp))
        }
    }
}

@Composable
fun TrackRow(
    track: Track,
    isCurrent: Boolean,
    isLiked: Boolean,
    onClick: () -> Unit,
    onToggleLike: () -> Unit,
    onPlayNext: () -> Unit,
    onStartRadio: () -> Unit,
    onAddToPlaylist: () -> Unit,
    onShare: (() -> Unit)? = null,
    onRemoveFromPlaylist: (() -> Unit)? = null,
    onSaveOffline: (() -> Unit)? = null,
    onToggleBlock: (() -> Unit)? = null,
    onRate: (() -> Unit)? = null,
    onQuickRate: ((Double) -> Unit)? = null,
    showInlineStars: Boolean = false,
    isOffline: Boolean = false,
    compact: Boolean = false,
    rating: Double? = null,
    trailingExtra: String? = null,
) {
    var menuOpen by remember { mutableStateOf(false) }
    val vPad = if (compact) 5.dp else 9.dp
    val imgSize = if (compact) 42.dp else 50.dp
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .background(if (isCurrent) SungColors.InfoBg.copy(alpha = 0.45f) else Color.Transparent)
            .padding(horizontal = 16.dp, vertical = vPad),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        ArtImage(url = track.artUrl, modifier = Modifier.size(imgSize), cornerRadius = 8.dp)
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                Text(
                    text = track.title,
                    color = if (isCurrent) SungColors.AccentCyan else SungColors.TextHeading,
                    fontSize = if (compact) 14.sp else 15.sp,
                    fontWeight = if (isCurrent) FontWeight.SemiBold else FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                if (track.explicit) {
                    Text(
                        "E",
                        color = SungColors.TextMuted,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier
                            .clip(RoundedCornerShape(3.dp))
                            .background(SungColors.Card)
                            .padding(horizontal = 4.dp, vertical = 1.dp),
                    )
                }
                if (isOffline || track.source == TrackSource.OFFLINE) {
                    Icon(Icons.Rounded.DownloadDone, "Offline", tint = SungColors.Ok, modifier = Modifier.size(13.dp))
                } else if (track.source != TrackSource.YOUTUBE) {
                    Text(
                        track.source.badge,
                        color = SungColors.AccentCyan,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier
                            .clip(RoundedCornerShape(4.dp))
                            .background(SungColors.InfoBg)
                            .padding(horizontal = 4.dp, vertical = 1.dp),
                    )
                }
            }
            Text(
                text = listOfNotNull(
                    track.artist.takeIf { it.isNotBlank() },
                    track.album?.takeIf { it.isNotBlank() },
                    trailingExtra,
                ).joinToString(" • "),
                color = SungColors.TextMuted,
                fontSize = 12.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (showInlineStars && onQuickRate != null) {
                Spacer(Modifier.height(2.dp))
                InlineStarRow(currentRating = rating, onRate = onQuickRate, starSize = 14.dp)
            }
        }
        if (rating != null && !showInlineStars) {
            RatingPill(rating)
            Spacer(Modifier.width(4.dp))
        }
        if (track.durationLabel.isNotEmpty()) {
            Text(track.durationLabel, color = SungColors.TextMuted, fontSize = 11.sp, modifier = Modifier.padding(end = 2.dp))
        }
        IconButton(onClick = onToggleLike, modifier = Modifier.size(34.dp)) {
            Icon(
                if (isLiked) Icons.Rounded.Favorite else Icons.Rounded.FavoriteBorder,
                "Like",
                tint = if (isLiked) SungColors.Error else SungColors.TextMuted,
                modifier = Modifier.size(19.dp),
            )
        }
        Box {
            IconButton(onClick = { menuOpen = true }, modifier = Modifier.size(32.dp)) {
                Icon(Icons.Rounded.MoreVert, "More", tint = SungColors.TextMuted, modifier = Modifier.size(19.dp))
            }
            DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }, modifier = Modifier.background(SungColors.Card)) {
                DropdownMenuItem(text = { Text("Play next", color = SungColors.TextPrimary) }, onClick = { menuOpen = false; onPlayNext() })
                if (track.source == TrackSource.YOUTUBE) {
                    DropdownMenuItem(text = { Text("Start radio", color = SungColors.TextPrimary) }, onClick = { menuOpen = false; onStartRadio() })
                }
                if (onRate != null) DropdownMenuItem(text = { Text("Rate song (0–5★)", color = SungColors.Warn) }, onClick = { menuOpen = false; onRate() })
                DropdownMenuItem(text = { Text("Add to playlist", color = SungColors.TextPrimary) }, onClick = { menuOpen = false; onAddToPlaylist() })
                if (onSaveOffline != null && !isOffline && track.source != TrackSource.LOCAL) {
                    DropdownMenuItem(text = { Text("Save offline", color = SungColors.Ok) }, onClick = { menuOpen = false; onSaveOffline() })
                }
                if (onShare != null) DropdownMenuItem(text = { Text("Share link", color = SungColors.TextPrimary) }, onClick = { menuOpen = false; onShare() })
                if (onToggleBlock != null) DropdownMenuItem(text = { Text("Not for me (skip in radio)", color = SungColors.TextMuted) }, onClick = { menuOpen = false; onToggleBlock() })
                if (onRemoveFromPlaylist != null) DropdownMenuItem(text = { Text("Remove from playlist", color = SungColors.Error) }, onClick = { menuOpen = false; onRemoveFromPlaylist() })
            }
        }
    }
}

@Composable
fun CollectionCard(
    item: CollectionItem,
    onClick: () -> Unit,
    width: Dp = 148.dp,
) {
    Column(modifier = Modifier.width(width).clickable(onClick = onClick)) {
        ArtImage(
            url = item.artUrl,
            modifier = Modifier.size(width).border(1.dp, SungColors.CardBorder, RoundedCornerShape(12.dp)),
            cornerRadius = 12.dp,
        )
        Spacer(Modifier.height(7.dp))
        Text(item.title, color = SungColors.TextHeading, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(item.subtitle.ifBlank { item.kind.label }, color = SungColors.TextMuted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
fun MiniPlayer(
    snapshot: PlaybackSnapshot,
    currentRating: Double?,
    showInlineStars: Boolean,
    onQuickRate: (Double) -> Unit,
    onOpen: () -> Unit,
    onTogglePlay: () -> Unit,
    onNext: () -> Unit,
) {
    val track = snapshot.current ?: return
    val progress = if (snapshot.durationMs > 0) (snapshot.positionMs.toFloat() / snapshot.durationMs.toFloat()).coerceIn(0f, 1f) else 0f
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 10.dp, vertical = 6.dp)
            .clip(RoundedCornerShape(16.dp))
            .background(SungColors.Card)
            .border(1.dp, SungColors.CardBorder, RoundedCornerShape(16.dp))
            .clickable(onClick = onOpen),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            ArtImage(url = track.artUrl, modifier = Modifier.size(44.dp), cornerRadius = 8.dp)
            Spacer(Modifier.width(11.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(track.title, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(
                    if (snapshot.error != null) snapshot.error else track.artist,
                    color = if (snapshot.error != null) SungColors.Error else SungColors.TextMuted,
                    fontSize = 12.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (showInlineStars) {
                    Spacer(Modifier.height(2.dp))
                    InlineStarRow(currentRating = currentRating, onRate = onQuickRate, starSize = 15.dp)
                }
            }
            if (snapshot.isBuffering) {
                CircularProgressIndicator(color = SungColors.AccentCyan, strokeWidth = 2.dp, modifier = Modifier.size(24.dp).padding(2.dp))
            } else {
                IconButton(onClick = onTogglePlay) {
                    Icon(if (snapshot.isPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, "Play/Pause", tint = SungColors.TextHeading, modifier = Modifier.size(28.dp))
                }
            }
            IconButton(onClick = onNext) {
                Icon(Icons.Rounded.SkipNext, "Next", tint = SungColors.TextPrimary, modifier = Modifier.size(26.dp))
            }
        }
        LinearProgressIndicator(
            progress = { progress },
            modifier = Modifier.fillMaxWidth().height(2.dp),
            color = SungColors.AccentCyan,
            trackColor = SungColors.InputBorder,
        )
    }
}

@Composable
fun SectionHeader(title: String) {
    Text(title, color = SungColors.TextHeading, fontSize = 18.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp))
}

@Composable
fun EmptyHint(text: String) {
    Box(modifier = Modifier.fillMaxWidth().padding(28.dp), contentAlignment = Alignment.Center) {
        Text(text, color = SungColors.TextMuted, fontSize = 14.sp)
    }
}

@Composable
fun SettingsCard(title: String, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(SungColors.Card)
            .border(1.dp, SungColors.CardBorder, RoundedCornerShape(14.dp))
            .padding(14.dp),
    ) {
        Text(title, color = SungColors.AccentCyan, fontSize = 14.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(10.dp))
        content()
    }
}

@Composable
fun SettingToggle(title: String, desc: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(title, color = SungColors.TextHeading, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            Text(desc, color = SungColors.TextMuted, fontSize = 12.sp)
        }
        Switch(
            checked = checked,
            onCheckedChange = onChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = Color(0xFF0B0D14),
                checkedTrackColor = SungColors.Accent,
                uncheckedTrackColor = SungColors.Input,
                uncheckedBorderColor = SungColors.InputBorder,
            ),
        )
    }
}

@Composable
fun ModePill(label: String, selected: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(if (selected) SungColors.Accent else SungColors.Input)
            .border(1.dp, if (selected) SungColors.Accent else SungColors.InputBorder, RoundedCornerShape(999.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 7.dp),
    ) {
        Text(label, color = if (selected) Color(0xFF0B0D14) else SungColors.TextPrimary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
    }
}
