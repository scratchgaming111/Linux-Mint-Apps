# Media Forge

Offline batch video, audio, and image converter for Linux (PyQt6 + `ffmpeg` + Pillow). **No localhost / no web server.**

## Features
- Drag-and-drop native queue with live per-file and overall progress
- Video presets: H.264 Balanced/Compact, H.265/HEVC, WebM VP9, **Target MB**, Animated GIF (palette)
- Audio presets: MP3 (320k/192k), FLAC, M4A (AAC), OGG Vorbis, WAV + loudness normalization
- Image batch presets: WebP, JPEG, PNG, BMP, TIFF with max-dimension resize & EXIF stripping
- Start/end trim timestamps and safe non-destructive output naming
- Full CLI (`media-forge presets|info|convert`)
- TokyoNight-Sapphire dark theme by default

## Build `.deb`
```bash
chmod +x build-deb.sh
./build-deb.sh
sudo apt install ./dist/media-forge_1.0.0_all.deb
```
