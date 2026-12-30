# Pixel 10 Wireless Pair

A Linux `.deb` desktop app and CLI tool to pair **Google Pixel 10 only** over Android Wireless debugging using either:

1. **QR Code Scanner** (`WIFI:T:ADB;S:<service>;P:<password>;;`) with live Avahi mDNS detection
2. **6-Digit Pairing Code** with network discovery and smart `adb pair ...` command pasting

## Google Pixel 10-Only Protection

- Checks mDNS TXT metadata (`name`, `given_name`, `model`) on both `_adb-tls-pairing._tcp` and matching `_adb-tls-connect._tcp` records.
- Pre-seeded with the expected Pixel 10 hostname (`Android_8Y5S1W6P.local`, editable in **Settings**).
- Blocks **Pixel Watch 5** and all other non-Pixel-10 devices before calling `adb pair`.
- Verifies `ro.product.manufacturer` and `ro.product.model` via `adb shell getprop` right after connecting, and automatically disconnects any non-Pixel-10 device.

## Install

```bash
sudo apt install ./dist/pixel10-wireless-pair_1.0.0_all.deb
```

## Usage

Launch **Pixel 10 Wireless Pair** from your application menu, or run:

```bash
pixel10-wireless-pair                 # Open GUI
pixel10-wireless-pair --qr            # Terminal QR code pairing
pixel10-wireless-pair --pair IP:PORT 123456
pixel10-wireless-pair --scan          # List nearby wireless debugging devices
pixel10-wireless-pair --connect       # Auto-discover & connect Pixel 10
pixel10-wireless-pair --status        # Check ADB / Avahi / devices
```

## Build `.deb`

```bash
./build-deb.sh
```

Or rebuild and collect all `.deb` packages into `/home/linux/Project/deb-output/`:

```bash
/home/linux/Project/linux-apps/build-all-debs.sh
```
