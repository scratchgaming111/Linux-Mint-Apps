package com.pixelwatch.googleclicker.game

enum class UpgradeType {
    TAP,
    IDLE
}

enum class ProductIcon {
    SEARCH,
    CHROME,
    GEMINI,
    DEEPMIND,
    GMAIL,
    MAPS,
    YOUTUBE,
    DRIVE,
    PHOTOS,
    ANDROID,
    PIXEL_PHONE,
    PIXEL_WATCH,
    CLOUD,
    FIBER,
    WAYMO,
    WILLOW
}

data class UpgradeDef(
    val id: String,
    val name: String,
    val tagline: String,
    val type: UpgradeType,
    val baseCost: Double,
    val effectPerLevel: Double,
    val costGrowth: Double = 1.15,
    val accentHex: Long,
    val icon: ProductIcon,
    val watchPackages: Set<String> = emptySet(),
    val alwaysOnWatch: Boolean = false
)

object UpgradeCatalog {
    val all: List<UpgradeDef> = listOf(
        // Tap Power Upgrades
        UpgradeDef(
            id = "search",
            name = "Search",
            tagline = "+1/tap",
            type = UpgradeType.TAP,
            baseCost = 15.0,
            effectPerLevel = 1.0,
            costGrowth = 1.18,
            accentHex = 0xFF4285F4,
            icon = ProductIcon.SEARCH,
            watchPackages = setOf("com.google.android.googlequicksearchbox")
        ),
        UpgradeDef(
            id = "chrome",
            name = "Chrome",
            tagline = "+5/tap",
            type = UpgradeType.TAP,
            baseCost = 120.0,
            effectPerLevel = 5.0,
            costGrowth = 1.18,
            accentHex = 0xFF34A853,
            icon = ProductIcon.CHROME,
            watchPackages = setOf("com.android.chrome")
        ),
        UpgradeDef(
            id = "gemini",
            name = "Gemini",
            tagline = "+25/tap",
            type = UpgradeType.TAP,
            baseCost = 950.0,
            effectPerLevel = 25.0,
            costGrowth = 1.18,
            accentHex = 0xFF8AB4F8,
            icon = ProductIcon.GEMINI,
            watchPackages = setOf(
                "com.google.android.apps.bard",
                "com.google.android.wearable.assistant"
            )
        ),
        UpgradeDef(
            id = "deepmind",
            name = "DeepMind",
            tagline = "+120/tap",
            type = UpgradeType.TAP,
            baseCost = 7_500.0,
            effectPerLevel = 120.0,
            costGrowth = 1.18,
            accentHex = 0xFFFBBC05,
            icon = ProductIcon.DEEPMIND
        ),

        // Idle Auto-Clicker Upgrades (all Google products)
        UpgradeDef(
            id = "gmail",
            name = "Gmail",
            tagline = "+1/s",
            type = UpgradeType.IDLE,
            baseCost = 25.0,
            effectPerLevel = 1.0,
            accentHex = 0xFFEA4335,
            icon = ProductIcon.GMAIL,
            watchPackages = setOf("com.google.android.gm")
        ),
        UpgradeDef(
            id = "maps",
            name = "Maps",
            tagline = "+5/s",
            type = UpgradeType.IDLE,
            baseCost = 150.0,
            effectPerLevel = 5.0,
            accentHex = 0xFF34A853,
            icon = ProductIcon.MAPS,
            watchPackages = setOf("com.google.android.apps.maps")
        ),
        UpgradeDef(
            id = "youtube",
            name = "YouTube",
            tagline = "+18/s",
            type = UpgradeType.IDLE,
            baseCost = 750.0,
            effectPerLevel = 18.0,
            accentHex = 0xFFFF0033,
            icon = ProductIcon.YOUTUBE,
            watchPackages = setOf(
                "com.google.android.youtube",
                "com.google.android.apps.youtube.music"
            )
        ),
        UpgradeDef(
            id = "drive",
            name = "Drive",
            tagline = "+60/s",
            type = UpgradeType.IDLE,
            baseCost = 3_000.0,
            effectPerLevel = 60.0,
            accentHex = 0xFF4285F4,
            icon = ProductIcon.DRIVE,
            watchPackages = setOf("com.google.android.apps.docs")
        ),
        UpgradeDef(
            id = "photos",
            name = "Photos",
            tagline = "+200/s",
            type = UpgradeType.IDLE,
            baseCost = 12_000.0,
            effectPerLevel = 200.0,
            accentHex = 0xFFFBBC05,
            icon = ProductIcon.PHOTOS,
            watchPackages = setOf("com.google.android.apps.photos")
        ),
        UpgradeDef(
            id = "android",
            name = "Android",
            tagline = "+650/s",
            type = UpgradeType.IDLE,
            baseCost = 45_000.0,
            effectPerLevel = 650.0,
            accentHex = 0xFF3DDC84,
            icon = ProductIcon.ANDROID,
            alwaysOnWatch = true
        ),
        UpgradeDef(
            id = "pixel",
            name = "Pixel Phone",
            tagline = "+2.2K/s",
            type = UpgradeType.IDLE,
            baseCost = 180_000.0,
            effectPerLevel = 2_200.0,
            accentHex = 0xFF4285F4,
            icon = ProductIcon.PIXEL_PHONE,
            watchPackages = setOf(
                "com.google.android.GoogleCamera",
                "com.google.android.apps.recorder"
            )
        ),
        UpgradeDef(
            id = "pixel_watch",
            name = "Pixel Watch",
            tagline = "+7.5K/s",
            type = UpgradeType.IDLE,
            baseCost = 750_000.0,
            effectPerLevel = 7_500.0,
            accentHex = 0xFFFBBC05,
            icon = ProductIcon.PIXEL_WATCH,
            alwaysOnWatch = true
        ),
        UpgradeDef(
            id = "cloud",
            name = "Cloud",
            tagline = "+25K/s",
            type = UpgradeType.IDLE,
            baseCost = 3_000_000.0,
            effectPerLevel = 25_000.0,
            accentHex = 0xFF4285F4,
            icon = ProductIcon.CLOUD
        ),
        UpgradeDef(
            id = "fiber",
            name = "Fiber",
            tagline = "+90K/s",
            type = UpgradeType.IDLE,
            baseCost = 12_000_000.0,
            effectPerLevel = 90_000.0,
            accentHex = 0xFF34A853,
            icon = ProductIcon.FIBER
        ),
        UpgradeDef(
            id = "waymo",
            name = "Waymo",
            tagline = "+320K/s",
            type = UpgradeType.IDLE,
            baseCost = 50_000_000.0,
            effectPerLevel = 320_000.0,
            accentHex = 0xFF00E89D,
            icon = ProductIcon.WAYMO
        ),
        UpgradeDef(
            id = "willow",
            name = "Willow",
            tagline = "+1.2M/s",
            type = UpgradeType.IDLE,
            baseCost = 220_000_000.0,
            effectPerLevel = 1_200_000.0,
            accentHex = 0xFFEA4335,
            icon = ProductIcon.WILLOW
        )
    )

    val tapUpgrades: List<UpgradeDef> = all.filter { it.type == UpgradeType.TAP }
    val idleUpgrades: List<UpgradeDef> = all.filter { it.type == UpgradeType.IDLE }

    fun findById(id: String): UpgradeDef? = all.firstOrNull { it.id == id }
}
