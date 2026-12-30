# Cookie Mod Menu v3.0 (Steam)

An upgraded **TokyoNight-Sapphire** dark-themed in-game Mod Menu for the Steam version of **Cookie Clicker** (`v2.053`).

## What's New in v3.0

- **TokyoNight-Sapphire Dark Theme**: Crisp dark surfaces (`#161822` / `#1e2230`) with `#7dcfff` accents, translucent status badges, and resize-clamped draggable panel.
- **Expanded Live HUD Strip**: Cookies, CpS, Sugar Lumps, Heavenly Chips, Next Golden Cookie timer, Active Buffs count, **Magic (`cur/max`)**, **Wrinklers (`active/max` + stored cookies)**, and a live **Combo Ready** indicator.
- **Smart Auto-Trading & Live Stock Market Table**: Mode-aware trader reads real-time stock trends (*Stable*, *Slow Rise*, *Slow Fall*, *Fast Rise*, *Fast Fall*, *Chaotic*)—avoids buying during Fast Fall and sells on peaks or reversals—plus a live portfolio table with 1-click **Buy** / **Sell** per stock.
- **5-Cast Season-Aware FtHoF Predictor & Auto-Cast**: Shows both **Off-Season** and **On-Season (Easter/Valentine's)** outcomes for the next 5 casts, current Golden Cookie backfire penalty, and optional **Auto-Cast FtHoF (Good Outcomes Only)**.
- **Combo Launcher**: 1-click **Frenzy + Building Special + Click Frenzy** and **Mega God Combo** launchers in **Spawners & Buffs**.
- **Garden Upgrades**: Live plot/mature/freeze status bar, **Soil Selector**, **Auto-Freeze When Mature**, and improved mature-only wrinkler ring check.
- **Smart Number Parser & Bank Reserve**: Enter values like `1.5Qa`, `250B`, `12T`, `2e18`, or `500,000`; keep a configurable **CpS Bank Reserve** (e.g., 120s/6000s for Lucky) when Auto-Buying.
- **Presets, Config Export/Import, Key Capture & Activity Log**: 1-click *Idle Chill*, *Combo Hunter*, and *Full Auto* presets, JSON config export/import, press-any-key hotkey capture, `Esc`-clears-search-first, and a rolling **Activity Log**.

## Installation

```bash
./install.sh
```

To uninstall:

```bash
./install.sh --uninstall
```

Launch **Cookie Clicker** on Steam and click **Mod Menu** (top-left) or press **`F8`** (`Esc` clears search or closes).

> **Note on Steam Achievements:** Like other gameplay-altering Steam mods, `AllowSteamAchievs` is not enabled in `info.txt`, so Steam achievements are paused while this mod is active.
