# WinUSB Flasher

Dedicated Linux `.deb` desktop application (PyQt6, TokyoNight-Sapphire dark theme) for flashing Windows 10, Windows 11, and Windows Server installation ISOs to bootable USB flash drives.

## Features

- **Simple drag-and-drop UI** — Drop a Windows `.iso` file onto the window (or click **Browse ISO…**), plug in a USB drive, and click **Flash Windows USB**.
- **Pre-flight ISO inspection** — Inspects `.iso` contents unprivileged via `7z` before asking for admin permission (`install.wim` / `install.esd` / `install.swm`, extracted size, EFI/BIOS boot files).
- **Automatic `install.wim` splitting** — Windows 10/11 `install.wim` files larger than 4 GiB are automatically split into FAT32-compatible `install.swm` chunks via `wimlib-imagex split`.
- **UEFI & Legacy BIOS modes** — Defaults to **UEFI (GPT + FAT32)** for native Secure Boot compatibility, with an optional **Legacy BIOS (MBR + FAT32)** mode using GRUB `i386-pc` chainloading (`ntldr /bootmgr`).
- **Optional Windows 11 bypass** — Optional checkbox writes a minimal `autounattend.xml` setting `LabConfig` bypass keys (`BypassTPMCheck`, `BypassSecureBootCheck`, `BypassRAMCheck`, `BypassCPUCheck`, `BypassStorageCheck`) during Windows PE.
- **Double-layer safety guards** — Both the GUI and the privileged `pkexec` helper refuse internal/system disks (`nvme`, `loop`, `dm-`, mounted `/`, `/boot`, `/home`, etc.), partitions, read-only devices, and USB drives too small for the ISO.
- **Post-write verification & safe eject** — Confirms written boot files after flashing, syncs buffers, and provides a one-click **Safely Eject** button.

## Build `.deb`

```bash
chmod +x build-deb.sh
./build-deb.sh
```

Output: `dist/win-usb-flasher_1.0.0_all.deb`

## Install

```bash
sudo apt install ./dist/win-usb-flasher_1.0.0_all.deb
```

## CLI Helpers

```bash
win-usb-flasher --check-tools
win-usb-flasher --list-usb
win-usb-flasher --inspect ~/Downloads/Win11.iso
win-usb-flasher ~/Downloads/Win11.iso   # opens GUI pre-loaded
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```
