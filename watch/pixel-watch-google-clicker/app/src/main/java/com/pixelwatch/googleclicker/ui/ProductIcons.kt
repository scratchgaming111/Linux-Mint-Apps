package com.pixelwatch.googleclicker.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.pixelwatch.googleclicker.game.ProductIcon
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

@Composable
fun GoogleGMark(
    modifier: Modifier = Modifier,
    milestoneProgress: Float = 0f,
    hasIdleIncome: Boolean = false
) {
    // Round progress to 1% steps so the cached DrawScope lambda rarely re-records
    val steppedProgress = kotlin.math.round(milestoneProgress.coerceIn(0f, 1f) * 100f) / 100f

    Spacer(
        modifier = modifier.drawWithCache {
            val cx = size.width / 2f
            val cy = size.height / 2f
            val minDim = size.minDimension

            val outerBgRadius = minDim * 0.48f
            val trackRadius = minDim * 0.47f
            val trackStrokeWidth = minDim * 0.032f
            val trackStroke = Stroke(width = trackStrokeWidth)
            val progressStroke = Stroke(width = trackStrokeWidth, cap = StrokeCap.Round)
            val trackTopLeft = Offset(cx - trackRadius, cy - trackRadius)
            val trackArcSize = Size(trackRadius * 2f, trackRadius * 2f)
            val sweep = steppedProgress.coerceIn(0.02f, 1f) * 360f
            val showProgress = steppedProgress > 0f || hasIdleIncome

            val gRadius = minDim * 0.27f
            val gStroke = minDim * 0.105f
            val gTopLeft = Offset(cx - gRadius, cy - gRadius)
            val gArcSize = Size(gRadius * 2f, gRadius * 2f)
            val ringStyle = Stroke(width = gStroke, cap = StrokeCap.Butt)
            val barTopLeft = Offset(cx - gStroke * 0.08f, cy - gStroke / 2f)
            val barSize = Size(gRadius + gStroke * 0.46f, gStroke)
            val outerDiscColor = Color(0xFF13161C)
            val trackBgColor = Color(0xFF232833)
            val progressColor = GoogleColors.Green.copy(alpha = 0.85f)

            onDrawBehind {
                drawCircle(color = outerDiscColor, radius = outerBgRadius, center = Offset(cx, cy))
                drawCircle(color = trackBgColor, radius = trackRadius, center = Offset(cx, cy), style = trackStroke)
                if (showProgress) {
                    drawArc(
                        color = progressColor,
                        startAngle = -90f,
                        sweepAngle = sweep,
                        useCenter = false,
                        topLeft = trackTopLeft,
                        size = trackArcSize,
                        style = progressStroke
                    )
                }
                drawArc(GoogleColors.Red, 212f, 104f, false, gTopLeft, gArcSize, style = ringStyle)
                drawArc(GoogleColors.Yellow, 140f, 76f, false, gTopLeft, gArcSize, style = ringStyle)
                drawArc(GoogleColors.Green, 36f, 108f, false, gTopLeft, gArcSize, style = ringStyle)
                drawArc(GoogleColors.Blue, -6f, 46f, false, gTopLeft, gArcSize, style = ringStyle)
                drawRect(color = GoogleColors.Blue, topLeft = barTopLeft, size = barSize)
            }
        }
    )
}

@Composable
fun ProductMiniIcon(
    icon: ProductIcon,
    accent: Color,
    size: Dp = 26.dp,
    modifier: Modifier = Modifier
) {
    Canvas(modifier = modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val cx = w / 2f
        val cy = h / 2f

        // Dark circular badge background
        drawCircle(
            color = accent.copy(alpha = 0.16f),
            radius = w * 0.48f,
            center = Offset(cx, cy)
        )

        when (icon) {
            ProductIcon.SEARCH -> drawSearch(w, h)
            ProductIcon.CHROME -> drawChrome(w, h)
            ProductIcon.GEMINI -> drawGemini(w, h)
            ProductIcon.DEEPMIND -> drawDeepMind(w, h)
            ProductIcon.GMAIL -> drawGmail(w, h)
            ProductIcon.MAPS -> drawMaps(w, h)
            ProductIcon.YOUTUBE -> drawYouTube(w, h)
            ProductIcon.DRIVE -> drawDrive(w, h)
            ProductIcon.PHOTOS -> drawPhotos(w, h)
            ProductIcon.ANDROID -> drawAndroid(w, h)
            ProductIcon.PIXEL_PHONE -> drawPixelPhone(w, h)
            ProductIcon.PIXEL_WATCH -> drawPixelWatch(w, h)
            ProductIcon.CLOUD -> drawCloud(w, h)
            ProductIcon.FIBER -> drawFiber(w, h)
            ProductIcon.WAYMO -> drawWaymo(w, h)
            ProductIcon.WILLOW -> drawWillow(w, h)
        }
    }
}

private fun DrawScope.drawSearch(w: Float, h: Float) {
    val cx = w * 0.44f
    val cy = h * 0.44f
    val r = w * 0.21f
    drawCircle(
        color = GoogleColors.Blue,
        radius = r,
        center = Offset(cx, cy),
        style = Stroke(width = w * 0.09f)
    )
    drawLine(
        color = GoogleColors.Green,
        start = Offset(cx + r * 0.7f, cy + r * 0.7f),
        end = Offset(w * 0.76f, h * 0.76f),
        strokeWidth = w * 0.09f,
        cap = StrokeCap.Round
    )
}

private fun DrawScope.drawChrome(w: Float, h: Float) {
    val r = w * 0.29f
    val topLeft = Offset(w / 2f - r, h / 2f - r)
    val arcSize = Size(r * 2f, r * 2f)
    val stroke = Stroke(width = w * 0.14f)
    drawArc(GoogleColors.Red, 210f, 120f, false, topLeft, arcSize, style = stroke)
    drawArc(GoogleColors.Yellow, 330f, 120f, false, topLeft, arcSize, style = stroke)
    drawArc(GoogleColors.Green, 90f, 120f, false, topLeft, arcSize, style = stroke)
    drawCircle(Color.White, radius = w * 0.14f, center = Offset(w / 2f, h / 2f))
    drawCircle(GoogleColors.Blue, radius = w * 0.10f, center = Offset(w / 2f, h / 2f))
}

private fun DrawScope.drawGemini(w: Float, h: Float) {
    val cx = w / 2f
    val cy = h / 2f
    val r = w * 0.34f
    val q = w * 0.09f
    val path = Path().apply {
        moveTo(cx, cy - r)
        quadraticTo(cx + q, cy - q, cx + r, cy)
        quadraticTo(cx + q, cy + q, cx, cy + r)
        quadraticTo(cx - q, cy + q, cx - r, cy)
        quadraticTo(cx - q, cy - q, cx, cy - r)
        close()
    }
    drawPath(path, color = Color(0xFF8AB4F8))
    drawCircle(Color.White.copy(alpha = 0.75f), radius = w * 0.06f, center = Offset(cx, cy))
}

private fun DrawScope.drawDeepMind(w: Float, h: Float) {
    val cx = w / 2f
    val cy = h / 2f
    val pts = listOf(
        Offset(cx, h * 0.24f),
        Offset(w * 0.74f, cy),
        Offset(cx, h * 0.76f),
        Offset(w * 0.26f, cy)
    )
    val lineColor = GoogleColors.Yellow.copy(alpha = 0.8f)
    for (i in pts.indices) {
        drawLine(lineColor, pts[i], pts[(i + 1) % pts.size], strokeWidth = w * 0.06f)
        drawLine(GoogleColors.Blue.copy(alpha = 0.7f), pts[i], Offset(cx, cy), strokeWidth = w * 0.05f)
    }
    pts.forEachIndexed { idx, p ->
        drawCircle(GoogleColors.Cycle[idx], radius = w * 0.075f, center = p)
    }
    drawCircle(Color.White, radius = w * 0.06f, center = Offset(cx, cy))
}

private fun DrawScope.drawGmail(w: Float, h: Float) {
    val l = w * 0.22f
    val r = w * 0.78f
    val t = h * 0.30f
    val b = h * 0.72f
    val path = Path().apply {
        moveTo(l, b)
        lineTo(l, t)
        lineTo(w / 2f, h * 0.56f)
        lineTo(r, t)
        lineTo(r, b)
    }
    drawPath(
        path = path,
        color = GoogleColors.Red,
        style = Stroke(width = w * 0.11f, cap = StrokeCap.Round, join = StrokeJoin.Round)
    )
    drawLine(GoogleColors.Blue, Offset(l, t), Offset(l, b), strokeWidth = w * 0.10f, cap = StrokeCap.Round)
    drawLine(GoogleColors.Green, Offset(r, t), Offset(r, b), strokeWidth = w * 0.10f, cap = StrokeCap.Round)
}

private fun DrawScope.drawMaps(w: Float, h: Float) {
    val cx = w / 2f
    val pinPath = Path().apply {
        moveTo(cx, h * 0.80f)
        quadraticTo(w * 0.24f, h * 0.50f, w * 0.24f, h * 0.38f)
        quadraticTo(w * 0.24f, h * 0.19f, cx, h * 0.19f)
        quadraticTo(w * 0.76f, h * 0.19f, w * 0.76f, h * 0.38f)
        quadraticTo(w * 0.76f, h * 0.50f, cx, h * 0.80f)
        close()
    }
    drawPath(pinPath, color = GoogleColors.Green)
    drawCircle(GoogleColors.Yellow, radius = w * 0.12f, center = Offset(cx, h * 0.39f))
    drawCircle(GoogleColors.Blue, radius = w * 0.065f, center = Offset(cx, h * 0.39f))
}

private fun DrawScope.drawYouTube(w: Float, h: Float) {
    drawRoundRect(
        color = Color(0xFFFF0033),
        topLeft = Offset(w * 0.17f, h * 0.28f),
        size = Size(w * 0.66f, h * 0.44f),
        cornerRadius = CornerRadius(w * 0.12f, w * 0.12f)
    )
    val play = Path().apply {
        moveTo(w * 0.43f, h * 0.39f)
        lineTo(w * 0.63f, h * 0.50f)
        lineTo(w * 0.43f, h * 0.61f)
        close()
    }
    drawPath(play, color = Color.White)
}

private fun DrawScope.drawDrive(w: Float, h: Float) {
    val s = w * 0.12f
    drawLine(GoogleColors.Yellow, Offset(w * 0.50f, h * 0.24f), Offset(w * 0.77f, h * 0.66f), s, StrokeCap.Round)
    drawLine(GoogleColors.Blue, Offset(w * 0.23f, h * 0.66f), Offset(w * 0.77f, h * 0.66f), s, StrokeCap.Round)
    drawLine(GoogleColors.Green, Offset(w * 0.50f, h * 0.24f), Offset(w * 0.23f, h * 0.66f), s, StrokeCap.Round)
}

private fun DrawScope.drawPhotos(w: Float, h: Float) {
    val cx = w / 2f
    val cy = h / 2f
    val pr = w * 0.15f
    drawCircle(GoogleColors.Yellow, pr, Offset(cx - pr * 0.9f, cy))
    drawCircle(GoogleColors.Red, pr, Offset(cx, cy - pr * 0.9f))
    drawCircle(GoogleColors.Blue, pr, Offset(cx + pr * 0.9f, cy))
    drawCircle(GoogleColors.Green, pr, Offset(cx, cy + pr * 0.9f))
}

private fun DrawScope.drawAndroid(w: Float, h: Float) {
    val green = Color(0xFF3DDC84)
    val cx = w / 2f
    // Antennae
    drawLine(green, Offset(w * 0.36f, h * 0.37f), Offset(w * 0.28f, h * 0.24f), w * 0.06f, StrokeCap.Round)
    drawLine(green, Offset(w * 0.64f, h * 0.37f), Offset(w * 0.72f, h * 0.24f), w * 0.06f, StrokeCap.Round)
    // Head dome
    drawArc(
        color = green,
        startAngle = 180f,
        sweepAngle = 180f,
        useCenter = true,
        topLeft = Offset(w * 0.20f, h * 0.34f),
        size = Size(w * 0.60f, h * 0.54f)
    )
    // Eyes
    drawCircle(Color(0xFF0E1A12), radius = w * 0.05f, center = Offset(cx - w * 0.12f, h * 0.51f))
    drawCircle(Color(0xFF0E1A12), radius = w * 0.05f, center = Offset(cx + w * 0.12f, h * 0.51f))
}

private fun DrawScope.drawPixelPhone(w: Float, h: Float) {
    drawRoundRect(
        color = GoogleColors.Blue,
        topLeft = Offset(w * 0.30f, h * 0.17f),
        size = Size(w * 0.40f, h * 0.66f),
        cornerRadius = CornerRadius(w * 0.08f, w * 0.08f),
        style = Stroke(width = w * 0.08f)
    )
    // Camera bar
    drawLine(
        color = GoogleColors.Yellow,
        start = Offset(w * 0.33f, h * 0.33f),
        end = Offset(w * 0.67f, h * 0.33f),
        strokeWidth = w * 0.08f
    )
    drawCircle(Color.White, w * 0.04f, Offset(w * 0.50f, h * 0.72f))
}

private fun DrawScope.drawPixelWatch(w: Float, h: Float) {
    // Straps
    drawRoundRect(
        color = GoogleColors.Yellow.copy(alpha = 0.75f),
        topLeft = Offset(w * 0.37f, h * 0.12f),
        size = Size(w * 0.26f, h * 0.76f),
        cornerRadius = CornerRadius(w * 0.06f, w * 0.06f)
    )
    // Dome dial
    drawCircle(Color(0xFF1A1D24), radius = w * 0.26f, center = Offset(w / 2f, h / 2f))
    drawCircle(
        color = GoogleColors.Yellow,
        radius = w * 0.26f,
        center = Offset(w / 2f, h / 2f),
        style = Stroke(width = w * 0.07f)
    )
    // Hands
    drawLine(Color.White, Offset(w / 2f, h / 2f), Offset(w / 2f, h * 0.35f), w * 0.055f, StrokeCap.Round)
    drawLine(GoogleColors.Blue, Offset(w / 2f, h / 2f), Offset(w * 0.61f, h * 0.55f), w * 0.055f, StrokeCap.Round)
}

private fun DrawScope.drawCloud(w: Float, h: Float) {
    val c = GoogleColors.Blue
    drawCircle(c, w * 0.16f, Offset(w * 0.35f, h * 0.56f))
    drawCircle(c, w * 0.21f, Offset(w * 0.52f, h * 0.44f))
    drawCircle(c, w * 0.14f, Offset(w * 0.68f, h * 0.58f))
    drawRoundRect(
        color = c,
        topLeft = Offset(w * 0.26f, h * 0.52f),
        size = Size(w * 0.48f, h * 0.20f),
        cornerRadius = CornerRadius(w * 0.08f, w * 0.08f)
    )
}

private fun DrawScope.drawFiber(w: Float, h: Float) {
    val colors = listOf(GoogleColors.Green, GoogleColors.Blue, GoogleColors.Yellow)
    colors.forEachIndexed { idx, color ->
        val r = w * (0.14f + idx * 0.12f)
        drawArc(
            color = color,
            startAngle = -140f,
            sweepAngle = 100f,
            useCenter = false,
            topLeft = Offset(w / 2f - r, h * 0.72f - r),
            size = Size(r * 2f, r * 2f),
            style = Stroke(width = w * 0.075f, cap = StrokeCap.Round)
        )
    }
    drawCircle(GoogleColors.Red, radius = w * 0.065f, center = Offset(w / 2f, h * 0.70f))
}

private fun DrawScope.drawWaymo(w: Float, h: Float) {
    val mint = Color(0xFF00E89D)
    val path = Path().apply {
        moveTo(w * 0.20f, h * 0.34f)
        lineTo(w * 0.36f, h * 0.68f)
        lineTo(w * 0.50f, h * 0.42f)
        lineTo(w * 0.64f, h * 0.68f)
        lineTo(w * 0.80f, h * 0.34f)
    }
    drawPath(
        path = path,
        color = mint,
        style = Stroke(width = w * 0.10f, cap = StrokeCap.Round, join = StrokeJoin.Round)
    )
}

private fun DrawScope.drawWillow(w: Float, h: Float) {
    val cx = w / 2f
    val cy = h / 2f
    val grid = 3
    val step = w * 0.20f
    val start = cx - step
    for (r in 0 until grid) {
        for (c in 0 until grid) {
            val idx = (r * grid + c) % GoogleColors.Cycle.size
            val x = start + c * step
            val y = start + r * step
            drawCircle(
                color = GoogleColors.Cycle[idx],
                radius = w * 0.065f,
                center = Offset(x, y)
            )
        }
    }
    // Orbit ring
    val angle = 0.0
    val rx = w * 0.35f * cos(angle).toFloat()
    val ry = h * 0.35f * sin(angle + PI / 2).toFloat()
    drawOval(
        color = Color.White.copy(alpha = 0.55f),
        topLeft = Offset(cx - rx, cy - ry * 0.5f),
        size = Size(rx * 2f, ry),
        style = Stroke(width = w * 0.04f)
    )
}
