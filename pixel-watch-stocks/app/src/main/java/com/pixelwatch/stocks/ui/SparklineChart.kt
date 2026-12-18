package com.pixelwatch.stocks.ui

import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke

@Composable
fun SparklineChart(
    points: List<Double>,
    isPositive: Boolean,
    modifier: Modifier = Modifier,
    referencePrice: Double? = null,
    strokeWidthPx: Float = 3.5f
) {
    val lineColor = if (isPositive) Color(0xFF00E676) else Color(0xFFFF5252)

    Canvas(modifier = modifier) {
        if (points.size < 2) {
            // Flat center guide when only single tick available
            val y = size.height / 2f
            drawLine(
                color = lineColor.copy(alpha = 0.45f),
                start = Offset(0f, y),
                end = Offset(size.width, y),
                strokeWidth = 2f
            )
            return@Canvas
        }

        val allValues = if (referencePrice != null && referencePrice > 0.0) {
            points + referencePrice
        } else {
            points
        }
        val minVal = allValues.minOrNull() ?: return@Canvas
        val maxVal = allValues.maxOrNull() ?: return@Canvas
        val range = (maxVal - minVal).takeIf { it > 1e-6 } ?: 1.0

        val padY = size.height * 0.1f
        val drawHeight = (size.height - padY * 2f).coerceAtLeast(1f)
        val stepX = size.width / (points.size - 1).coerceAtLeast(1)

        fun yFor(value: Double): Float {
            val normalized = ((value - minVal) / range).toFloat().coerceIn(0f, 1f)
            return size.height - padY - (normalized * drawHeight)
        }

        if (referencePrice != null && referencePrice > 0.0) {
            val refY = yFor(referencePrice)
            drawLine(
                color = Color.White.copy(alpha = 0.22f),
                start = Offset(0f, refY),
                end = Offset(size.width, refY),
                strokeWidth = 1.5f,
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f), 0f)
            )
        }

        val linePath = Path()
        val fillPath = Path()
        points.forEachIndexed { index, value ->
            val x = index * stepX
            val y = yFor(value)
            if (index == 0) {
                linePath.moveTo(x, y)
                fillPath.moveTo(x, size.height)
                fillPath.lineTo(x, y)
            } else {
                linePath.lineTo(x, y)
                fillPath.lineTo(x, y)
            }
        }
        fillPath.lineTo((points.size - 1) * stepX, size.height)
        fillPath.close()

        drawPath(
            path = fillPath,
            brush = Brush.verticalGradient(
                colors = listOf(lineColor.copy(alpha = 0.28f), Color.Transparent)
            )
        )
        drawPath(
            path = linePath,
            color = lineColor,
            style = Stroke(
                width = strokeWidthPx,
                cap = StrokeCap.Round,
                join = StrokeJoin.Round
            )
        )
    }
}
