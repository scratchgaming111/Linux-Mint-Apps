# Face ID Login

Local Face ID authentication and `.deb` desktop manager for Linux Mint / Ubuntu (LightDM, Cinnamon screensaver, `sudo`, and Polkit).

## Features

- **Password-Gated App**: Entering the Face ID Manager always requires your real Linux account password (verified via password-only PAM `/etc/pam.d/face-id-login-app` — Face ID cannot bypass it).
- **Setup Face ID First**: First-time launch and the Create Face ID wizard start directly with live camera face setup before testing/tuning.
- **Instant Live Testing**: Immediately test newly created Face IDs with live similarity score, camera distance readout, and full PAM login unlock simulation.
- **Recommended or Custom Threshold**: Choose from `Lenient (0.32)`, `Recommended (0.38)`, `Strict (0.45)`, or type/slide any exact threshold (`0.20` – `0.80`).
- **Camera Distance Matching**: Uses facial eye landmarks to measure distance from the camera in cm, enforces configurable min/max distance bounds (default `20–85 cm`), and supports one-click lens calibration.
- **Create & Delete Face IDs**: Manage multiple profiles, toggle individual profiles, or delete them anytime.
- **RGB & IR Camera Support**: Works with both standard webcams (`/dev/video0`) and IR cameras (`/dev/video2`).
- **Safe PAM Fallback**: Falls back immediately to your normal Linux password if Face ID doesn't match, is out of distance range, or times out.

## Build Local `.deb`

```bash
./build-deb.sh
```

The package is written to `dist/face-id-login_1.0.0_all.deb`.

## Install

```bash
sudo apt install ./dist/face-id-login_1.0.0_all.deb
```

Or open it directly in **Deb Manager**.
