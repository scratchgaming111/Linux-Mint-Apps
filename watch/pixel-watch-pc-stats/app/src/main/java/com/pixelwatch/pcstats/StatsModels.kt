package com.pixelwatch.pcstats

import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.roundToInt

data class ProcessStat(
    val name: String,
    val cpu: Float,
    val mem: Float,
)

data class PcStats(
    val version: Int,
    val hostname: String,
    val ip: String?,
    val timestamp: Long,
    val cpuPercent: Float,
    val cpuPerCore: List<Float>,
    val cpuCores: Int,
    val cpuFreqGhz: Float?,
    val cpuTempC: Float?,
    val nvmeTempC: Float?,
    val fanRpm: Int?,
    val loadAvg: List<Float>,
    val ramPercent: Float,
    val ramUsedGb: Float,
    val ramTotalGb: Float,
    val swapPercent: Float,
    val diskPercent: Float,
    val diskUsedGb: Float,
    val diskTotalGb: Float,
    val netIface: String?,
    val netRxBps: Long,
    val netTxBps: Long,
    val batteryPercent: Int?,
    val batteryPlugged: Boolean?,
    val batteryStatus: String,
    val batteryWatts: Float?,
    val batteryEtaMin: Int?,
    val processCount: Int,
    val topCpu: List<ProcessStat>,
    val topMem: List<ProcessStat>,
    val uptimeSeconds: Long,
) {
    companion object {
        fun fromJson(raw: String): PcStats {
            val obj = JSONObject(raw)
            return PcStats(
                version = obj.optInt("version", 1),
                hostname = obj.optString("hostname", "Linux").ifBlank { "Linux" },
                ip = obj.optStringOrNull("ip"),
                timestamp = obj.optLong("timestamp", 0L),
                cpuPercent = obj.optDouble("cpu_percent", 0.0).toFloat().coerceIn(0f, 100f),
                cpuPerCore = obj.optJSONArray("cpu_per_core").toFloatList(),
                cpuCores = obj.optInt("cpu_cores", 0),
                cpuFreqGhz = obj.optDoubleOrNull("cpu_freq_ghz")?.toFloat(),
                cpuTempC = obj.optDoubleOrNull("cpu_temp_c")?.toFloat(),
                nvmeTempC = obj.optDoubleOrNull("nvme_temp_c")?.toFloat(),
                fanRpm = obj.optIntOrNull("fan_rpm"),
                loadAvg = obj.optJSONArray("load_avg").toFloatList(),
                ramPercent = obj.optDouble("ram_percent", 0.0).toFloat().coerceIn(0f, 100f),
                ramUsedGb = obj.optDouble("ram_used_gb", 0.0).toFloat(),
                ramTotalGb = obj.optDouble("ram_total_gb", 0.0).toFloat(),
                swapPercent = obj.optDouble("swap_percent", 0.0).toFloat().coerceIn(0f, 100f),
                diskPercent = obj.optDouble("disk_percent", 0.0).toFloat().coerceIn(0f, 100f),
                diskUsedGb = obj.optDouble("disk_used_gb", 0.0).toFloat(),
                diskTotalGb = obj.optDouble("disk_total_gb", 0.0).toFloat(),
                netIface = obj.optStringOrNull("net_iface"),
                netRxBps = obj.optLong("net_rx_bps", 0L).coerceAtLeast(0L),
                netTxBps = obj.optLong("net_tx_bps", 0L).coerceAtLeast(0L),
                batteryPercent = obj.optIntOrNull("battery_percent")?.coerceIn(0, 100),
                batteryPlugged = obj.optBooleanOrNull("battery_plugged"),
                batteryStatus = obj.optString("battery_status", "Unknown"),
                batteryWatts = obj.optDoubleOrNull("battery_watts")?.toFloat(),
                batteryEtaMin = obj.optIntOrNull("battery_eta_min"),
                processCount = obj.optInt("process_count", 0),
                topCpu = obj.optJSONArray("top_cpu").toProcessList(),
                topMem = obj.optJSONArray("top_mem").toProcessList(),
                uptimeSeconds = obj.optLong("uptime_seconds", 0L),
            )
        }
    }
}

data class FetchResult(
    val stats: PcStats,
    val latencyMs: Long,
)

enum class ConnectionState {
    CONNECTING,
    LIVE,
    OFFLINE,
}

data class StatsUiState(
    val host: String,
    val intervalSeconds: Int,
    val keepScreenOn: Boolean = false,
    val connection: ConnectionState = ConnectionState.CONNECTING,
    val stats: PcStats? = null,
    val cpuHistory: List<Float> = emptyList(),
    val ramHistory: List<Float> = emptyList(),
    val netRxHistory: List<Float> = emptyList(),
    val latencyMs: Long? = null,
    val lastSuccessMs: Long? = null,
    val errorMessage: String? = null,
    val isRefreshing: Boolean = false,
)

const val DEFAULT_HOST = "192.168.0.147:8765"
const val DEFAULT_INTERVAL_SECONDS = 2
const val MAX_HISTORY_POINTS = 28

fun normalizeHost(input: String): String {
    var cleaned = input.trim()
        .removePrefix("http://")
        .removePrefix("https://")
        .substringBefore("/")
        .trim()
    if (cleaned.isEmpty()) return DEFAULT_HOST
    if (!cleaned.contains(":")) {
        cleaned = "$cleaned:8765"
    }
    return cleaned
}

fun buildStatsUrl(host: String): String = "http://${normalizeHost(host)}/stats"

fun formatUptime(seconds: Long): String {
    if (seconds <= 0L) return "—"
    val days = seconds / 86_400
    val hours = (seconds % 86_400) / 3_600
    val minutes = (seconds % 3_600) / 60
    return when {
        days > 0 -> "${days}d ${hours}h"
        hours > 0 -> "${hours}h ${minutes}m"
        else -> "${minutes}m"
    }
}

fun formatEta(minutes: Int?): String? {
    if (minutes == null || minutes <= 0) return null
    val h = minutes / 60
    val m = minutes % 60
    return when {
        h > 0 && m > 0 -> "${h}h${m}m"
        h > 0 -> "${h}h"
        else -> "${m}m"
    }
}

fun formatGb(value: Float): String {
    val rounded = (value * 10f).roundToInt() / 10f
    return if (rounded % 1f == 0f) "${rounded.toInt()}" else "$rounded"
}

fun formatBytesPerSec(bps: Long): String {
    val v = bps.coerceAtLeast(0L).toFloat()
    return when {
        v >= 1_048_576f -> {
            val mb = (v / 1_048_576f * 10f).roundToInt() / 10f
            "${mb}M"
        }
        v >= 1_024f -> {
            val kb = (v / 1_024f).roundToInt()
            "${kb}K"
        }
        else -> "${v.toInt()}B"
    }
}

private fun JSONArray?.toFloatList(): List<Float> = buildList {
    if (this@toFloatList != null) {
        for (i in 0 until length()) {
            add(optDouble(i, 0.0).toFloat())
        }
    }
}

private fun JSONArray?.toProcessList(): List<ProcessStat> = buildList {
    if (this@toProcessList != null) {
        for (i in 0 until length()) {
            val obj = optJSONObject(i) ?: continue
            add(
                ProcessStat(
                    name = obj.optString("name", "proc"),
                    cpu = obj.optDouble("cpu", 0.0).toFloat().coerceIn(0f, 100f),
                    mem = obj.optDouble("mem", 0.0).toFloat().coerceIn(0f, 100f),
                )
            )
        }
    }
}

private fun JSONObject.optStringOrNull(key: String): String? {
    if (!has(key) || isNull(key)) return null
    val value = optString(key, "").trim()
    return value.ifEmpty { null }
}

private fun JSONObject.optDoubleOrNull(key: String): Double? {
    if (!has(key) || isNull(key)) return null
    val value = optDouble(key, Double.NaN)
    return if (value.isNaN()) null else value
}

private fun JSONObject.optIntOrNull(key: String): Int? {
    if (!has(key) || isNull(key)) return null
    return optInt(key)
}

private fun JSONObject.optBooleanOrNull(key: String): Boolean? {
    if (!has(key) || isNull(key)) return null
    return optBoolean(key)
}
