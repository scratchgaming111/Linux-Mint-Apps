# Ventoy Manager

A native GTK 3 desktop application and `.deb` package for detecting external USB flash drives, installing/updating the bundled **Ventoy 1.1.19** bootloader, installing bootable ISOs onto the USB drive, and enforcing a configurable **USB Storage Threshold** so large drives cannot be formatted or written to by mistake.

## Features

- **External USB Drive Detection**: Automatically discovers external USB drives via `lsblk` (strictly filtering out internal NVMe/system disks) and detects existing Ventoy (`VTOYEFI`) installations.
- **Bundled Ventoy 1.1.19**: Install (MBR or GPT, Secure Boot toggle, custom label), safely update Ventoy while keeping ISOs intact, or inspect on-disk Ventoy info via PolicyKit (`pkexec`).
- **Windows & Linux ISO Installer & Manager (`Multiboot (Ventoy)` tab)**: Choose **Auto-Detect**, **Windows**, or **Linux**, drag-and-drop or browse `.iso`, `.img`, `.wim`, `.vhd`, `.vhdx`, `.efi` files, edit any queued item's OS type directly, and optionally organize them into `/Windows` and `/Linux` folders on the USB drive (Ventoy scans both automatically at boot). Includes live transfer progress (MB/s), available USB space, `os.sync()`, ISO deletion, and safe eject.
- **Dedicated `Windows-Only USB` tab**: Create a standalone Windows 10/11 installer USB drive (no Ventoy menu — boots directly into Windows Setup) using FAT32 (`GPT` for UEFI & Secure Boot, or `MBR` with optional Legacy BIOS GRUB chainload fallback). Automatically splits `sources/install.wim` > 4 GB into `install.swm` chunks via `wimlib-imagex` (`wimtools`).
- **Settings Tab with Storage Threshold Protection**:
  - **5 most common USB flash drive threshold circles** (`16 GB`, `32 GB`, `64 GB (Recommended)`, `128 GB`, `256 GB`) for one-click switching.
  - **Custom manual GB input** (`1` – `4096 GB`, e.g. `60 GB`) synced with the preset circles.
  - **Ignores oversized drives by default** (toggle in Settings to display them with a red warning badge while keeping writes blocked), plus strict `<` vs `≤` mode and live preview against currently connected drives.
  - Defense-in-depth `--max-bytes` size check enforced in both the GUI and the privileged `pkexec` helpers.

## Building the `.deb` Package

```bash
cd /home/linux/Projects/linux-apps/ventoy-manager
./build-deb.sh
```

The Debian package is output to `dist/ventoy-manager_1.2.0_amd64.deb`.

## Installing

```bash
sudo apt install ./dist/ventoy-manager_1.2.0_amd64.deb
```

Or install using **Deb Manager**. After installation, **Ventoy Manager** appears in your desktop menu under the **Projects** category.

## Testing

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
