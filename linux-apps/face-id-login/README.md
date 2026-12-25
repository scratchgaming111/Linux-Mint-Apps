# Face ID Login

Local Face ID authentication and `.deb` desktop manager for Linux Mint / Ubuntu (LightDM, Cinnamon screensaver, `sudo`, and Polkit).

## Features

- **Password-Gated App**: Entering the Face ID Manager always requires your real Linux account password (verified via password-only PAM `/etc/pam.d/face-id-login-app` — Face ID cannot bypass it).
- **Setup Face ID First**: First-time launch and the Create Face ID wizard start directly with live camera face setup before testing/tuning.
- **Instant Live Testing**: Immediately test newly created Face IDs with live similarity score, camera distance readout, and full PAM login unlock simulation.
- **Recommended or Custom Threshold**: Choose from `Lenient (0.32)`, `Recommended (0.38)`, `Strict (0.45)`, or type/slide any exact threshold (`0.20` – `0.80`).
- **Camera Distance Matching**: Uses facial eye landmarks to measure distance from the camera in cm, enforces configurable min/max distance bounds (default `20–85 cm`), and supports one-click lens calibration.
- **Create & Delete Face IDs**: Manage multiple profiles, toggle individual profiles, or delete them anytime.
- **RGB & IR Camera Support**: Works with both standard webcams (`/dev/video0`) and IR cameras (`/dev/video2`). In `auto` mode, near-black/unlit IR feeds are skipped automatically when a brighter camera is available.
- **OpenCV 4.10+ Compatible**: Bundles `face_detection_yunet_2023mar.onnx` and `face_recognition_sface_2021dec.onnx` (replacing the legacy `2022mar` model that fails with `getLayerData` errors on OpenCV 4.10+).
- **Terminal CLI Tools**: Diagnose cameras/models/PAM (`--doctor`), list profiles (`--list`), enroll (`--enroll`), and test matching (`--test`) right from the terminal.
- **Safe PAM Fallback**: Falls back immediately to your normal Linux password if Face ID doesn't match, is out of distance range, encounters an error, or times out.

## CLI Usage

```bash
face-id-login --doctor                       # Check OpenCV, models, cameras, PAM, and profile health
face-id-login --list                         # List enrolled Face ID profiles and settings
face-id-login --enroll --name "Desk"         # Enroll a profile from the terminal (password-gated)
face-id-login --test                         # Run a live PAM-equivalent match test
```

## Build Local `.deb`

```bash
./build-deb.sh
```

The package is written to `dist/face-id-login_1.1.1_all.deb`.

## Install

```bash
sudo apt install ./dist/face-id-login_1.1.1_all.deb
```

Or open it directly in **Deb Manager**.

## Avoiding Keyring Popups After Face ID Login

Because Face ID login does not pass your password to `pam_gnome_keyring.so`, GNOME Keyring will prompt to unlock after login if it is encrypted with your account password. To stop those prompts permanently, open **Passwords and Keys** (`seahorse`), set your default `Login` keyring password to blank (trade-off: secrets stored in it are unencrypted on disk), and restart.
