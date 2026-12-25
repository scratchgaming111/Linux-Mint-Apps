#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  echo "Please run this script as your regular user (not with sudo)." >&2
  echo "It will prompt for sudo only when installing .deb packages and APT dependencies." >&2
  exit 1
fi

PROJECTS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REAL_ROOT="$(cd "$PROJECTS_ROOT" && pwd -P)"

# Ensure /home/linux/Projects symlink exists when located at /home/linux/Project
if [[ "$REAL_ROOT" == "/home/linux/Project" && ! -e "/home/linux/Projects" ]]; then
  ln -s "$REAL_ROOT" "/home/linux/Projects"
fi

echo "==> [1/6] Setting up Cinnamon 'Projects' menu category..."
mkdir -p "$HOME/.local/share/desktop-directories" "$HOME/.config/menus/applications-merged"

cat << 'EOF' > "$HOME/.local/share/desktop-directories/projects.directory"
[Desktop Entry]
Type=Directory
Name=Projects
Comment=Local Linux Mint projects
Icon=applications-development
EOF

cat << 'EOF' > "$HOME/.config/menus/applications-merged/projects.menu"
<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN"
"http://www.freedesktop.org/standards/menu-spec/1.0/menu.dtd">
<Menu>
  <Name>Applications</Name>
  <Menu>
    <Name>Projects</Name>
    <Directory>projects.directory</Directory>
    <Include>
      <Category>Projects</Category>
    </Include>
  </Menu>
</Menu>
EOF

echo "==> [2/6] Building missing .deb packages..."
DEB_PROJECTS=(
  linux-apps/agy-autopilot
  linux-apps/battery-manager
  linux-apps/deb-manager
  linux-apps/env-manager
  linux-apps/face-id-login
  linux-apps/github-uploader
  linux-apps/mint-driver
  linux-apps/script2deb
  linux-apps/script-runner
  linux-apps/spotdl-manager
  linux-apps/timestats
  linux-apps/ventoy-manager
  system-and-themes/vivobook_sound_fix
)

DEB_FILES=()

find_latest_deb() {
  local dist_dir="$1/dist"
  find "$dist_dir" -maxdepth 1 -type f -name '*.deb' 2>/dev/null | sort -V | tail -n 1
}

for proj in "${DEB_PROJECTS[@]}"; do
  proj_dir="$PROJECTS_ROOT/$proj"
  deb="$(find_latest_deb "$proj_dir")"
  if [[ -z "$deb" ]]; then
    echo "    Building $proj..."
    chmod +x "$proj_dir/build-deb.sh"
    (cd "$proj_dir" && ./build-deb.sh)
    deb="$(find_latest_deb "$proj_dir")"
  else
    echo "    Using existing $(basename "$deb")"
  fi
  DEB_FILES+=("$deb")
done

echo "==> [3/6] Checking hitman3-smf-linux .deb..."
HITMAN_DIR="$PROJECTS_ROOT/game-mods/hitman3-smf-linux"
HITMAN_DEB="$(find_latest_deb "$HITMAN_DIR")"
if [[ -z "$HITMAN_DEB" ]]; then
  SMF_DIR="$HITMAN_DIR/smf"
  if [[ ! -f "$SMF_DIR/compiled/main.js" || ! -d "$SMF_DIR/Mod Manager/dist/linux-unpacked" ]]; then
    echo "    hitman3-smf-linux runtime artifacts missing; installing build tools and compiling SMF..."
    sudo apt-get update
    sudo apt-get install -y nodejs npm cargo rustc build-essential
    (
      cd "$SMF_DIR/rust"
      npx --yes yarn@3.6.0 install
      npx --yes yarn@3.6.0 build
      cp "$SMF_DIR/rust/index.d.ts" "$SMF_DIR/src/smf-rust.d.ts"
      cp "$SMF_DIR/rust/"*.node "$SMF_DIR/src/smf-rust.node"
    )
    (
      cd "$SMF_DIR"
      npm install
      npm install --no-save piscina@3.1.0
      ./node_modules/.bin/tsc --skipLibCheck --noEmitOnError false || true
      cp "$SMF_DIR/src/smf-rust.node" "$SMF_DIR/compiled/smf-rust.node"
    )
    (
      cd "$SMF_DIR/Mod Manager"
      npm install
      npm run build:linux
    )
  fi
  if [[ ! -f "$SMF_DIR/For Build/config.json" ]]; then
    cat << 'EOF' > "$SMF_DIR/For Build/config.json"
{
    "runtimePath": "../Runtime",
    "retailPath": "../Retail",
    "skipIntro": false,
    "outputToSeparateDirectory": false,
    "loadOrder": [],
    "modOptions": {},
    "outputConfigToAppDataOnDeploy": true,
    "knownMods": []
}
EOF
  fi
  chmod +x "$HITMAN_DIR/build-deb.sh"
  (cd "$HITMAN_DIR" && ./build-deb.sh)
  HITMAN_DEB="$(find_latest_deb "$HITMAN_DIR")"
else
  echo "    Using existing $(basename "$HITMAN_DEB")"
fi
DEB_FILES+=("$HITMAN_DEB")

echo "==> [4/6] Installing all .deb packages and APT dependencies (requires sudo)..."
sudo apt-get update
sudo apt-get install -y xdelta3 "${DEB_FILES[@]}"

echo "==> [5/6] Setting up tokyo-night-mint theme, icons, cursors, and fonts..."
THEME_PROJ="$PROJECTS_ROOT/system-and-themes/tokyo-night-mint"
mkdir -p "$HOME/.local/share/fonts" "$HOME/.themes" "$HOME/.icons"

if [[ -d "$THEME_PROJ/tools/font-root/usr/share/fonts" ]]; then
  cp -an "$THEME_PROJ/tools/font-root/usr/share/fonts/"* "$HOME/.local/share/fonts/" 2>/dev/null || true
  fc-cache -f "$HOME/.local/share/fonts" >/dev/null 2>&1 || true
fi

if [[ ! -d "$HOME/.icons/Bibata-Modern-Ice" ]]; then
  tmp_cursor="$(mktemp -d)"
  curl -fsSL "https://github.com/ful1e5/Bibata_Cursor/releases/download/v2.0.7/Bibata-Modern-Ice.tar.xz" -o "$tmp_cursor/bibata.tar.xz"
  tar -xf "$tmp_cursor/bibata.tar.xz" -C "$HOME/.icons/"
  rm -rf "$tmp_cursor"
fi

if [[ ! -d "$HOME/.themes/Tokyonight-Dark" || ! -d "$HOME/.icons/Tokyonight-Dark-Cyan" ]]; then
  VENDOR_THEME="$THEME_PROJ/vendor/Tokyo-Night-GTK-Theme"
  if [[ ! -f "$VENDOR_THEME/themes/install.sh" ]]; then
    tmp_theme="$(mktemp -d)"
    curl -fsSL "https://github.com/Fausto-Korpsvart/Tokyonight-GTK-Theme/archive/refs/heads/master.tar.gz" -o "$tmp_theme/tokyonight.tar.gz"
    tar -xzf "$tmp_theme/tokyonight.tar.gz" -C "$tmp_theme"
    mkdir -p "$VENDOR_THEME"
    cp -a "$tmp_theme"/Tokyonight-GTK-Theme-master/* "$VENDOR_THEME/"
    rm -rf "$tmp_theme"
  fi
  cp -a "$VENDOR_THEME/icons/Tokyonight-Dark-Cyan" "$HOME/.icons/"
  PATH="$THEME_PROJ/tools/bin:$PATH" "$VENDOR_THEME/themes/install.sh" -n Tokyonight -c dark
fi

(
  cd "$THEME_PROJ"
  chmod +x build-theme.sh apply-settings.sh
  ./build-theme.sh
  ./apply-settings.sh
)

echo "==> [6/6] Checking Steam mod projects..."
AOH2_INSTALLED=false
for candidate in \
  "$HOME/.steam/steam/steamapps/common/AoCII" \
  "$HOME/.local/share/Steam/steamapps/common/AoCII" \
  "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/AoCII"; do
  if [[ -d "$candidate" ]]; then
    AOH2_INSTALLED=true
    break
  fi
done

if [[ "$AOH2_INSTALLED" == true ]]; then
  echo "    Installing aoh2-ai-mod-menu..."
  chmod +x "$PROJECTS_ROOT/game-mods/aoh2-ai-mod-menu/install.sh"
  "$PROJECTS_ROOT/game-mods/aoh2-ai-mod-menu/install.sh"
else
  echo "    Skipping aoh2-ai-mod-menu (Age of History II Steam folder not found)."
fi

COOKIE_DIR="$HOME/.steam/debian-installation/steamapps/common/Cookie Clicker/resources/app/mods/local"
if [[ -d "$COOKIE_DIR" ]]; then
  echo "    Installing cookie-clicker-mod-menu..."
  chmod +x "$PROJECTS_ROOT/game-mods/cookie-clicker-mod-menu/install.sh"
  "$PROJECTS_ROOT/game-mods/cookie-clicker-mod-menu/install.sh"
else
  echo "    Skipping cookie-clicker-mod-menu (Cookie Clicker Steam mods folder not found)."
fi

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi

echo ""
echo "All available projects and dependencies have been installed."
echo "Check the 'Projects' category in your Cinnamon Applications menu."
