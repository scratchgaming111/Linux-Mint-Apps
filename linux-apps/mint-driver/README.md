# Mint Driver

Native GTK 3 desktop application and CLI packaged as a `.deb` to diagnose, set up, and install hardware, Intel Lunar Lake graphics, firmware, and gaming drivers on Linux Mint 22.3 / Ubuntu 24.04 — while **strictly ignoring and protecting existing audio drivers** (such as `sof-audio-pci-intel-lnl`, `firmware-sof-signed`, PipeWire/ALSA, and `vivobook_sound_fix`).

## What It Detects & Installs
- **Intel Graphics PPA (`ppa:kobuk-team/intel-graphics`)** — Lunar Lake-ready VA-API (`26.x`), `libvpl2`, OpenCL, and Level Zero packages.
- **Intel VA-API (64-bit & 32-bit)** — `intel-media-va-driver-non-free` + `libva2` + `libmfx-gen1.2` + `LIBVA_DRIVER_NAME=iHD` profile script.
- **Intel OpenCL & Level Zero Compute** — `intel-opencl-icd`, `libze1`, `libze-intel-gpu1`, `intel-metrics-discovery`, `intel-gsc`, `clinfo`.
- **GPU / NPU Group Permissions** — adds user to `render` and `video` groups for `/dev/accel/accel0` and `/dev/dri/renderD128`.
- **Intel Lunar Lake GuC Firmware** — updates `/usr/lib/firmware/xe/lnl_guc_70.bin.zst` from upstream `linux-firmware` with automatic backup to `/var/backups/mint-driver` and one-click restore (`--restore-guc`).
- **Gaming Stack (64-bit & 32-bit)** — `i386` multiarch, 32-bit `libgamemode0:i386` / `libgamemodeauto0:i386`, `mangohud`, `goverlay`, `lutris`, `wine`, `wine64`, `winetricks`, Vulkan/Mesa verification, and optional **Mesa 26.x (`ppa:kisak/kisak-mesa`)**.
- **Platform & Monitoring Tools** — `intel-gpu-tools`, `nvme-cli`, `lm-sensors`, `thermald`, `power-profiles-daemon`, `bolt`, `bluez`, `fwupd`, `intel-microcode`, `iio-sensor-proxy`.

## Build & Install
```bash
./build-deb.sh
sudo apt install ./dist/mint-driver_1.0.0_all.deb
```

## Usage
```bash
mint-driver                      # Launch GTK 3 GUI
mint-driver --status             # Diagnostic report
mint-driver --list               # List task IDs
mint-driver --apply-recommended  # Install all missing recommended tasks
mint-driver --apply kisak-mesa   # Install optional Mesa 26.x gaming drivers
mint-driver --restore-guc        # Restore backed-up GuC firmware
```
