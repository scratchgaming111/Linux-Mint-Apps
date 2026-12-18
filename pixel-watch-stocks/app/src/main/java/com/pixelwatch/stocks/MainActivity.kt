package com.pixelwatch.stocks

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.navigation.SwipeDismissableNavHost
import androidx.wear.compose.navigation.composable
import androidx.wear.compose.navigation.rememberSwipeDismissableNavController
import com.pixelwatch.stocks.data.StockRepository
import com.pixelwatch.stocks.ui.AddTickerScreen
import com.pixelwatch.stocks.ui.SourcesScreen
import com.pixelwatch.stocks.ui.StockDetailScreen
import com.pixelwatch.stocks.ui.WatchlistScreen

class MainActivity : ComponentActivity() {

    private lateinit var repository: StockRepository

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        repository = StockRepository.getInstance(applicationContext)

        setContent {
            MaterialTheme {
                PixelWatchStocksApp(repository = repository)
            }
        }
    }

    override fun onStart() {
        super.onStart()
        repository.onAppForeground()
    }

    override fun onStop() {
        repository.onAppBackground()
        super.onStop()
    }
}

@Composable
private fun PixelWatchStocksApp(repository: StockRepository) {
    val navController = rememberSwipeDismissableNavController()
    val uiState by repository.uiState.collectAsStateWithLifecycle()

    SwipeDismissableNavHost(
        navController = navController,
        startDestination = "watchlist"
    ) {
        composable("watchlist") {
            WatchlistScreen(
                uiState = uiState,
                onSelectSymbol = { symbol ->
                    navController.navigate("detail/$symbol")
                },
                onAddClick = {
                    navController.navigate("add")
                },
                onSourcesClick = {
                    navController.navigate("sources")
                },
                onRefreshClick = {
                    repository.triggerRefresh()
                }
            )
        }

        composable("detail/{symbol}") { backStackEntry ->
            val symbol = backStackEntry.arguments?.getString("symbol").orEmpty()
            val quote = uiState.quotes[symbol]
            StockDetailScreen(
                symbol = symbol,
                quote = quote,
                canRemove = uiState.watchlist.size > 1,
                onRefreshClick = { repository.triggerRefresh() },
                onRemoveClick = {
                    repository.removeSymbol(symbol)
                    navController.popBackStack()
                }
            )
        }

        composable("add") {
            AddTickerScreen(
                existingSymbols = uiState.watchlist,
                onAddTicker = { ticker ->
                    repository.addSymbol(ticker)
                    navController.popBackStack()
                }
            )
        }

        composable("sources") {
            SourcesScreen(
                providers = uiState.providerHealth,
                webSocketState = uiState.webSocketState
            )
        }
    }
}
