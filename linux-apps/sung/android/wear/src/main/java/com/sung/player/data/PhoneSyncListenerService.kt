package com.sung.player.data

import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * Receives live playback state updates pushed by Sung Android over Wearable Data Layer.
 */
class PhoneSyncListenerService : WearableListenerService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onDataChanged(dataEvents: DataEventBuffer) {
        val client = Wearable.getDataClient(applicationContext)
        for (event in dataEvents) {
            if (event.type == DataEvent.TYPE_CHANGED && event.dataItem.uri.path == NowPlayingRepository.PATH_NOW_PLAYING) {
                val mapItem = DataMapItem.fromDataItem(event.dataItem)
                scope.launch {
                    val state = NowPlayingRepository.fromDataMap(client, mapItem)
                    NowPlayingRepository.updateFromPhone(applicationContext, state)
                }
            }
        }
    }
}
