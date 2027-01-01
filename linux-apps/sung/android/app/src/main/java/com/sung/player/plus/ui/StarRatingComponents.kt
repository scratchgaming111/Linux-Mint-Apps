package com.sung.player.plus.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.StarHalf
import androidx.compose.material.icons.rounded.Star
import androidx.compose.material.icons.rounded.StarOutline
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.sung.player.plus.R
import com.sung.player.plus.store.SungLibraryStore
import com.sung.player.plus.theme.SungColors
import kotlin.math.roundToInt

/** Maps each 0.5-star tier to the bundled spicetify-star-ratings cover drawable. */
fun ratingCoverDrawable(rating: Double): Int = when ((rating * 2.0).roundToInt()) {
    0 -> R.drawable.star_0
    1 -> R.drawable.star_0_5
    2 -> R.drawable.star_1
    3 -> R.drawable.star_1_5
    4 -> R.drawable.star_2
    5 -> R.drawable.star_2_5
    6 -> R.drawable.star_3
    7 -> R.drawable.star_3_5
    8 -> R.drawable.star_4
    9 -> R.drawable.star_4_5
    else -> R.drawable.star_5
}

@Composable
fun RatingCoverImage(
    rating: Double,
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 10.dp,
) {
    Image(
        painter = painterResource(id = ratingCoverDrawable(rating)),
        contentDescription = "${SungLibraryStore.formatTierLabel(rating)} stars",
        contentScale = ContentScale.Crop,
        modifier = modifier
            .clip(RoundedCornerShape(cornerRadius))
            .border(1.dp, SungColors.CardBorder, RoundedCornerShape(cornerRadius)),
    )
}

@Composable
fun RatingPill(rating: Double) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(SungColors.WarnBg)
            .padding(horizontal = 6.dp, vertical = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Rounded.Star, null, tint = SungColors.Warn, modifier = Modifier.size(11.dp))
        Spacer(Modifier.width(2.dp))
        Text(SungLibraryStore.formatTierLabel(rating), color = SungColors.Warn, fontSize = 10.sp, fontWeight = FontWeight.Bold)
    }
}

/**
 * Compact inline 5-star row ported from `0001-inline-five-stars.patch`.
 * Shows inside the mini player bar and optionally inside track rows.
 */
@Composable
fun InlineStarRow(
    currentRating: Double?,
    onRate: (Double) -> Unit,
    modifier: Modifier = Modifier,
    starSize: Dp = 17.dp,
) {
    val shown = currentRating ?: -1.0
    Row(
        modifier = modifier,
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(1.dp),
    ) {
        for (i in 1..5) {
            val icon = when {
                shown >= i -> Icons.Rounded.Star
                shown >= i - 0.5 -> Icons.AutoMirrored.Rounded.StarHalf
                else -> Icons.Rounded.StarOutline
            }
            val tint = if (shown >= i - 0.5) SungColors.Warn else SungColors.TextMuted.copy(alpha = 0.5f)
            Icon(
                imageVector = icon,
                contentDescription = "Rate $i stars",
                tint = tint,
                modifier = Modifier
                    .size(starSize + 3.dp)
                    .clip(RoundedCornerShape(4.dp))
                    .clickable { onRate(i.toDouble()) }
                    .padding(1.dp),
            )
        }
    }
}

/** Full interactive 0.0–5.0 star bar with half-star precision and 0-star tier button. */
@Composable
fun StarRatingBar(
    currentRating: Double?,
    halfStars: Boolean,
    onRate: (Double) -> Unit,
    modifier: Modifier = Modifier,
    starSize: Dp = 28.dp,
) {
    val shown = currentRating ?: -1.0
    Row(
        modifier = modifier,
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Box(
            modifier = Modifier
                .clip(RoundedCornerShape(6.dp))
                .background(if (currentRating == 0.0) SungColors.WarnBg else SungColors.Input)
                .border(1.dp, if (currentRating == 0.0) SungColors.Warn else SungColors.InputBorder, RoundedCornerShape(6.dp))
                .clickable { onRate(0.0) }
                .padding(horizontal = 6.dp, vertical = 3.dp),
        ) {
            Text("0", color = if (currentRating == 0.0) SungColors.Warn else SungColors.TextMuted, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.width(4.dp))
        for (i in 1..5) {
            val icon = when {
                shown >= i -> Icons.Rounded.Star
                shown >= i - 0.5 -> Icons.AutoMirrored.Rounded.StarHalf
                else -> Icons.Rounded.StarOutline
            }
            val tint = if (shown >= i - 0.5) SungColors.Warn else SungColors.TextMuted.copy(alpha = 0.6f)
            Box(modifier = Modifier.size(starSize + 4.dp), contentAlignment = Alignment.Center) {
                Icon(imageVector = icon, contentDescription = "$i stars", tint = tint, modifier = Modifier.size(starSize))
                if (halfStars) {
                    Row(modifier = Modifier.matchParentSize()) {
                        Box(modifier = Modifier.weight(1f).fillMaxHeight().clickable { onRate(i - 0.5) })
                        Box(modifier = Modifier.weight(1f).fillMaxHeight().clickable { onRate(i.toDouble()) })
                    }
                } else {
                    Box(modifier = Modifier.matchParentSize().clickable { onRate(i.toDouble()) })
                }
            }
        }
    }
}
