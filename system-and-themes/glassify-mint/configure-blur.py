#!/usr/bin/env python3
"""Generate Blur Cinnamon (BlurCinnamon@klangman) config tuned for Glassify-Ice Liquid Glass."""

import json
import os
import sys
from pathlib import Path

EXT_UUID = "BlurCinnamon@klangman"


def main() -> int:
    target_home = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home()
    schema_path = target_home / ".local/share/cinnamon/extensions" / EXT_UUID / "6.0/settings-schema.json"
    if not schema_path.is_file():
        print(f"ERROR: Blur Cinnamon schema not found at {schema_path}", file=sys.stderr)
        return 1

    with schema_path.open("r", encoding="utf-8") as f:
        schema = json.load(f)

    # Glassify-Ice: Dark smoked glass + cool ice-blue/cyan tint + Liquid Glass dynamic blur
    # BlurType enum: 7 = DualKawase (static), 9 = LiquidGlass (static), 10 = DynamicLG (Liquid Glass dynamic)
    overrides = {
        # Active desktop components
        "enable-panels-effects": True,
        "enable-popup-effects": True,
        "enable-notification-effects": True,
        "enable-osd-effects": True,
        "enable-appswitcher-effects": True,
        "enable-tooltips-effects": True,
        "enable-overview-effects": True,
        "enable-expo-effects": True,
        "enable-window-effects": True,
        "enable-desktop-effects": False,
        "enable-desklet-effects": False,
        "focused-window-backlight": 0,

        # Generic effect settings (Dark smoked ice-blue Liquid Glass)
        "opacity": 36,
        "blendColor": "rgb(10,20,34)",
        "blurType": 10,
        "radius": 28,
        "saturation": 115,
        "grain": 1.5,

        # Liquid Glass shader settings
        "effect-specific-type": 1,
        "liquid-glass-strength": 0.48,
        "liquid-glass-edge-size": 22,
        "liquid-glass-rim-width": 4.6,
        "liquid-glass-falloff": 2.4,
        "liquid-glass-gloss": 0.62,
        "liquid-glass-backdrop-zoom": 1.03,
        "liquid-glass-shadow": 0.34,
        "liquid-glass-rgb-fringing": 0.10,
        "liquid-glass-texture-repeat": 0,

        # Panels — sleek translucent smoked glass strip with crisp edge refraction
        "enable-panels-override": True,
        "allow-transparent-color-panels": True,
        "no-panel-effects-maximized": False,
        "hover-brighten-panels": True,
        "dim-panel-hover": False,
        "panels-opacity": 34,
        "panels-blendColor": "rgb(10,20,34)",
        "panels-blurType": 10,
        "panels-radius": 26,
        "panels-saturation": 120,
        "panels-grain": 1.5,

        # Popup & Applet Menus — frosted Liquid Glass cards
        "enable-popup-override": True,
        "allow-transparent-color-popup": True,
        "popup-applet-menu-effects": True,
        "popup-panel-menu-effects": True,
        "popup-title-menu-effects": True,
        "popup-opacity": 44,
        "popup-accent-opacity": 52,
        "popup-blendColor": "rgb(10,19,32)",
        "popup-blurType": 10,
        "popup-radius": 30,
        "popup-saturation": 115,
        "popup-grain": 1.5,

        # Notifications — crisp smoked glass popups
        "enable-notification-override": True,
        "allow-transparent-color-notifications": True,
        "notification-opacity": 46,
        "notification-blendColor": "rgb(10,19,32)",
        "notification-blurType": 10,
        "notification-radius": 30,
        "notification-saturation": 115,
        "notification-grain": 1.5,

        # OSD — volume / brightness / workspace Liquid Glass overlays
        "enable-osd-override": True,
        "allow-transparent-color-osd": True,
        "osd-slider-effects": True,
        "osd-workspace-effects": True,
        "osd-opacity": 48,
        "osd-blendColor": "rgb(10,19,32)",
        "osd-blurType": 10,
        "osd-radius": 30,
        "osd-saturation": 115,
        "osd-grain": 1.5,

        # Alt-Tab Switcher
        "enable-appswitcher-override": True,
        "allow-transparent-color-switcher": True,
        "appswitcher-opacity": 42,
        "appswitcher-blendColor": "rgb(10,20,34)",
        "appswitcher-blurType": 10,
        "appswitcher-radius": 30,
        "appswitcher-saturation": 115,
        "appswitcher-grain": 1.5,

        # Tooltips
        "enable-tooltips-override": True,
        "allow-transparent-color-tooltips": True,
        "tooltips-opacity": 52,
        "tooltips-blendColor": "rgb(10,19,32)",
        "tooltips-blurType": 10,
        "tooltips-radius": 24,
        "tooltips-saturation": 110,
        "tooltips-grain": 1.0,

        # Overview & Expo (support static blur types only -> Dual Kawase 7)
        "enable-overview-override": True,
        "overview-opacity": 42,
        "overview-blendColor": "rgb(10,18,30)",
        "overview-blurType": 7,
        "overview-radius": 22,
        "overview-saturation": 110,
        "overview-grain": 1.5,

        "enable-expo-override": True,
        "expo-opacity": 42,
        "expo-blendColor": "rgb(10,18,30)",
        "expo-blurType": 7,
        "expo-radius": 22,
        "expo-saturation": 110,
        "expo-grain": 1.5,

        # Translucent terminal windows — Liquid Glass behind transparent terminals
        "windows-opaque-maximized": False,
        "windows-titlebar-blur": False,
        "windows-rounded-corners-sync": True,
        "windows-atrifact-mitigation": True,
        "windows-compiz-mitigation": True,

        # Mark as configured
        "new-install": 0,
        "ext-version": "2.8.0",
        "is-wayland": False,
    }

    terminal_apps = {
        "org.gnome.Terminal.desktop",
        "org.gnome.Ptyxis.desktop",
        "Alacritty.desktop",
        "kitty.desktop",
        "org.kde.konsole.desktop",
        "com.gexperts.Tilix.desktop",
    }

    config = {}
    for key, val in schema.items():
        if isinstance(val, dict):
            entry = dict(val)
            if "default" in entry:
                if key == "windows-inclusion-list":
                    items = []
                    for item in entry["default"]:
                        new_item = dict(item)
                        if new_item.get("application") in terminal_apps:
                            new_item["enabled"] = True
                            new_item["override"] = True
                            new_item["opacity"] = 18
                            new_item["color"] = "rgb(10,18,30)"
                            new_item["blurtype"] = 10
                            new_item["radius"] = 26
                            new_item["saturation"] = 115
                            new_item["corner_radius"] = 10
                        items.append(new_item)
                    entry["value"] = items
                elif key in overrides:
                    entry["value"] = overrides[key]
                else:
                    entry["value"] = entry["default"]
            config[key] = entry
        else:
            config[key] = val

    out_dir = target_home / ".config/cinnamon/spices" / EXT_UUID
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{EXT_UUID}.json"
    with out_file.open("w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)
        f.write("\n")

    print(f"Wrote Blur Cinnamon Liquid Glass config to {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
