# Pixel Watch Connect

Dark-themed GTK 3 desktop app and CLI tool (`.deb`) for wirelessly pairing and connecting to your **Google Pixel Watch 5** and **Google Pixel 10** (or any Wear OS / Android device) over **Wireless debugging**.

## Preconfigured Device Profiles

| Device | mDNS Hostname:Port | IPv4:Port |
| :--- | :--- | :--- |
| **Google Pixel Watch 5** | `Android_1ME5AXEE.local:4304` | `192.168.0.165:43047` |
| **Google Pixel 10** | `Android_8Y5S1W6P.local:37625` | `192.168.0.102:37625` |

Switch between profiles from the **Device Profile** dropdown, click **Save** after updating ports, or use **+ Add** / **Delete** to manage additional devices.

## Features

- Saved **Device Profiles** (preloaded with Google Pixel Watch 5 & Google Pixel 10)
- Direct **mDNS Hostname:Port** and **IP Address:Port** inputs (strips `adb connect`, quotes, or accidental spaces)
- Automatic `.local` → **IPv4 resolution** via `avahi-resolve` (with `getent` / `socket.getaddrinfo` fallback) and automatic fallback retry
- **First-Time Pairing** section for the 6-digit Wireless debugging pairing code and pairing port
- **Auto-Discover (mDNS)** scan via `avahi-browse` for `_adb-tls-connect._tcp` and `_adb-tls-pairing._tcp`
- **Connected Devices** list with Disconnect, Disconnect All, Restart ADB Server, and optional `adb tcpip 5555`
- **Recent History** (tagged by device name) saved at `~/.config/pixel-watch-connect/config.json`
- **Activity Log** showing exact commands, output, and actionable troubleshooting hints
- Full CLI support (`--profiles`, `--device`, `--use-ip`, `--connect`, `--pair`, `--resolve`, `--discover`, `--devices`, `--disconnect`)

## Install / Upgrade `.deb`

```bash
sudo apt install ./dist/pixel-watch-connect_1.1.0_all.deb
```

If `adb` is not installed yet:

```bash
sudo apt install adb avahi-utils libnss-mdns
```

## Build `.deb`

```bash
chmod +x build-deb.sh
./build-deb.sh
```

## CLI Examples

```bash
pixel-watch-connect --profiles
pixel-watch-connect --device "pixel 10"
pixel-watch-connect --device "pixel 10" --use-ip
pixel-watch-connect --device watch
pixel-watch-connect --connect Android_8Y5S1W6P.local:37625
pixel-watch-connect --connect 192.168.0.102:37625
pixel-watch-connect --discover
pixel-watch-connect --resolve Android_8Y5S1W6P.local
pixel-watch-connect --pair 192.168.0.102:37123 123456
pixel-watch-connect --devices
pixel-watch-connect --disconnect
```
