# Dark Theme Default (`Mint-Y-Dark-Aqua`)

User-level script that configures Linux Mint / Cinnamon so apps default to dark mode consistently using `Mint-Y-Dark-Aqua` (matching the existing panel theme and preserving the current icon and cursor themes).

## What It Configures

- **Cinnamon / GNOME / MATE / XApp Portal (`gsettings`)**:
  - Sets `gtk-theme` to `Mint-Y-Dark-Aqua` (and `org.cinnamon.theme name` to `Mint-Y-Dark-Aqua`).
  - Sets `org.gnome.desktop.interface color-scheme` and `org.x.apps.portal color-scheme` to `'prefer-dark'` so XDG Desktop Portal reports `uint32 1` (dark) to browsers, Electron apps, Flatpaks, libadwaita, and Qt apps.
- **GTK 2 / 3 / 4**:
  - Writes `~/.config/gtk-3.0/settings.ini` and `~/.config/gtk-4.0/settings.ini` with `gtk-application-prefer-dark-theme=1`.
  - Removes conflicting `gtk-4.0` CSS symlinks (such as leftover `TokyoNight-Sapphire` links).
  - Updates `~/.gtkrc-2.0` while preserving existing `include` directives.
- **Qt5 / Qt6**:
  - Sets `QT_QPA_PLATFORMTHEME=gtk3` in `~/.config/environment.d/90-dark-theme.conf` and `~/.xprofile` (uses the installed `qt5-gtk-platformtheme` / `qt6-gtk-platformtheme` plugins).
- **Flatpak**:
  - Adds read-only user overrides for `gtk-3.0`, `gtk-4.0`, `xdg-data/themes`, and `xdg-data/icons`.
  - Copies `/usr/share/themes/Mint-Y-Dark-Aqua` into `~/.local/share/themes/` so sandboxed apps can read it.
- **Per-app defaults**:
  - **Xed**: `prefer-dark-theme = true`, syntax scheme `oblivion`.
  - **Drawing**: `dark-theme-variant = true`.
  - **RStudio**: `editor_theme = "Tomorrow Night"` in `~/.config/rstudio/rstudio-prefs.json`.

## Usage

```bash
chmod +x install.sh
./install.sh
```

You can also pass a different theme name (and optional window manager theme):

```bash
./install.sh Mint-Y-Dark Mint-Y
```

> **Note:** `tokyo-night-mint` is also located under `/home/linux/Project/system-and-themes/`. Running `setup-all-system.sh` without `--build-only` will apply `tokyo-night-mint` after `dark-theme-default` alphabetically and overwrite these settings.
