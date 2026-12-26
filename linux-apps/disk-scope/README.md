# Disk Scope

Visual storage analyzer, duplicate-file finder, and safe cache cleaner for Linux (PyQt6). **No localhost / no web server.**

## Features
- Custom interactive `QPainter` storage treemap (hover tooltips, double-click to drill down)
- Category breakdown (`Video`, `Audio`, `Images`, `Archives`, `Disk Images`, `Documents`, `Code`) and local drive bars
- Largest-files finder and folder tree explorer
- Fast 3-stage duplicate finder (size → partial BLAKE2b → full SHA-256) with auto-select extra copies
- Safe user cache cleaner & XDG Trash integration (`.trashinfo` metadata)
- Full CLI (`disk-scope scan|dupes|caches|clean-cache`)
- TokyoNight-Sapphire dark theme by default

## Build `.deb`
```bash
chmod +x build-deb.sh
./build-deb.sh
sudo apt install ./dist/disk-scope_1.0.0_all.deb
```
