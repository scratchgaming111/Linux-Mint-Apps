#!/usr/bin/env bash
set -euo pipefail

# Restore original Linux Mint 22.3 Cinnamon theme settings
gsettings set org.cinnamon.desktop.interface gtk-theme 'Mint-Y-Aqua'
gsettings set org.cinnamon.theme name 'Mint-Y-Dark-Aqua'
gsettings set org.cinnamon.desktop.wm.preferences theme 'Mint-Y'
gsettings set org.cinnamon.desktop.wm.preferences button-layout ':minimize,maximize,close'
gsettings set org.cinnamon.desktop.interface icon-theme 'Mint-Y-Sand'
gsettings set org.cinnamon.desktop.interface cursor-theme 'Bibata-Modern-Classic'
gsettings set org.cinnamon.desktop.interface font-name 'Ubuntu 10'
gsettings set org.cinnamon.desktop.wm.preferences titlebar-font 'Ubuntu Medium 10'
gsettings set org.gnome.desktop.interface color-scheme 'default'
gsettings set org.gnome.desktop.interface font-name 'Ubuntu 10'
gsettings set org.gnome.desktop.interface cursor-theme 'Bibata-Modern-Classic'
gsettings set org.x.apps.portal color-scheme 'default' 2>/dev/null || true

# Remove GTK4 libadwaita theme symlinks and GTK3 settings.ini
rm -rf "$HOME/.config/gtk-4.0/"{assets,gtk.css,gtk-dark.css}
rm -f "$HOME/.config/gtk-3.0/settings.ini"

# Restore GNOME Terminal if backup exists
BACKUP_TERM="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/backup/gnome-terminal.dconf"
if [[ -s "$BACKUP_TERM" ]]; then
  dconf load /org/gnome/terminal/ < "$BACKUP_TERM"
fi

# Reset Flatpak theme overrides
flatpak override --user --reset 2>/dev/null || true

echo "Restored original Mint-Y defaults."
