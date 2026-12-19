package com.pixelwatch.googleclicker

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.wear.compose.navigation.SwipeDismissableNavHost
import androidx.wear.compose.navigation.composable
import androidx.wear.compose.navigation.rememberSwipeDismissableNavController
import com.pixelwatch.googleclicker.game.GameViewModel
import com.pixelwatch.googleclicker.ui.ClickerScreen
import com.pixelwatch.googleclicker.ui.ShopScreen

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            val viewModel: GameViewModel = viewModel()
            val state by viewModel.state.collectAsStateWithLifecycle()
            val offlineEarned by viewModel.offlineEarned.collectAsStateWithLifecycle()
            val navController = rememberSwipeDismissableNavController()
            val lifecycleOwner = LocalLifecycleOwner.current

            DisposableEffect(lifecycleOwner) {
                val observer = LifecycleEventObserver { _, event ->
                    when (event) {
                        Lifecycle.Event.ON_RESUME -> viewModel.onAppResumed()
                        Lifecycle.Event.ON_PAUSE -> viewModel.onAppPaused()
                        else -> Unit
                    }
                }
                lifecycleOwner.lifecycle.addObserver(observer)
                onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
            }

            SwipeDismissableNavHost(
                navController = navController,
                startDestination = ROUTE_CLICKER
            ) {
                composable(ROUTE_CLICKER) {
                    ClickerScreen(
                        state = state,
                        offlineEarned = offlineEarned,
                        onTap = { viewModel.onTap() },
                        onOpenShop = { navController.navigate(ROUTE_SHOP) },
                        onDismissOffline = { viewModel.dismissOfflineBanner() }
                    )
                }
                composable(ROUTE_SHOP) {
                    ShopScreen(
                        state = state,
                        onBuy = { id -> viewModel.buyUpgrade(id) },
                        onReset = { viewModel.resetGame() }
                    )
                }
            }
        }
    }

    companion object {
        private const val ROUTE_CLICKER = "clicker"
        private const val ROUTE_SHOP = "shop"
    }
}
