### Vivobook S14 Flip TP3407SA Speaker no sound FIXED

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)

Version: `0.1.5`

### Problem
Vivobook S14 Flip (`TP3407SA`) has no built-in speaker audio out of the box (audio only works over Bluetooth or headphones).

An earlier temporary fix (see `legacy_attempt` / references below) restores partial audio, but volume is low and it can break again after system updates.


### Solution

1. **Rust I2C configurator (`asus-sound-fix`)**:
   - Auto-detects the correct I2C bus by scanning sysfs for the `TIAS2781` ACPI entry
   - Configures both TI TAS2781 amplifier chips (`0x38` left + `0x3d` right channels) at full volume
   - Uses `I2C_SLAVE_FORCE` to bypass the kernel driver lock (equivalent to `i2cset -f`)
2. **Diagnostic & management CLI (`asus-sound-fix-ctl`)**:
   - `status` (`--json`, `--read-regs`): Inspects DMI hardware info, `TIAS2781` I2C bus mapping, `i2c-dev` status, ALSA cards, `asus-sound-fix.service`, sleep hook status, and (with `--read-regs` as root) performs a **safe read-only** SMBus read of TAS2781 Book 0 Page 0 registers `0x02`, `0x0a`, and `0x0e` without resetting the amplifiers.
   - `doctor` (`--json`, `--read-regs`): Runs structured health checks (`PASS`/`WARN`/`FAIL`) with actionable remediation hints.
   - `apply` (`--force`): Checks read-only TAS2781 register state first (when root) and skips re-resetting if both `0x38` and `0x3d` are already active to avoid unnecessary speaker pops; otherwise invokes `/usr/bin/asus-sound-fix`.
   - `logs` (`-n N`): Shows recent `journalctl` entries for `asus-sound-fix.service` and `system-sleep` resume hooks.
3. **Hardened systemd integration**:
   - `systemd/asus-sound-fix.service`: Bounded POSIX `/bin/sh` wait loop (up to 15s) checking `/dev/snd/controlC*` plus systemd sandboxing (`NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`).
   - `systemd/asus-sound-fix.modules-load.conf` (`/etc/modules-load.d/asus-sound-fix.conf`): Ensures `i2c-dev` loads at boot.
   - `systemd/system-sleep/asus-sound-fix`: Unified resume hook that logs to syslog (`logger -t asus-sound-fix`) and runs `asus-sound-fix-ctl apply` cleanly after suspend/hibernate.


### Installation

#### Debian / Ubuntu (`.deb` package)

Build the reproducible `.deb` package locally and install it:

```bash
./build-deb.sh
sudo apt install ./dist/asus-sound-fix_0.1.5_amd64.deb
```

#### AUR (CachyOS / Arch Linux)

```bash
paru -S asus-sound-fix
```

#### Manual / Direct Installation

```bash
git clone https://github.com/Karso2023/vivobook_sound_fix.git
cd vivobook_sound_fix/sound-fix
cargo build --release
cd ..

sudo install -Dm755 sound-fix/target/release/sound-fix /usr/bin/asus-sound-fix
sudo install -Dm755 src/asus_sound_fix_ctl.py /usr/bin/asus-sound-fix-ctl
sudo install -Dm644 systemd/asus-sound-fix.service /usr/lib/systemd/system/asus-sound-fix.service
sudo install -Dm755 systemd/system-sleep/asus-sound-fix /usr/lib/systemd/system-sleep/asus-sound-fix
sudo install -Dm644 systemd/asus-sound-fix.modules-load.conf /etc/modules-load.d/asus-sound-fix.conf
sudo systemctl daemon-reload
sudo systemctl enable --now asus-sound-fix.service
```


### Usage (`asus-sound-fix-ctl`)

```bash
# Check hardware, service, and resume hook status
asus-sound-fix-ctl status

# Include safe read-only TAS2781 register inspection (requires root)
sudo asus-sound-fix-ctl status --read-regs

# Machine-readable JSON output
asus-sound-fix-ctl status --json

# Run structured health checks with remediation hints
asus-sound-fix-ctl doctor

# Idempotently apply amplifier configuration (skips reset if already active)
sudo asus-sound-fix-ctl apply

# Force re-applying the full register sequence
sudo asus-sound-fix-ctl apply --force

# View recent service and sleep-resume logs
asus-sound-fix-ctl logs -n 40
```


### Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```


### Supported Hardware

Confirmed working on **ASUS Vivobook S14 Flip TP3407SA**. Should work on other ASUS laptops with the same dual TI TAS2781 (`TIAS2781`) no sound issue. Open an issue if it works (or doesn't) on your model.


### Reference

- [A cool tutorial I found if you want to learn how to build your own package](https://youtu.be/_OgJhPR_CJo?si=jLLWZpZQbJQ59NaB)
- [Linux Mint Forums discussion](https://forums.linuxmint.com/viewtopic.php?t=445025&sid=d2698ea759a6284263a1a88a4aad0ca8)
- [Pretty useful temporary fix from other people](https://gist.github.com/rraks/4edddb99b50b94fe6298adbf3c9f43eb)
- [TAS2781 product details](https://www.ti.com/product/TAS2781)
- [TAS2781 documentation](https://www.ti.com/lit/ds/symlink/tas2781.pdf)
- [SmartPA speaker protection algorithm](https://www.ti.com/lit/an/slaa857/slaa857.pdf)
