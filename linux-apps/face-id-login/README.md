# Face ID Login

Local Face ID authentication and `.deb` desktop manager for Linux Mint / Ubuntu (LightDM, Cinnamon screensaver, `sudo`, and Polkit).

## Features

- **Password-Gated App**: Entering the Face ID Manager always requires your real Linux account password (verified via password-only PAM `/etc/pam.d/face-id-login-app` — Face ID cannot bypass it).
- **Setup Face ID First**: First-time launch and the Create Face ID wizard start directly with live camera face setup before testing/tuning.
- **Instant Live Testing**: Immediately test newly created Face IDs with live similarity score, camera distance readout, and full PAM login unlock simulation.
- **Recommended or Custom Threshold**: Choose from `Lenient (0.32)`, `Recommended (0.38)`, `Strict (0.45)`, or type/slide any exact threshold (`0.20` – `0.80`).
- **Camera Distance Matching**: Uses facial eye landmarks to measure distance from the camera in cm, enforces configurable min/max distance bounds (default `20–85 cm`), and supports one-click lens calibration.
- **Create & Delete Face IDs**: Manage multiple profiles, toggle individual profiles, or delete them anytime.
- **RGB & IR Camera Support (with Strobe Auto-Skip)**: Works with both standard webcams (`/dev/video0`) and IR cameras (`/dev/video2`). In `auto` mode, RGB is preferred and dark/unlit feeds fall back automatically to a lit camera. Hardware-strobing IR cameras (which alternate lit and black frames) automatically skip dark frames during enrollment, testing, and PAM unlock.
- **Low-Light & IR Contrast Boost (CLAHE)**: Optional adaptive contrast enhancement (enabled by default) improves YuNet detection in dim rooms and on grayscale IR feeds.
- **Guided Multi-Angle Enrollment**: Captures sharper, diverse samples with head-pose prompts (straight, slight left/right, slight tilt) for more reliable matching.
- **Root/Sudo Ownership Safe**: Automatically preserves target user `0700`/`0600` ownership when managing or enrolling via `sudo`.
- **OpenCV 4.10+ Compatible**: Bundles `face_detection_yunet_2023mar.onnx` and `face_recognition_sface_2021dec.onnx` (replacing the legacy `2022mar` model that fails with `getLayerData` errors on OpenCV 4.10+).
- **Terminal CLI Tools**: Diagnose cameras/models/PAM/Polkit (`--doctor`), list profiles (`--list`), enroll (`--enroll`), test matching (`--test`), delete (`--delete ID`), change threshold/camera (`--set-threshold`, `--set-camera`), and toggle PAM (`--enable-pam` / `--disable-pam`).
- **Safe PAM Fallback**: Falls back immediately to your normal Linux password if Face ID doesn't match, is out of distance range, encounters an error, or times out.

## CLI Usage

```bash
face-id-login --doctor                       # Check OpenCV, models, cameras/strobe, PAM, Polkit, and profile health
face-id-login --list                         # List enrolled Face ID profiles and settings
face-id-login --enroll --name "Desk"         # Enroll a profile from the terminal (password-gated)
face-id-login --test                         # Run a live PAM-equivalent match test
face-id-login --set-threshold 0.40           # Update match threshold (0.20-0.80)
face-id-login --set-camera auto              # Set camera ('auto' or /dev/videoN)
face-id-login --delete <profile-id>          # Delete a Face ID profile
face-id-login --enable-pam / --disable-pam   # Toggle Face ID in /etc/pam.d/common-auth
```

## Build Local `.deb`

```bash
./build-deb.sh
```

The package is written to `dist/face-id-login_1.2.0_all.deb`.

## Install

```bash
sudo apt install ./dist/face-id-login_1.1.1_all.deb
```

Or open it directly in **Deb Manager**.

## Avoiding Keyring Popups After Face ID Login

Because Face ID login does not pass your password to `pam_gnome_keyring.so`, GNOME Keyring will prompt to unlock after login if it is encrypted with your account password. To stop those prompts permanently, open **Passwords and Keys** (`seahorse`), set your default `Login` keyring password to blank (trade-off: secrets stored in it are unencrypted on disk), and restart.
