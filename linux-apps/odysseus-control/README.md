# odysseus-control

PyQt6 desktop & system-tray control panel (TokyoNight-Sapphire) for **Odysseus** and **Ajax-9B** (`llama.cpp` Vulkan + required LoRA adapter) on Intel Lunar Lake.

## Features
- Turn **Ajax-9B** and **Odysseus** on/off anytime from the window or **system tray**
- Switch context window (**8K / 16K / 32K / 64K / 128K / 256K**) and KV cache (**`q8_0` / `q4_0` / `f16`**) with live unified RAM estimates
- Toggle **Disable `<think>`**, **Vision (`mmproj`)**, **Draft MTP**, and **Arc Safe FP16**
- Optional **Start in tray on login** (`~/.config/autostart/odysseus-control.desktop`)
- Automatic **OpenCode v2** config sync (`~/.config/opencode/opencode.json` → `providers.ajax-local`)
- Live log viewer and built-in smoke test (model list, chat speed, Odysseus HTTP, OpenCode config)

## Build & Install
```bash
cd /home/linux/Project/linux-apps/odysseus-control
./build-deb.sh
sudo apt install ./dist/odysseus-control_1.0.0_all.deb

# Or build & collect all custom .deb apps into /home/linux/Project/deb-output/
/home/linux/Project/linux-apps/build-all-debs.sh
```

## CLI Shortcuts
```bash
odysseus-control                # Open GUI (minimizes to tray on close)
odysseus-control --tray         # Start minimized to tray
odysseus-control --status       # Print Ajax-9B & Odysseus status
odysseus-control --start-ajax   # Start Ajax-9B with saved settings
odysseus-control --stop-ajax    # Stop Ajax-9B
odysseus-control --start-odysseus
odysseus-control --stop-odysseus
```
