# Workspace Conventions

## Default Dark Theme Policy
All current and future desktop, CLI, and web projects in `/home/linux/Project` **must default to a dark theme** matching the system `TokyoNight-Sapphire` desktop theme:

- **PyQt6 / Qt apps**: Apply a dark stylesheet at startup (`QMainWindow`, `QWidget`, inputs, tables, headers, scrollbars, tabs, dialogs):
  - Window / base background: `#161822`
  - Sidebar / deeper surface: `#12141c`
  - Cards / GroupBoxes: `#1e2230` (border `#2d3348`)
  - Input fields / tables / lists: `#141722` (border `#333b54`)
  - Primary text: `#e2e8f0` (headings `#f8fafc`)
  - Muted / helper text: `#94a3b8`
  - Accents: `#7dcfff`, `#7aa2f7`
  - Status badges: dark translucent backgrounds (`#14332a`/`#4ade80` ok, `#362814`/`#fbbf24` warn, `#3a1922`/`#fb7185` error, `#172a45`/`#7dcfff` info)
- **GTK 3 / GTK 4 / libadwaita apps**: Rely on system theme variables (`@theme_base_color`, `@theme_fg_color`, `@borders`) and translucent `rgba(...)` badges with high-contrast text — never hardcode bright pastel/white backgrounds (`#ffffff`, `#f6f8fa`, `#e8f5e9`, etc.).
- **Web / Android / Wear OS apps**: Default to dark surfaces with light text and high-contrast accents.

## .deb Build & Output Convention
- All current and future custom `.deb`-based Linux apps in `/home/linux/Project` should live under `/home/linux/Project/linux-apps/<app-name>/` and include a `build-deb.sh` (or `build_deb.sh`) script that outputs its built `.deb` to `<app-name>/dist/`.
- Whenever building or adding a custom `.deb` app, run `/home/linux/Project/linux-apps/build-all-debs.sh` (or copy the built `.deb` directly) so the final package is collected in `/home/linux/Project/deb-output/`.
- `/home/linux/Project/deb-output/` is the centralized output folder for all built `.deb` packages (gitignored via `.gitignore`).
- Include `Projects;` (or `X-Project;`) in `Categories=` of each custom app's `packaging/usr/share/applications/*.desktop` entry so it appears in the **Project** application menu category managed by `/home/linux/Project/system-and-themes/project-menu-category/`.

## Game Mods Setup Convention
- Place all current and future game mod menu projects under `/home/linux/Project/game-mods/<mod-name>/` with an `install.sh` (or `install_mod.sh`/`install-mod.sh`) and/or a `build-deb.sh` (`build_deb.sh`).
- Run `/home/linux/Project/game-mods/setup-all-mods.sh` to dynamically discover and set up all mods; any `.deb` packages built from `game-mods/` are collected into `/home/linux/Project/deb-output/`.

## Wear OS / Watch Setup Convention
- Place all current and future Wear OS watch apps under `/home/linux/Project/watch/<app-name>/` with a `deploy.sh` (and/or `build-apk.sh`/`build_apk.sh` and `gradlew`).
- Run `/home/linux/Project/watch/setup-all-watch.sh` (or with `--build-only` to skip ADB deploy) to dynamically discover, build/deploy all watch apps, and collect built `.apk` files into `/home/linux/Project/watch-output/` (gitignored via `.gitignore`).

## System & Themes Setup Convention
- Place all current and future system tweaks and themes under `/home/linux/Project/system-and-themes/<name>/` with a `build-deb.sh` (`build_deb.sh`), `install.sh` (`setup.sh`), and/or `build-theme.sh` (+ `apply-settings.sh`).
- Run `/home/linux/Project/system-and-themes/setup-all-system.sh` (use `--build-only` to avoid changing live desktop settings) to dynamically discover and build/install everything; any `.deb` packages built from `system-and-themes/` are collected into `/home/linux/Project/deb-output/`.
