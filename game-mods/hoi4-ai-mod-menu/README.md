# Hearts of Iron IV — Ins (Fn+Del) AI Mod Menu (Single Player)

An always-on-top **Ins (`Fn+Del`) / `Ctrl+Shift+M`** overlay Mod Menu with a **built-in Gemini AI assistant** (`agy` CLI) **plus** a companion HOI4 mod for **Hearts of Iron IV (`v1.20.x`)**.

Built to bring the **AoH2 AI Mod Menu** experience to HOI4 — one-click tech, weapons, money/CIC balance, armies, factories, diplomacy, backups, and AI recommendations.

## Features

- **Built-in Gemini AI Assistant (`agy` CLI)**:
  - **One-Click "AI Recommend & Apply Everything"**: Inspects your chosen nation's real HOI4 history file, recommends the best tech/weapons/balance/factories/resources/armies/spirits setup, explains why, and executes it!
  - Ask in plain English, e.g.:
    - *"Research all tech and give me 100k rifles, 10k tanks, and 50k CIC bank"*
    - *"Spawn an elite balanced army group with tanks and motorized divisions"*
    - *"Recommend the best starting setup for Germany without changing anything yet"*
    - *"Search console docs for internationalmarket commands"*
- **One-Click Cheats Tab**:
  - **SUPER START** combo (All Tech + Special Projects + Mega Weapons + +50k CIC Bank + +2000 PP + +5M Manpower + XP/CP/Fuel/Nukes + Factories across empire + Resources + Cores + 24 Elite Divisions + all 4 Super Spirits!)
  - **Research**: `research all`, `sp_unlock_all`, `sp_research_all`, `research_fast`, `research_on_icon_click`, `sp_instant`
  - **Weapons & Equipment**: `ale`, verified v1.20 infantry/support/artillery/AA/AT/motorized/mechanized/tank/air/convoy/train packs
  - **Money Balance & Power**: `add_cic_bank` (`stonks`), `pp`, `manpower`, `xp`, `cp`, `fuel`, `st 100`, `ws 100`, `nukes`
  - **Armies & Factories**: Companion-mod scripted effects for 10 Infantry, 6 Armored Spearhead, 8 Motorized, or Full 24-Division Army Group; Capital & Empire factories; all 7 resources (including `coal`); Core All Owned States
  - **Rule Toggles**: `ic`, `it`, `Focus.AutoComplete`, `Focus.IgnorePrerequisites`, `Decision.NoChecks`, `allowdiplo`, `ai_accept` (`yesman`), `Agency.Instant`
  - **Toggleable Super National Spirits**: `Super Economy`, `Invincible Army`, `Hyper Research`, `Infinite Fuel & Supply`
- **Nation, Armies & Diplomacy Tab**:
  - Country Tag picker populated live from HOI4's `common/country_tags/00_countries.txt`
  - `tag`, `annex`, `puppet`, `whitepeace`, `add_opinion`, ideology & party popularity controls, game speed, AI toggle
  - Custom factory/balance builders & raw console / `eval_effect` runner
- **Companion HOI4 Mod (`hoi4_ai_mod_menu`)**:
  - Automatically installed to `~/.local/share/Paradox Interactive/Hearts of Iron IV/mod/hoi4_ai_mod_menu/` and enabled in `dlc_load.json`
  - Adds an **AI Mod Menu** decision category right inside HOI4's Decisions screen (player-only, 0 PP cost, repeatable)
  - Dynamically indexes valid technologies and equipment from your installed HOI4 version (`v1.20.*`)
- **Console Script Bridge (`ai_mod_run.txt`)**:
  - Writes single-line command batches to `~/.local/share/Paradox Interactive/Hearts of Iron IV/ai_mod_run.txt`
  - Auto-sends via X11 XTest (`` ` `` → `run ai_mod_run.txt` → Enter → `` ` ``), with a **Copy `run ai_mod_run.txt`** fallback button
- **Dark Theme**: Uses the workspace `TokyoNight-Sapphire` dark theme (`#161822` / `#1e2230` / `#7dcfff` / `#7aa2f7`).

## Install & Use

```bash
chmod +x install.sh
./install.sh
```

1. Launch **HOI4 AI Mod Menu** from your **Projects** desktop menu or run `hoi4-mod-menu` (or `hoi4-mod-menu --hidden` for tray mode).
2. Start **Hearts of Iron IV** via Steam (single-player, **non-Ironman** so the console works). Make sure **AI Mod Menu (Companion)** is enabled in the Paradox Launcher playset (the installer already adds it to `dlc_load.json`).
3. Press **`Ins`** (`Fn+Del`) or **`Ctrl+Shift+M`** anytime in game to open the overlay!
   *(Tip: Under **Companion Mod & Backups**, click **Set Borderless Windowed** after launching HOI4 once so the floating overlay stays cleanly on top.)*

## Uninstall

```bash
./install.sh --uninstall
```
