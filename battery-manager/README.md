# Battery Health Manager

Native Linux GTK 3 desktop app, CLI, and background telemetry daemon for monitoring laptop battery health, managing hardware charge thresholds, and automating power profiles.

## Features

- **Live Battery Health & Telemetry (`sysfs`)**: Reads design vs. full charge capacity (Wh), wear percentage, cycle count, instantaneous power draw (W), voltage, ETA, temperature (`hwmon`), and AC adapter status directly from `/sys/class/power_supply`. Automatically separates peripheral HID batteries from primary laptop batteries.
- **Hardware Charge Limit Control**: One-click longevity presets (**60% Maximum Lifespan**, **80% Balanced Care**, **100% Full Travel**) plus custom `40%–100%` threshold slider via `charge_control_end_threshold` and `pkexec`/Polkit.
- **Boot Persistence**: Saves your chosen charge limit to `/etc/battery-manager/threshold.conf` and restores it cleanly at boot via `battery-manager-restore.service`.
- **Historical Telemetry & Cairo Charts**: Background daemon logs samples and power events to SQLite (`~/.local/share/battery-manager/history.db`), rendered with interactive Cairo charts (`24h`, `7d`, `30d`, `All`) and CSV/JSON export.
- **Smart Automation & Alerts**: Auto-switch `powerprofilesctl` profiles when plugging/unplugging AC power, plus edge-triggered desktop notifications for low battery, charge target reminders, and high power draw.

## Usage

### Run from source
```bash
PYTHONPATH=src python3 -m battery_manager             # Launch GTK 3 GUI
PYTHONPATH=src python3 -m battery_manager --tray      # Launch minimized to system tray
PYTHONPATH=src python3 -m battery_manager status      # Live CLI report
PYTHONPATH=src python3 -m battery_manager status --json
PYTHONPATH=src python3 -m battery_manager threshold balanced   # Set 80% limit
PYTHONPATH=src python3 -m battery_manager profile power-saver
PYTHONPATH=src python3 -m battery_manager history --hours 24
PYTHONPATH=src python3 -m battery_manager history --export ~/battery.csv
PYTHONPATH=src python3 -m battery_manager --daemon    # Run background daemon
```

### Build & Install `.deb`
```bash
./build-deb.sh
sudo apt install ./dist/battery-manager_1.0.1_all.deb
```

### Run Tests
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
