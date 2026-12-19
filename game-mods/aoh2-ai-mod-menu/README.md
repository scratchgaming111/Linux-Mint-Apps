# Age of History II — Ins (Fn+Del) AI Mod Menu (Single Player)

An in-game **Ins (Fn+Del)** overlay Mod Menu with a **preloaded AI assistant** (`agy` / Gemini) for the single-player Steam version of **Age of History II**.

## What It Does

- **In-Game Live Bridge (`AoC2.jar` / `AoC2.exe` + `mod_bridge.js`)**: Starts a local HTTP bridge (`127.0.0.1:47202`) inside the game's JVM so changes apply **live while playing** without restarting or reloading saves. Preserves untouched `.orig` backups.
- **Press `Ins` (`Fn+Del`) in Game**: Opens the always-on-top Mod Menu over Age of History II (press `Ins` / `Fn+Del` or `Esc` to return to the game).
- **Preloaded AI Assistant**: Ask in plain English—e.g.:
  - *"Give me 50,000 gold and 50 movement points"*
  - *"Max out happiness, economy, and level 3 buildings in my selected province"*
  - *"Inspect France and make them my vassal"*
  - *"Read game/Governments.json and tell me what Fascism modifies"*
- **One-Click "Let AI Do Everything" (Round-Start Autopilot)**: Click **Let AI Do Everything** once (before or after starting a round). As soon as the campaign/round starts (and optionally each new turn), the AI automatically manages treasury, points, tech, golden ages, provinces, buildings, armies, and diplomacy within the Mod Menu.
- **Quick Cheats, Province & Civ Editor, and Backups**: 1-click resource/empire cheats, live province/diplomacy editor, automatic backups, and **Undo Last Change**.

## Install & Use

```bash
chmod +x install.sh
./install.sh
```

1. Launch **AoH2 AI Mod Menu** from your **Projects** desktop menu or run `aoh2-mod-menu` (or `aoh2-mod-menu --hidden` to start in the tray).
2. Click **Launch AoH2** (or start Age of History II from Steam).
3. Press **`Ins`** (`Fn+Del`) anytime in game to open the AI Mod Menu!
   *(Tip: Under the **Game Files & Backups** tab, you can click **Switch AoH2 to Windowed Mode** if Steam fullscreen hides floating windows on your desktop.)*

## Uninstall

```bash
./install.sh --uninstall
```
