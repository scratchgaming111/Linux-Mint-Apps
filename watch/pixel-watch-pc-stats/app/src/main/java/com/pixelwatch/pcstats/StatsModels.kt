package com.pixelwatch.pcstats

import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.roundToInt

data class ProcessStat(
    val name: String,
    val cpu: Float,
    val mem: Float,
    val memMb: Int? = null,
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
    val wifiTempC: Float?,
    val fanRpm: Int?,
    val gpuFreqMhz: Int?,
    val gpuMaxFreqMhz: Int?,
    val gpuActFreqMhz: Int?,
    val loadAvg: List<Float>,
    val ramPercent: Float,
    val ramUsedGb: Float,
    val ramTotalGb: Float,
    val swapPercent: Float,
    val diskPercent: Float,
    val diskUsedGb: Float,
    val diskTotalGb: Float,
    val diskFreeGb: Float?,
    val netIface: String?,
    val netRxBps: Long,
    val netTxBps: Long,
    val wifiSignalDbm: Int?,
    val wifiBitrateMbps: Float?,
    val batteryPercent: Int?,
    val batteryPlugged: Boolean?,
    val batteryStatus: String,
    val batteryWatts: Float?,
    val batteryEtaMin: Int?,
    val batteryHealthPct: Float?,
    val batteryCycles: Int?,
    val batteryChargeLimit: Int?,
    val processCount: Int,
    val topCpu: List<ProcessStat>,
    val topMem: List<ProcessStat>,
    val uptimeSeconds: Long,
    val serverCpuHistory: List<Float> = emptyList(),
    val serverRamHistory: List<Float> = emptyList(),
    val serverNetRxHistory: List<Float> = emptyList(),
    val serverNetTxHistory: List<Float> = emptyList(),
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
                wifiTempC = obj.optDoubleOrNull("wifi_temp_c")?.toFloat(),
                fanRpm = obj.optIntOrNull("fan_rpm"),
                gpuFreqMhz = obj.optIntOrNull("gpu_freq_mhz"),
                gpuMaxFreqMhz = obj.optIntOrNull("gpu_max_freq_mhz"),
                gpuActFreqMhz = obj.optIntOrNull("gpu_act_freq_mhz"),
                loadAvg = obj.optJSONArray("load_avg").toFloatList(),
                ramPercent = obj.optDouble("ram_percent", 0.0).toFloat().coerceIn(0f, 100f),
                ramUsedGb = obj.optDouble("ram_used_gb", 0.0).toFloat(),
                ramTotalGb = obj.optDouble("ram_total_gb", 0.0).toFloat(),
                swapPercent = obj.optDouble("swap_percent", 0.0).toFloat().coerceIn(0f, 100f),
                diskPercent = obj.optDouble("disk_percent", 0.0).toFloat().coerceIn(0f, 100f),
                diskUsedGb = obj.optDouble("disk_used_gb", 0.0).toFloat(),
                diskTotalGb = obj.optDouble("disk_total_gb", 0.0).toFloat(),
                diskFreeGb = obj.optDoubleOrNull("disk_free_gb")?.toFloat(),
                netIface = obj.optStringOrNull("net_iface"),
                netRxBps = obj.optLong("net_rx_bps", 0L).coerceAtLeast(0L),
                netTxBps = obj.optLong("net_tx_bps", 0L).coerceAtLeast(0L),
                wifiSignalDbm = obj.optIntOrNull("wifi_signal_dbm"),
                wifiBitrateMbps = obj.optDoubleOrNull("wifi_bitrate_mbps")?.toFloat(),
                batteryPercent = obj.optIntOrNull("battery_percent")?.coerceIn(0, 100),
                batteryPlugged = obj.optBooleanOrNull("battery_plugged"),
                batteryStatus = obj.optString("battery_status", "Unknown"),
                batteryWatts = obj.optDoubleOrNull("battery_watts")?.toFloat(),
                batteryEtaMin = obj.optIntOrNull("battery_eta_min"),
                batteryHealthPct = obj.optDoubleOrNull("battery_health_pct")?.toFloat(),
                batteryCycles = obj.optIntOrNull("battery_cycles"),
                batteryChargeLimit = obj.optIntOrNull("battery_charge_limit"),
                processCount = obj.optInt("process_count", 0),
                topCpu = obj.optJSONArray("top_cpu").toProcessList(),
                topMem = obj.optJSONArray("top_mem").toProcessList(),
                uptimeSeconds = obj.optLong("uptime_seconds", 0L),
                serverCpuHistory = obj.optJSONArray("cpu_history").toFloatList(),
                serverRamHistory = obj.optJSONArray("ram_history").toFloatList(),
                serverNetRxHistory = obj.optJSONArray("net_rx_history").toFloatList(),
                serverNetTxHistory = obj.optJSONArray("net_tx_history").toFloatList(),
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
    val alertsEnabled: Boolean = false,
    val connection: ConnectionState = ConnectionState.CONNECTING,
    val stats: PcStats? = null,
    val cpuHistory: List<Float> = emptyList(),
    val ramHistory: List<Float> = emptyList(),
    val netRxHistory: List<Float> = emptyList(),
    val netTxHistory: List<Float> = emptyList(),
    val peakCpuPercent: Float = 0f,
    val peakCpuTempC: Float? = null,
    val latencyMs: Long? = null,
    val lastSuccessMs: Long? = null,
    val consecutiveFailures: Int = 0,
    val errorMessage: String? = null,
    val isRefreshing: Boolean = false,
)

const val DEFAULT_HOST = "192.168.0.147:8765"
const val DEFAULT_INTERVAL_SECONDS = 2
const val MAX_HISTORY_POINTS = 30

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

fun validateHostInput(input: String): String? {
    val trimmed = input.trim()
        .removePrefix("http://")
        .removePrefix("https://")
        .substringBefore("/")
        .trim()
    if (trimmed.isEmpty()) return "Enter IP or hostname"
    if (trimmed.contains(" ")) return "No spaces allowed"
    val parts = trimmed.split(":")
    if (parts.size > 2 || parts[0].isBlank()) return "Invalid host"
    if (parts.size == 2) {
        val port = parts[1].toIntOrNull()
        if (port == null || port !in 1..65535) return "Port must be 1–65535"
    }
    return null
}

fun buildStatsUrl(host: String, includeHistory: Boolean = false): String {
    val base = "http://${normalizeHost(host)}/stats"
    return if (includeHistory) "$base?history=1" else base
}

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

fun formatAge(lastSuccessMs: Long?, nowMs: Long): String {
    if (lastSuccessMs == null || lastSuccessMs <= 0L) return ""
    val secs = ((nowMs - lastSuccessMs) / 1_000L).coerceAtLeast(0L)
    return when {
        secs < 60L -> "${secs}s ago"
        secs < 3_600L -> "${secs / 60L}m ago"
        else -> "${secs / 3_600L}h ago"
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

fun formatMb(mb: Int): String {
    return if (mb >= 1_024) {
        "${formatGb(mb / 1_024f)}G"
    } else {
        "${mb}M"
    }
}

fun formatBytesPerSec(bps: Long): String {
    val v = bps.coerceAtLeast(0L).toFloat()
    return when {
        v >= 10_485_760f -> "${(v / 1_048_576f).roundToInt()}M"
        v >= 1_048_576f -> "${formatGb(v / 1_048_576f)}M"
        v >= 1_024f -> "${(v / 1_024f).roundToInt()}K"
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
                    memMb = obj.optIntOrNull("mem_mb"),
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
