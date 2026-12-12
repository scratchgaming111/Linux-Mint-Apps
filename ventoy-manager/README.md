# Ventoy Manager

A native GTK 3 desktop application and `.deb` package for detecting external USB flash drives, installing/updating the bundled **Ventoy 1.1.19** bootloader, installing bootable ISOs onto the USB drive, and enforcing a configurable **USB Storage Threshold** so large drives cannot be formatted or written to by mistake.

## Features

- **External USB Drive Detection**: Automatically discovers external USB drives via `lsblk` (strictly filtering out internal NVMe/system disks) and detects existing Ventoy (`VTOYEFI`) installations.
- **Bundled Ventoy 1.1.19**: Install (MBR or GPT, Secure Boot toggle, custom label), safely update Ventoy while keeping ISOs intact, or inspect on-disk Ventoy info via PolicyKit (`pkexec`).
- **ISO Installer & Manager**: Drag-and-drop or browse `.iso`, `.img`, `.wim`, `.vhd`, `.vhdx`, `.efi` files, view live transfer progress (MB/s) and available USB space, flush buffers with `os.sync()`, delete ISOs, and safely eject.
- **Settings Tab with Storage Threshold Protection**:
  - **5 most common USB flash drive threshold circles** (`16 GB`, `32 GB`, `64 GB (Recommended)`, `128 GB`, `256 GB`) for one-click switching.
  - **Custom manual GB input** (`1` – `4096 GB`) synced with the preset circles.
  - **Strict mode option** (`<` vs `≤`) and live preview against currently connected drives.
  - Prominent red warning banner and disabled write controls whenever a drive exceeds the configured threshold.

## Building the `.deb` Package

```bash
cd /home/linux/Projects/ventoy-manager
./build-deb.sh
```

The Debian package is output to `dist/ventoy-manager_1.0.0_amd64.deb`.

## Installing

```bash
sudo apt install ./dist/ventoy-manager_1.0.0_amd64.deb
```

Or install using **Deb Manager**. After installation, **Ventoy Manager** appears in your desktop menu under the **Projects** category.

## Testing

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
