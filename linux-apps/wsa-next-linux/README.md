# WSA-Next Linux

Cross-platform Linux edition & upgrade built on top of [**wesmar/wsa-next**](https://github.com/wesmar/wsa-next) (MIT License, © 2026 Marek Wesołowski).

## What was modified & upgraded for Linux

Upstream **WSA-Next** brings Android 15 to Windows 11/10 via Microsoft's Hyper-V WSA host (`WSA-Next.exe`, `AF_HYPERV`, Windows Hello, Start menu shortcuts). **WSA-Next Linux** ports the core architecture, wire protocols, manifest toolchain, and root/Google Play workflows to run natively on Linux — and upgrades the experience with:

| Area | Upstream `wesmar/wsa-next` (Windows) | WSA-Next Linux (Upgraded) |
|---|---|---|
| **Runtime backend** | Hyper-V WSA 2407 VM only | Multi-backend: **QEMU/KVM + `vhost-vsock`**, **Waydroid (LXC)**, or **any ADB device** |
| **Socket transport** | `AF_HYPERV` sockets | Cross-platform **Linux `AF_VSOCK`**, **Unix domain sockets**, and **TCP loopback** |
| **Wire protocols** | 16+ C++23 vsock fourcc protocols | Byte-for-byte compatible Python + **C++23 `native/wsa-vsock-tool`** (`static_assert` verified) |
| **Biometrics (`WSFP`)** | Windows Hello | Linux **`fprintd-verify`**, **Polkit (`pkexec`)**, or graphical confirmation (`zenity`) |
| **Root (`WSEV`)** | `0`, `su`, Magisk, KernelSU-Next | Same modes + official GitHub release resolver & SHA-256 local store |
| **Google Play (`WSRG`)** | Windows notification + clipboard | `notify-send` + `wl-copy`/`xclip`/`xsel` + `xdg-open` + `refresh-google-play` |
| **APK & App Shortcuts** | Explorer thumbnailer + Start menu | Pure-Python **AXML parser & icon extractor** (no Android SDK needed) + **XDG `.desktop` launchers** |
| **Disk images** | `.vhdx.zst` | Resumable HTTP Range downloader, SHA-256 verification, `zstd` unpack, optional **`qemu-img` VHDX → qcow2** |
| **Network bridges** | WinRT / Win32 Wi-Fi & Proxy | `nmcli` / `/proc/net/wireless` + `/etc/resolv.conf` (`WSWF`) & env / GNOME proxy (`WSPX`) |
| **Keymapper (`WSKM`)** | Win32 touch/mouse overlay | Multi-touch & relative mouse protocol + customizable JSON profiles (`fps-wasd`, `moba-touch`, `gamepad-basic`) |
| **Backups** | Windows userdata backup | `.tar.zst` backup, restore, and SHA-256 verification |
| **Desktop UI** | Direct2D / Mica Win32 app | **PyQt6** desktop app styled in **TokyoNight-Sapphire** dark theme |

## Quick Start

### 1. Check host capabilities
```bash
chmod +x packaging/wsa-next-linux install.sh build-deb.sh
./install.sh
wsa-next-linux doctor
```

### 2. Optional Linux runtime packages
```bash
# For full Android VM support (recommended when /dev/kvm & /dev/vhost-vsock are present)
sudo apt install qemu-system-x86 qemu-utils adb zstd
```

### 3. Launch the Desktop App
```bash
wsa-next-linux gui
```
(Or open **WSA-Next Linux** from your desktop application menu.)

### 4. Key CLI Commands
```bash
wsa-next-linux status
wsa-next-linux ports
wsa-next-linux fetch-manifest                  # Google Play variant (live upstream)
wsa-next-linux fetch-manifest --nogapps        # NoGApps variant
wsa-next-linux download --convert-qcow2        # Download & convert VHDX -> qcow2
wsa-next-linux vm command                      # Print QEMU/KVM + vhost-vsock command line
wsa-next-linux inspect-apk app.apk             # Pure-Python AXML + ABI + icon inspection
wsa-next-linux open-apk app.apk                # Open double-click APK installer dialog
wsa-next-linux set-apk-handler                 # Register as default .apk double-click handler
wsa-next-linux apk-handler-status              # Check current default .apk handler
wsa-next-linux install-apk app.apk --shortcut  # Install + create .desktop launcher
wsa-next-linux shortcuts list
wsa-next-linux bridge --transport unix --enable-all
wsa-next-linux hello --check
wsa-next-linux elevation magisk-on
wsa-next-linux magisk check
wsa-next-linux keymap list
wsa-next-linux backup create --label pre-update
```

### 5. Native C++23 Protocol Tool
```bash
g++ -std=c++23 -O2 -Wall -Wextra -o native/wsa-vsock-tool native/wsa_vsock_tool.cpp
./native/wsa-vsock-tool selftest
./native/wsa-vsock-tool probe
```

## Architecture & Upstream Compatibility

All binary wire headers preserve the exact little-endian layout and fourcc ports of `wesmar/wsa-next`:
- `WSFP` (`0x57534650`), `WSEV` (`0x57534556`), `WSRG` (`0x57535247`), `WSKM` (`0x57534B4D`), `WSWF` (`0x57535746`), `WSPX` (`0x57535058`), `WSPD` (`0x57535044`), `WSBT` (`0x57534254`), `WSNF` (`0x57534E46`), `WSUB` (`0x57535542`), `WSRL` (`0x5753524C`), `WSMM` (`0x57534D4D`), `WSFD` (`0x57534644`), `WSP9` (`0x57535039`), `WSSM` (`0x5753534D`), `WSLK` (`0x57534C4B`), `WSID` (`0x57534944`), `WSMR` (`0x57534D52`), `WSAP` (`0x57534150`).

## Notes & Scope
- Microsoft's proprietary Windows WSA host (`vendor.vhdx` expects Hyper-V/VMBus HALs) cannot run unaltered inside non-Hyper-V guests; on Linux, use the **QEMU/KVM + `vhost-vsock`** backend with a Linux-compatible Android 15 kernel/vendor image (or **Waydroid** / **ADB**). The upstream `system`, `system_ext`, and `product` manifest downloader, SHA-256 verifier, and `VHDX → qcow2` converter work directly against live `wesmar/wsa-next` releases.
- Third-party root managers (Magisk, KernelSU-Next) are **not bundled**; they are fetched directly from their official GitHub releases and SHA-256 verified.

## License
MIT License — see [LICENSE.md](LICENSE.md).
