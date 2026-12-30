# Age of History II — Ins (Fn+Del) AI Mod Menu v2.0 (Single Player)

An in-game **Ins (Fn+Del)** overlay Mod Menu with a **preloaded AI assistant** (`agy` / Gemini) for the single-player Steam version of **Age of History II**, styled with the workspace **TokyoNight-Sapphire** dark theme.

## What's New in v2.0

- **TokyoNight-Sapphire Dark UI**: Updated colors, scrollbars, cards, and translucent status badges (`#161822` / `#1e2230` / `#7dcfff`).
- **Live Bridge v2.0 & Health Check**: Reports `bridgeVersion`, empire totals (**Pop, Econ, Army, Provinces, Wars**), and **RTS Pause/Speed** state; warns cleanly if an older patched bridge is running.
- **Universal Undo (`Undo (N)`)**: Works across AI edits, Quick Cheats, Province Editor, Diplomacy (`set_relation`, `set_vassal`, `free_vassal`, `annex_civ`), RTS state, and `bulk_civ_provinces` (up to 150 provinces).
- **Real-Time (RTS) Controls**: Pause/Resume RTS and jump straight to Speed `1`–`5` from **Quick Cheats**.
- **AI Strategy Presets & JSON Repair**: Pick from *Balanced Growth*, *Peaceful Economy*, *World Conquest*, *Tech Rush*, or *Defensive Fortress*, plus automatic 1-time JSON repair retry if an AI reply has formatting errors.
- **Game Files Filter & JSON Validation**: Live search/filter box for `AoCII/` files, JSON syntax validation before saving, and `config.ini` updates that preserve `ANTIALIASING`/`VSYNC`.
- **Province Focus**: Click **Select on Map** in **Province & Civ Editor** to highlight the loaded province directly in AoH2.
- **Non-Blocking Polling & Safe Steam Launch**: Off-thread peace auto-reject sync and Steam/Flatpak launch fallback.

## Install & Use

```bash
chmod +x install.sh
./install.sh
```

1. Launch **AoH2 AI Mod Menu** from your **Projects** desktop menu or run `aoh2-mod-menu` (or `aoh2-mod-menu --hidden` to start in the tray).
2. Click **Launch AoH2** (or start Age of History II from Steam).
3. Press **`Ins`** (`Fn+Del`) or **`Ctrl+Shift+M`** anytime in game to open the AI Mod Menu!
   *(Tip: Under **Game Files & Backups**, click **Switch AoH2 to Windowed Mode** if fullscreen hides floating windows on your desktop.)*

## Uninstall

```bash
./install.sh --uninstall
```
