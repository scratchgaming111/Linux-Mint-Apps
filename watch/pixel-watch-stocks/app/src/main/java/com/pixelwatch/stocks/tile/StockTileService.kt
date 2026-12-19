package com.pixelwatch.stocks.tile

import androidx.wear.protolayout.ActionBuilders
import androidx.wear.protolayout.ColorBuilders.argb
import androidx.wear.protolayout.DimensionBuilders.dp
import androidx.wear.protolayout.DimensionBuilders.expand
import androidx.wear.protolayout.DimensionBuilders.sp
import androidx.wear.protolayout.LayoutElementBuilders
import androidx.wear.protolayout.ModifiersBuilders
import androidx.wear.protolayout.ResourceBuilders
import androidx.wear.protolayout.TimelineBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.TileBuilders
import androidx.wear.tiles.TileService
import com.google.common.util.concurrent.ListenableFuture
import com.pixelwatch.stocks.BuildConfig
import com.pixelwatch.stocks.MainActivity
import com.pixelwatch.stocks.data.MarketStatus
import com.pixelwatch.stocks.data.StockQuote
import com.pixelwatch.stocks.data.StockRepository
import com.pixelwatch.stocks.ui.Formatters
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.guava.future

private const val RESOURCES_VERSION = "1"

class StockTileService : TileService() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onTileRequest(
        requestParams: RequestBuilders.TileRequest
    ): ListenableFuture<TileBuilders.Tile> = serviceScope.future {
        val repo = StockRepository.getInstance(applicationContext)
        val quotes = runCatching { repo.refreshTopForTile(limit = 2) }
            .getOrElse { repo.fetchSnapshotForTileBlocking().take(2) }
        val marketStatus = repo.uiState.value.marketStatus

        val layout = buildTileLayout(quotes, marketStatus)

        TileBuilders.Tile.Builder()
            .setResourcesVersion(RESOURCES_VERSION)
            .setFreshnessIntervalMillis(BuildConfig.POLL_INTERVAL_SECONDS * 1000L)
            .setTileTimeline(
                TimelineBuilders.Timeline.Builder()
                    .addTimelineEntry(
                        TimelineBuilders.TimelineEntry.Builder()
                            .setLayout(
                                LayoutElementBuilders.Layout.Builder()
                                    .setRoot(layout)
                                    .build()
                            )
                            .build()
                    )
                    .build()
            )
            .build()
    }

    override fun onTileResourcesRequest(
        requestParams: RequestBuilders.ResourcesRequest
    ): ListenableFuture<ResourceBuilders.Resources> = serviceScope.future {
        ResourceBuilders.Resources.Builder()
            .setVersion(RESOURCES_VERSION)
            .build()
    }

    override fun onDestroy() {
        serviceScope.cancel()
        super.onDestroy()
    }

    private fun buildTileLayout(
        quotes: List<StockQuote>,
        marketStatus: MarketStatus?
    ): LayoutElementBuilders.LayoutElement {
        val openAppClickable = ModifiersBuilders.Clickable.Builder()
            .setId("open_app")
            .setOnClick(
                ActionBuilders.LaunchAction.Builder()
                    .setAndroidActivity(
                        ActionBuilders.AndroidActivity.Builder()
                            .setPackageName(packageName)
                            .setClassName(MainActivity::class.java.name)
                            .build()
                    )
                    .build()
            )
            .build()

        val column = LayoutElementBuilders.Column.Builder()
            .setWidth(expand())
            .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER)

        val sourceLabel = quotes.firstOrNull()?.source?.shortBadge ?: "LIVE"
        column.addContent(
            LayoutElementBuilders.Text.Builder()
                .setText("STOCKS • $sourceLabel")
                .setFontStyle(
                    LayoutElementBuilders.FontStyle.Builder()
                        .setSize(sp(11f))
                        .setWeight(LayoutElementBuilders.FONT_WEIGHT_BOLD)
                        .setColor(argb(0xFF8A99AD.toInt()))
                        .build()
                )
                .build()
        )

        if (marketStatus != null) {
            val statusColor = if (marketStatus.isOpen) 0xFF00E676.toInt() else 0xFFB0BEC5.toInt()
            column.addContent(
                LayoutElementBuilders.Spacer.Builder().setHeight(dp(3f)).build()
            )
            column.addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText("${marketStatus.sessionLabel} • ${marketStatus.detailLabel}")
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(sp(10f))
                            .setWeight(LayoutElementBuilders.FONT_WEIGHT_BOLD)
                            .setColor(argb(statusColor))
                            .build()
                    )
                    .build()
            )
        }

        column.addContent(
            LayoutElementBuilders.Spacer.Builder().setHeight(dp(8f)).build()
        )

        if (quotes.isEmpty()) {
            column.addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText("Tap to load live stocks")
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(sp(13f))
                            .setColor(argb(0xFFFFFFFF.toInt()))
                            .build()
                    )
                    .build()
            )
        } else {
            quotes.forEach { quote ->
                column.addContent(buildQuoteRow(quote))
                column.addContent(
                    LayoutElementBuilders.Spacer.Builder().setHeight(dp(6f)).build()
                )
            }
        }

        return LayoutElementBuilders.Box.Builder()
            .setWidth(expand())
            .setHeight(expand())
            .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER)
            .setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .setModifiers(
                ModifiersBuilders.Modifiers.Builder()
                    .setClickable(openAppClickable)
                    .setBackground(
                        ModifiersBuilders.Background.Builder()
                            .setColor(argb(0xFF000000.toInt()))
                            .build()
                    )
                    .setPadding(
                        ModifiersBuilders.Padding.Builder()
                            .setStart(dp(18f))
                            .setEnd(dp(18f))
                            .setTop(dp(18f))
                            .setBottom(dp(18f))
                            .build()
                    )
                    .build()
            )
            .addContent(column.build())
            .build()
    }

    private fun buildQuoteRow(quote: StockQuote): LayoutElementBuilders.LayoutElement {
        val pctColor = if (quote.isPositive) 0xFF00E676.toInt() else 0xFFFF5252.toInt()
        return LayoutElementBuilders.Row.Builder()
            .setWidth(expand())
            .setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
            .setModifiers(
                ModifiersBuilders.Modifiers.Builder()
                    .setBackground(
                        ModifiersBuilders.Background.Builder()
                            .setColor(argb(0xFF141922.toInt()))
                            .setCorner(
                                ModifiersBuilders.Corner.Builder()
                                    .setRadius(dp(12f))
                                    .build()
                            )
                            .build()
                    )
                    .setPadding(
                        ModifiersBuilders.Padding.Builder()
                            .setStart(dp(12f))
                            .setEnd(dp(12f))
                            .setTop(dp(8f))
                            .setBottom(dp(8f))
                            .build()
                    )
                    .build()
            )
            .addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText(quote.symbol)
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(sp(13f))
                            .setWeight(LayoutElementBuilders.FONT_WEIGHT_BOLD)
                            .setColor(argb(0xFFFFFFFF.toInt()))
                            .build()
                    )
                    .build()
            )
            .addContent(
                LayoutElementBuilders.Spacer.Builder().setWidth(expand()).build()
            )
            .addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText(Formatters.formatPrice(quote.price))
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(sp(13f))
                            .setColor(argb(0xFFE0E6ED.toInt()))
                            .build()
                    )
                    .build()
            )
            .addContent(
                LayoutElementBuilders.Spacer.Builder().setWidth(dp(6f)).build()
            )
            .addContent(
                LayoutElementBuilders.Text.Builder()
                    .setText(Formatters.formatPercent(quote.changePercent))
                    .setFontStyle(
                        LayoutElementBuilders.FontStyle.Builder()
                            .setSize(sp(11f))
                            .setWeight(LayoutElementBuilders.FONT_WEIGHT_BOLD)
                            .setColor(argb(pctColor))
                            .build()
                    )
                    .build()
            )
            .build()
    }
}
