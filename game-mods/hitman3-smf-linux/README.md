# HITMAN 3 Simple Mod Framework (Linux Mint)

Linux Mint detector, launcher, and Linux-native modified build of [atampy25/simple-mod-framework](https://github.com/atampy25/simple-mod-framework).

## What It Does

1. **Detects Full HITMAN 3 / World of Assassination Installations**:
   - Scans Steam (`~/.steam/steam`, `~/.local/share/Steam`, Flatpak Steam, plus external libraries from `libraryfolders.vdf`), Heroic Games Launcher, Lutris, and user-browsed folders.
   - Verifies a **full** installation (not Free Starter Pack or incomplete download): checks `Launcher.exe`, `Retail/HITMAN3.exe` (with MD5 verification), `Retail/thumbs.dat` R/W access, `Runtime/packagedefinition.txt`, all 30 base chunks (`chunk0.rpkg`–`chunk29.rpkg`), and Steam `appmanifest_1659040.acf` (`StateFlags=4`).
2. **Automatically Opens Simple Mod Framework for Drag & Drop**:
   - Provisions `<HITMAN 3>/Simple Mod Framework/` cleanly (`config.json`, `Mods/`, `cleanPackageDefinition.txt`, `cleanThumbs.dat`) and initializes a lightweight Proton/Wine tool prefix.
   - Launches the **native Linux Electron Mod Manager** directly on the **Mods** page so you can drag & drop `.zip`, `.7z`, `.rar`, or `.rpkg` mod files from Nemo/desktop right onto the window (including multiple dropped mod files in a queue!).
   - Clicking **Apply** runs SMF's Linux-native Deploy engine (`compiled/main.js` + native Linux `smf-rust.node` + native `7z`/`xdelta3` + Proton/Wine runner for Hitman binary tools like `rpkg-cli.exe`, `ResourceTool.exe`, `OREStool.exe`, `HMLanguageTools.exe`, `HMTextureTools.exe`, `h6xtea.exe`, `quickentity-rs.exe`).

## Upstream Modifications (`smf/`)

Based on `atampy25/simple-mod-framework` (LGPL-3.0-only; see `smf/COPYING` and `smf/COPYING.LESSER`):
- **`smf/src/execTool.ts` (new)**: Cross-platform tool runner using Steam Proton / Wine for Hitman `.exe` CLI tools (with `Z:\` path mapping) and native `/usr/bin/7z` & `xdelta3`, plus `PATH` shims for legacy QuickEntity scripts.
- **`smf/rust/src/lib.rs` & `smf/rust/package.json`**: Fixed `[\\/]` path separators for Linux, longest-mount-point matching in `free_disk_space()`, and added `x86_64-unknown-linux-gnu` N-API build target.
- **`smf/src/core.ts`, `main.ts`, `rpkg.ts`, `deploy.ts`, `patchWorker.ts`, `quickentity-3.ts`, `quickentity-rs.ts`**: Replaced Windows-only `pause` shell calls, added `XDG_DATA_HOME` fallback for `LOCALAPPDATA`, fixed `rpkg-cli -i` newline handling (`\r?\n\r?\n`), normalized `..\\` paths, and routed tool invocations through `execTool`.
- **`smf/Mod Manager/`**: Native Linux Electron launch (`--no-sandbox` support, `SMF_HOME` workspace support, `--open-mods` / `--install-mod` flags, `ELECTRON_RUN_AS_NODE` Deploy execution without requiring external `node`), native `7z` archive extraction, multi-file drag-and-drop mod queue, and Linux-safe `dragenter` detection.

## Usage

```bash
# Launch GTK 3 detector & auto-open Simple Mod Framework when Full HITMAN 3 is detected
PYTHONPATH=src python3 -m hitman3_smf

# CLI detection check
PYTHONPATH=src python3 -m hitman3_smf detect

# Open SMF directly (optionally pre-queuing dropped mod zips)
PYTHONPATH=src python3 -m hitman3_smf open [--mod ~/Downloads/SomeMod.zip]

# Run Deploy in terminal
PYTHONPATH=src python3 -m hitman3_smf deploy
```

## Build `.deb` Package

```bash
chmod +x build-deb.sh
./build-deb.sh
sudo apt install ./dist/hitman3-smf-linux_1.0.0_amd64.deb
```
