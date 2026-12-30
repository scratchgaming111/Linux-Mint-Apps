# Cinnamon Menu Search Fix

Fixes Cinnamon's application menu search tie-breaker so shorter matching names rank above longer ones when two apps match at the same position (for example, typing `spo` puts **Spotify** above **SpotDL Manager** instead of sorting strictly alphabetically).

## How It Works
- Copies the currently installed `/usr/share/cinnamon/applets/menu@cinnamon.org/` to `~/.local/share/cinnamon/applets/menu@cinnamon.org/`.
- Adds a shorter-name tie-breaker right before `ba.name.localeCompare(bb.name)` in `buttons.sort(...)` inside `applet.js`:
  ```js
  if (ba.name.length !== bb.name.length) {
      return ba.name.length - bb.name.length;
  }
  ```
- Reloads `menu@cinnamon.org` via D-Bus.

## Install / Re-sync / Uninstall

```bash
./install.sh              # Install or re-sync after a Cinnamon upgrade
./install.sh --uninstall  # Remove the local override and revert to stock
```

Or run `/home/linux/Project/system-and-themes/setup-all-system.sh`.

> After a Cinnamon update that changes `menu@cinnamon.org`, re-run `./install.sh` so the local override picks up upstream changes.
