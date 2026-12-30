# Project Menu Category

Creates a dedicated **Project** category in the desktop application menu (Cinnamon / XDG-compatible desktops) so custom apps from `/home/linux/Project` are grouped together.

## What It Matches
- Any `.desktop` entry declaring `Projects`, `Project`, or `X-Project` in `Categories=`
- Existing custom project `.desktop` files that may not yet have been reinstalled with `Projects;` in `/usr/share/applications/` (`battery-manager.desktop`, `mint-driver.desktop`, `pixel-watch-connect.desktop`, `uncensored-ai-control.desktop`, `win-usb-flasher.desktop`, `hitman3-smf.desktop`, `sung-discord.desktop`, `io.github.yappologistic.sung-next.desktop`)

## Install / Uninstall

```bash
./install.sh
./install.sh --uninstall
```

Or run `/home/linux/Project/system-and-themes/setup-all-system.sh`.

## Convention for Future Apps
Add `Projects;` (or `X-Project;`) to `Categories=` in the app's `.desktop` file under `packaging/usr/share/applications/`. Keep standard freedesktop categories alongside it if you also want the app listed in `System`, `Utility`, `Development`, etc.
