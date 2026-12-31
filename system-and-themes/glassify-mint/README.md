# Glassify Mint (`Glassify-Ice`)

Dark smoked glass theme with cool ice-blue/cyan accents for Linux Mint 27 (Cinnamon 6.8+), paired with the **Blur Cinnamon** (`BlurCinnamon@klangman` 2.8.0) **Liquid Glass** real-time shader.

## What's Included

- `build-theme.sh` — Builds `Glassify-Ice` from `/usr/share/themes/Mint-Y-Dark-Aqua` (supporting Cinnamon, GTK3, GTK4, Libadwaita 1.5/1.7/1.9, Libadapta 1.5, and Metacity), installs the vendored `BlurCinnamon@klangman` extension, and generates its Liquid Glass config.
- `configure-blur.py` — Writes tuned Liquid Glass dynamic blur settings (`blurType: 10`, tint `rgb(10,20,34)`) to `~/.config/cinnamon/spices/BlurCinnamon@klangman/BlurCinnamon@klangman.json`.
- `apply-settings.sh` — Applies `Glassify-Ice`, `Mint-Y-Cyan` icons, `Bibata-Modern-Ice` cursor, `Inter` / `JetBrains Mono` fonts, dark portal mode, translucent GNOME Terminal (`18%`), Flatpak overrides, enables `BlurCinnamon@klangman`, and reloads Cinnamon.
- `install.sh` — Wrapper supporting `--build-only` (compatible with `setup-all-system.sh`).
- `restore-defaults.sh` — Restores your backed-up pre-Glassify desktop settings, GTK configs, and GNOME Terminal profile, and disables `BlurCinnamon@klangman`.

## Tuning Liquid Glass

Open **System Settings → Extensions → Blur Cinnamon → ⚙️ (Configure)**:
- **Generic effect settings**: adjust *Blur intensity* (`radius`), *Opacity*, and *Tint color*.
- **Additional settings → Liquid Glass**: tweak *Refraction strength*, *Edge size*, *Rim width*, *Gloss*, and *RGB fringing*.

## Restoring Defaults

```bash
bash /home/linux/Project/system-and-themes/glassify-mint/restore-defaults.sh
```
