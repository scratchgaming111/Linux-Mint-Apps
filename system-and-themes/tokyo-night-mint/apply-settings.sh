#!/usr/bin/env bash
set -euo pipefail

# --- Cinnamon & GTK Desktop Settings ---
gsettings set org.cinnamon.desktop.interface gtk-theme 'TokyoNight-Sapphire'
gsettings set org.cinnamon.theme name 'TokyoNight-Sapphire'
gsettings set org.cinnamon.desktop.wm.preferences theme 'TokyoNight-Sapphire'
gsettings set org.cinnamon.desktop.wm.preferences button-layout ':minimize,maximize,close'

CURSOR_THEME="Bibata-Modern-Ice"
if [[ ! -d "$HOME/.icons/$CURSOR_THEME" && ! -d "/usr/share/icons/$CURSOR_THEME" ]]; then
  if [[ -d "/usr/share/icons/Bibata-Modern-Classic" || -d "$HOME/.icons/Bibata-Modern-Classic" ]]; then
    echo "Note: $CURSOR_THEME not installed; falling back to Bibata-Modern-Classic."
    CURSOR_THEME="Bibata-Modern-Classic"
  else
    CURSOR_THEME=""
  fi
fi

gsettings set org.cinnamon.desktop.interface icon-theme 'Tokyonight-Dark-Cyan'
if [[ -n "$CURSOR_THEME" ]]; then
  gsettings set org.cinnamon.desktop.interface cursor-theme "$CURSOR_THEME"
fi
gsettings set org.cinnamon.desktop.interface cursor-size 24

gsettings set org.cinnamon.desktop.interface font-name 'Inter 10'
gsettings set org.cinnamon.desktop.wm.preferences titlebar-font 'Inter SemiBold 10'

# --- GNOME / Libadwaita / Portal Dark Mode ---
gsettings set org.gnome.desktop.interface color-scheme 'prefer-dark'
gsettings set org.gnome.desktop.interface font-name 'Inter 10'
gsettings set org.gnome.desktop.interface document-font-name 'Inter 10'
gsettings set org.gnome.desktop.interface monospace-font-name 'JetBrains Mono 10'
if [[ -n "$CURSOR_THEME" ]]; then
  gsettings set org.gnome.desktop.interface cursor-theme "$CURSOR_THEME"
fi
gsettings set org.x.apps.portal color-scheme 'prefer-dark' 2>/dev/null || true

# --- GTK3 & GTK4 settings.ini (prefer dark theme everywhere) ---
for gtk_cfg_dir in "$HOME/.config/gtk-3.0" "$HOME/.config/gtk-4.0"; do
  mkdir -p "$gtk_cfg_dir"
  cat << EOF > "$gtk_cfg_dir/settings.ini"
[Settings]
gtk-theme-name=TokyoNight-Sapphire
gtk-icon-theme-name=Tokyonight-Dark-Cyan
${CURSOR_THEME:+gtk-cursor-theme-name=$CURSOR_THEME}
gtk-cursor-theme-size=24
gtk-font-name=Inter 10
gtk-application-prefer-dark-theme=1
EOF
done

# --- GNOME Terminal Tokyo Night Profile ---
if gsettings list-schemas | grep -qx 'org.gnome.Terminal.ProfilesList'; then
  TERM_PROFILE_ID="$(gsettings get org.gnome.Terminal.ProfilesList default | tr -d "'")"
  if [[ -n "$TERM_PROFILE_ID" ]]; then
    TERM_PATH="/org/gnome/terminal/legacy/profiles:/:$TERM_PROFILE_ID/"
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" visible-name 'Tokyo Night Sapphire'
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" use-theme-colors false
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" use-theme-transparency false
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" use-transparent-background true
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" background-transparency-percent 8
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" background-color 'rgb(26,27,38)'
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" foreground-color 'rgb(192,202,245)'
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" bold-is-bright true
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" cursor-colors-set true
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" cursor-background-color 'rgb(125,207,255)'
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" cursor-foreground-color 'rgb(22,22,30)'
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" use-system-font false
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" font 'JetBrains Mono 11'
    gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" palette "['rgb(21,22,30)', 'rgb(247,118,142)', 'rgb(158,206,106)', 'rgb(224,175,104)', 'rgb(122,162,247)', 'rgb(187,154,247)', 'rgb(125,207,255)', 'rgb(169,177,214)', 'rgb(65,72,104)', 'rgb(247,118,142)', 'rgb(158,206,106)', 'rgb(224,175,104)', 'rgb(122,162,247)', 'rgb(187,154,247)', 'rgb(125,207,255)', 'rgb(192,202,245)']"
  fi
fi

# --- Flatpak Theme & Icon Access ---
if command -v flatpak >/dev/null 2>&1; then
  flatpak override --user \
    --filesystem=xdg-data/themes:ro \
    --filesystem=xdg-data/icons:ro \
    --filesystem="$HOME/.themes:ro" \
    --filesystem="$HOME/.icons:ro" \
    --filesystem=xdg-config/gtk-3.0:ro \
    --filesystem=xdg-config/gtk-4.0:ro \
    --env=GTK_THEME=TokyoNight-Sapphire
fi

# --- Qt5ct / Qt6ct Tokyo Night Color Scheme (ready if qt5ct/qt6ct are installed) ---
for qtdir in "$HOME/.config/qt5ct" "$HOME/.config/qt6ct"; do
  mkdir -p "$qtdir/colors"
  cat << 'EOF' > "$qtdir/colors/TokyoNight-Sapphire.conf"
[ColorScheme]
active_colors=#ffc0caf5, #ff24283b, #ff292e42, #ff1f2335, #ff16161e, #ff24283b, #ffc0caf5, #ffffffff, #ffc0caf5, #ff1f2335, #ff1a1b26, #ff15161e, #ff7aa2f7, #ff16161e, #ff7dcfff, #ffbb9af7, #ff16161e, #ffc0caf5, #ff24283b, #ffc0caf5, #80c0caf5
disabled_colors=#ff565f89, #ff1f2335, #ff24283b, #ff1a1b26, #ff16161e, #ff1f2335, #ff565f89, #ff565f89, #ff565f89, #ff1a1b26, #ff16161e, #ff15161e, #ff292e42, #ff565f89, #ff565f89, #ff565f89, #ff16161e, #ff565f89, #ff1f2335, #ff565f89, #80565f89
inactive_colors=#ffc0caf5, #ff24283b, #ff292e42, #ff1f2335, #ff16161e, #ff24283b, #ffc0caf5, #ffffffff, #ffc0caf5, #ff1f2335, #ff1a1b26, #ff15161e, #ff414868, #ffc0caf5, #ff7dcfff, #ffbb9af7, #ff16161e, #ffc0caf5, #ff24283b, #ffc0caf5, #80c0caf5
EOF
done

echo "Applied TokyoNight-Sapphire settings."
