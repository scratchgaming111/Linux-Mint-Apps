#!/usr/bin/env python3
"""Diagnostic and management CLI for asus-sound-fix (TAS2781 amplifier fix)."""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass
import errno
import fcntl
import glob
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable, Sequence

VERSION = "0.1.5"

# Linux I2C / SMBus ioctl constants (<linux/i2c-dev.h>, <linux/i2c.h>)
I2C_SLAVE_FORCE = 0x0706
I2C_SMBUS = 0x0720
I2C_SMBUS_READ = 1
I2C_SMBUS_BYTE_DATA = 2

# TAS2781 hardware layout on ASUS Vivobook S14 Flip TP3407SA
CHIP_SPECS: tuple[tuple[int, str, int], ...] = (
    (0x38, "left", 0x1E),
    (0x3D, "right", 0x2E),
)
REG_POWER_MODE = 0x02
REG_TDM_SLOT = 0x0A
REG_MISC_CFG = 0x0E
EXPECTED_REG_0E = 0xC4

SERVICE_NAME = "asus-sound-fix.service"
DEFAULT_BINARY_PATH = "/usr/bin/asus-sound-fix"
DEFAULT_SLEEP_HOOK_PATHS = (
    "/usr/lib/systemd/system-sleep/asus-sound-fix",
    "/lib/systemd/system-sleep/asus-sound-fix",
)
DEFAULT_UNIT_PATHS = (
    "/etc/systemd/system/asus-sound-fix.service",
    "/usr/lib/systemd/system/asus-sound-fix.service",
    "/lib/systemd/system/asus-sound-fix.service",
)
DEFAULT_MODULES_LOAD_PATH = "/etc/modules-load.d/asus-sound-fix.conf"

_I2C_BUS_RE = re.compile(r"^i2c-(\d+)$")
_ALSA_CARD_RE = re.compile(r"^\s*(\d+)\s+\[([^\]]+)\]:\s*(.+?)\s*$")


class _I2cSmbusData(ctypes.Union):
    _fields_ = [
        ("byte", ctypes.c_uint8),
        ("word", ctypes.c_uint16),
        ("block", ctypes.c_uint8 * 34),
    ]


class _I2cSmbusIoctlData(ctypes.Structure):
    _fields_ = [
        ("read_write", ctypes.c_uint8),
        ("command", ctypes.c_uint8),
        ("size", ctypes.c_uint32),
        ("data", ctypes.POINTER(_I2cSmbusData)),
    ]


@dataclass(frozen=True)
class SystemPaths:
    """Filesystem paths used for hardware and service inspection."""

    dmi_dir: Path = Path("/sys/class/dmi/id")
    i2c_sysfs_dir: Path = Path("/sys/bus/i2c/devices")
    i2c_dev_module_dir: Path = Path("/sys/module/i2c_dev")
    dev_dir: Path = Path("/dev")
    asound_cards_file: Path = Path("/proc/asound/cards")
    snd_dev_dir: Path = Path("/dev/snd")
    binary_path: Path = Path(DEFAULT_BINARY_PATH)
    sleep_hook_paths: tuple[Path, ...] = tuple(Path(p) for p in DEFAULT_SLEEP_HOOK_PATHS)
    unit_paths: tuple[Path, ...] = tuple(Path(p) for p in DEFAULT_UNIT_PATHS)
    modules_load_path: Path = Path(DEFAULT_MODULES_LOAD_PATH)


def _read_text_optional(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def read_dmi_info(paths: SystemPaths = SystemPaths()) -> dict[str, Any]:
    """Read DMI vendor/model fields from sysfs."""
    sys_vendor = _read_text_optional(paths.dmi_dir / "sys_vendor")
    product_name = _read_text_optional(paths.dmi_dir / "product_name")
    board_name = _read_text_optional(paths.dmi_dir / "board_name")

    vendor_lower = (sys_vendor or "").lower()
    model_text = f"{product_name or ''} {board_name or ''}".lower()
    is_asus = "asus" in vendor_lower
    is_tp3407sa = "tp3407sa" in model_text

    return {
        "sys_vendor": sys_vendor,
        "product_name": product_name,
        "board_name": board_name,
        "is_asus": is_asus,
        "is_tp3407sa": is_tp3407sa,
    }


def _extract_bus_from_path_parts(path_obj: Path) -> int | None:
    for part in reversed(path_obj.parts):
        match = _I2C_BUS_RE.match(part)
        if match:
            return int(match.group(1))
    return None


def _extract_i2c_bus(entry: Path) -> int | None:
    """Resolve an I2C sysfs device symlink/path to its numeric bus index."""
    candidates: list[Path] = []
    if entry.is_symlink():
        try:
            candidates.append(Path(os.readlink(entry)))
        except OSError:
            pass
    try:
        candidates.append(entry.resolve())
    except OSError:
        pass

    for candidate in candidates:
        bus = _extract_bus_from_path_parts(candidate)
        if bus is not None:
            return bus
    return None


def find_tias2781_devices(paths: SystemPaths = SystemPaths()) -> list[dict[str, Any]]:
    """Scan /sys/bus/i2c/devices for ACPI TIAS2781 entries and map to i2c-<N>."""
    results: list[dict[str, Any]] = []
    if not paths.i2c_sysfs_dir.exists():
        return results

    try:
        entries = sorted(paths.i2c_sysfs_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return results

    for entry in entries:
        hid = _read_text_optional(entry / "firmware_node" / "hid")
        modalias = _read_text_optional(entry / "modalias")
        dev_name = _read_text_optional(entry / "name")

        matched_by: list[str] = []
        if "TIAS2781" in entry.name.upper():
            matched_by.append("sysfs_name")
        if hid and "TIAS2781" in hid.upper():
            matched_by.append("firmware_node/hid")
        if modalias and "TIAS2781" in modalias.upper():
            matched_by.append("modalias")
        if dev_name and "TIAS2781" in dev_name.upper():
            matched_by.append("name")

        if not matched_by:
            continue

        bus = _extract_i2c_bus(entry)
        dev_node = str(paths.dev_dir / f"i2c-{bus}") if bus is not None else None
        dev_node_exists = Path(dev_node).exists() if dev_node is not None else False
        results.append(
            {
                "device": entry.name,
                "bus": bus,
                "dev_node": dev_node,
                "dev_node_exists": dev_node_exists,
                "hid": hid,
                "modalias": modalias,
                "matched_by": matched_by,
            }
        )

    return results


def check_i2c_dev(paths: SystemPaths = SystemPaths(), bus: int | None = None) -> dict[str, Any]:
    """Check i2c-dev sysfs module presence and /dev/i2c-* availability."""
    module_loaded = paths.i2c_dev_module_dir.exists()
    target_node = paths.dev_dir / f"i2c-{bus}" if bus is not None else None
    target_node_exists = target_node.exists() if target_node is not None else False
    any_nodes = sorted(
        str(Path(p)) for p in glob.glob(str(paths.dev_dir / "i2c-*"))
    )
    return {
        "module_loaded": module_loaded,
        "modules_load_conf_exists": paths.modules_load_path.exists(),
        "target_dev_node": str(target_node) if target_node is not None else None,
        "target_dev_node_exists": target_node_exists,
        "i2c_dev_nodes_present": bool(any_nodes),
    }


def read_alsa_cards(paths: SystemPaths = SystemPaths()) -> dict[str, Any]:
    """Parse /proc/asound/cards and list /dev/snd/controlC* nodes."""
    cards: list[dict[str, Any]] = []
    raw = _read_text_optional(paths.asound_cards_file)
    if raw:
        lines = raw.splitlines()
        idx = 0
        while idx < len(lines):
            match = _ALSA_CARD_RE.match(lines[idx])
            if match:
                card_num = int(match.group(1))
                short_id = match.group(2).strip()
                label = match.group(3).strip()
                description = None
                if idx + 1 < len(lines) and lines[idx + 1].startswith(" "):
                    description = lines[idx + 1].strip()
                    idx += 1
                cards.append(
                    {
                        "index": card_num,
                        "id": short_id,
                        "label": label,
                        "description": description,
                    }
                )
            idx += 1

    control_nodes = sorted(
        str(Path(p)) for p in glob.glob(str(paths.snd_dev_dir / "controlC*"))
    )
    return {
        "cards": cards,
        "control_nodes": control_nodes,
    }


def _run_command(cmd: Sequence[str], timeout: float = 5.0) -> tuple[int | None, str, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return None, "", f"Command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return None, "", f"Command timed out: {' '.join(cmd)}"


def get_service_status(
    paths: SystemPaths = SystemPaths(),
    runner: Callable[[Sequence[str]], tuple[int | None, str, str]] = _run_command,
) -> dict[str, Any]:
    """Query systemd unit installation, enablement, and active state."""
    unit_file = next((str(p) for p in paths.unit_paths if p.exists()), None)
    rc_en, out_en, err_en = runner(["systemctl", "is-enabled", SERVICE_NAME])
    rc_act, out_act, err_act = runner(["systemctl", "is-active", SERVICE_NAME])

    enabled_state = out_en or err_en or "unknown"
    active_state = out_act or err_act or "unknown"

    return {
        "unit": SERVICE_NAME,
        "unit_file": unit_file,
        "systemctl_available": rc_en is not None and rc_act is not None,
        "enabled": rc_en == 0 and enabled_state == "enabled",
        "enabled_state": enabled_state,
        "active": rc_act == 0 and active_state == "active",
        "active_state": active_state,
    }


def get_sleep_hook_status(paths: SystemPaths = SystemPaths()) -> dict[str, Any]:
    """Check whether the systemd system-sleep resume hook is installed and executable."""
    for candidate in paths.sleep_hook_paths:
        if candidate.exists():
            return {
                "installed": True,
                "path": str(candidate),
                "executable": os.access(candidate, os.X_OK),
            }
    return {
        "installed": False,
        "path": str(paths.sleep_hook_paths[0]),
        "executable": False,
    }


def _smbus_read_byte_data(fd: int, reg: int) -> int:
    """Perform a strictly read-only SMBus byte data read via I2C_SMBUS ioctl."""
    data = _I2cSmbusData()
    args = _I2cSmbusIoctlData(
        read_write=I2C_SMBUS_READ,
        command=reg & 0xFF,
        size=I2C_SMBUS_BYTE_DATA,
        data=ctypes.pointer(data),
    )
    fcntl.ioctl(fd, I2C_SMBUS, args, True)
    return int(data.byte)


def _decode_power_mode(reg_02: int | None) -> str:
    if reg_02 is None:
        return "unknown"
    mode_bits = reg_02 & 0x07
    return {
        0x00: "active",
        0x01: "mute",
        0x02: "shutdown",
    }.get(mode_bits, f"other(0x{mode_bits:02x})")


def decode_chip_registers(
    address: int,
    channel: str,
    expected_0a: int,
    reg_02: int | None,
    reg_0a: int | None,
    reg_0e: int | None,
    error: str | None = None,
) -> dict[str, Any]:
    """Decode TAS2781 Book 0 Page 0 register values into structured state."""
    is_active = (
        error is None
        and reg_02 is not None
        and (reg_02 & 0x07) == 0x00
        and reg_0a == expected_0a
        and reg_0e == EXPECTED_REG_0E
    )
    return {
        "address": f"0x{address:02x}",
        "channel": channel,
        "reg_02": reg_02,
        "reg_02_hex": f"0x{reg_02:02x}" if reg_02 is not None else None,
        "power_mode": _decode_power_mode(reg_02),
        "reg_0a": reg_0a,
        "reg_0a_hex": f"0x{reg_0a:02x}" if reg_0a is not None else None,
        "expected_reg_0a": f"0x{expected_0a:02x}",
        "reg_0e": reg_0e,
        "reg_0e_hex": f"0x{reg_0e:02x}" if reg_0e is not None else None,
        "expected_reg_0e": f"0x{EXPECTED_REG_0E:02x}",
        "active": is_active,
        "error": error,
    }


def read_tas2781_registers(
    bus: int,
    paths: SystemPaths = SystemPaths(),
) -> dict[str, Any]:
    """Safely read TAS2781 Book 0 Page 0 registers without writing or resetting."""
    dev_path = paths.dev_dir / f"i2c-{bus}"
    chips: list[dict[str, Any]] = []

    try:
        fd = os.open(dev_path, os.O_RDONLY)
    except PermissionError as exc:
        return {
            "bus": bus,
            "dev_node": str(dev_path),
            "readable": False,
            "permission_denied": True,
            "error": f"Permission denied opening {dev_path} (run as root / sudo): {exc}",
            "chips": [],
        }
    except OSError as exc:
        return {
            "bus": bus,
            "dev_node": str(dev_path),
            "readable": False,
            "permission_denied": exc.errno in (errno.EACCES, errno.EPERM),
            "error": f"Failed to open {dev_path}: {exc}",
            "chips": [],
        }

    try:
        for addr, channel, expected_0a in CHIP_SPECS:
            try:
                fcntl.ioctl(fd, I2C_SLAVE_FORCE, addr)
                reg_02 = _smbus_read_byte_data(fd, REG_POWER_MODE)
                reg_0a = _smbus_read_byte_data(fd, REG_TDM_SLOT)
                reg_0e = _smbus_read_byte_data(fd, REG_MISC_CFG)
                chips.append(
                    decode_chip_registers(addr, channel, expected_0a, reg_02, reg_0a, reg_0e)
                )
            except OSError as exc:
                chips.append(
                    decode_chip_registers(
                        addr,
                        channel,
                        expected_0a,
                        None,
                        None,
                        None,
                        error=str(exc),
                    )
                )
    finally:
        os.close(fd)

    return {
        "bus": bus,
        "dev_node": str(dev_path),
        "readable": True,
        "permission_denied": False,
        "error": None,
        "chips": chips,
    }


def chips_already_active(reg_report: dict[str, Any] | None) -> bool:
    """Return True iff both left (0x38) and right (0x3d) chips are active."""
    if not reg_report or not reg_report.get("readable"):
        return False
    chips = reg_report.get("chips") or []
    by_addr = {chip.get("address"): chip for chip in chips}
    for addr, _, _ in CHIP_SPECS:
        chip = by_addr.get(f"0x{addr:02x}")
        if not chip or not chip.get("active"):
            return False
    return True


def collect_status(
    *,
    read_regs: bool = False,
    paths: SystemPaths = SystemPaths(),
    runner: Callable[[Sequence[str]], tuple[int | None, str, str]] = _run_command,
    reg_reader: Callable[[int, SystemPaths], dict[str, Any]] = read_tas2781_registers,
) -> dict[str, Any]:
    """Gather complete diagnostic status for asus-sound-fix."""
    dmi = read_dmi_info(paths)
    tias_devices = find_tias2781_devices(paths)
    primary_bus = next((d["bus"] for d in tias_devices if d.get("bus") is not None), None)
    i2c_dev = check_i2c_dev(paths, bus=primary_bus)
    alsa = read_alsa_cards(paths)
    service = get_service_status(paths, runner=runner)
    sleep_hook = get_sleep_hook_status(paths)

    registers: dict[str, Any] | None = None
    if read_regs:
        if primary_bus is not None:
            registers = reg_reader(primary_bus, paths)
        else:
            registers = {
                "bus": None,
                "dev_node": None,
                "readable": False,
                "permission_denied": False,
                "error": "No TIAS2781 I2C bus detected; cannot read registers.",
                "chips": [],
            }

    return {
        "version": VERSION,
        "dmi": dmi,
        "tias2781": {
            "found": bool(tias_devices),
            "primary_bus": primary_bus,
            "devices": tias_devices,
        },
        "i2c_dev": i2c_dev,
        "alsa": alsa,
        "service": service,
        "sleep_hook": sleep_hook,
        "binary": {
            "path": str(paths.binary_path),
            "exists": paths.binary_path.exists(),
            "executable": os.access(paths.binary_path, os.X_OK),
        },
        "registers": registers,
    }


def run_doctor(
    *,
    read_regs: bool = False,
    paths: SystemPaths = SystemPaths(),
    runner: Callable[[Sequence[str]], tuple[int | None, str, str]] = _run_command,
    reg_reader: Callable[[int, SystemPaths], dict[str, Any]] = read_tas2781_registers,
) -> dict[str, Any]:
    """Evaluate structured health checks and remediation hints."""
    status = collect_status(
        read_regs=read_regs,
        paths=paths,
        runner=runner,
        reg_reader=reg_reader,
    )
    checks: list[dict[str, str]] = []

    def add_check(name: str, state: str, detail: str, hint: str = "") -> None:
        checks.append(
            {
                "name": name,
                "status": state,
                "detail": detail,
                "hint": hint,
            }
        )

    # 1. ASUS DMI check
    dmi = status["dmi"]
    vendor = dmi["sys_vendor"] or "unknown"
    product = dmi["product_name"] or "unknown"
    if dmi["is_asus"] and dmi["is_tp3407sa"]:
        add_check("dmi", "PASS", f"Detected {vendor} / {product}")
    elif dmi["is_asus"]:
        add_check(
            "dmi",
            "WARN",
            f"ASUS hardware detected ({vendor} / {product}), not TP3407SA",
            "Verify your model uses dual TI TAS2781 amplifiers at 0x38 and 0x3d.",
        )
    else:
        add_check(
            "dmi",
            "WARN",
            f"Non-ASUS or unreadable DMI ({vendor} / {product})",
            "This fix targets ASUS laptops with ACPI TIAS2781 smart amplifiers.",
        )

    # 2. ACPI TIAS2781 presence
    tias = status["tias2781"]
    primary_bus = tias["primary_bus"]
    if tias["found"] and primary_bus is not None:
        dev_names = ", ".join(d["device"] for d in tias["devices"])
        add_check("acpi_tias2781", "PASS", f"Found {dev_names} on i2c-{primary_bus}")
    elif tias["found"]:
        add_check(
            "acpi_tias2781",
            "FAIL",
            "TIAS2781 entry found in sysfs, but could not resolve i2c-<N> bus",
            "Inspect /sys/bus/i2c/devices/*TIAS2781* symlink target.",
        )
    else:
        add_check(
            "acpi_tias2781",
            "FAIL",
            "No TIAS2781 ACPI device found under /sys/bus/i2c/devices",
            "Ensure kernel I2C DesignWare/ACPI drivers are loaded and BIOS audio is enabled.",
        )

    # 3. /dev/i2c-<N> device node
    i2c_dev = status["i2c_dev"]
    if primary_bus is not None and i2c_dev["target_dev_node_exists"]:
        mod_note = "module loaded" if i2c_dev["module_loaded"] else "built-in or kernel-provided"
        add_check(
            "i2c_dev_node",
            "PASS",
            f"{i2c_dev['target_dev_node']} exists ({mod_note})",
        )
    elif primary_bus is None and i2c_dev["i2c_dev_nodes_present"]:
        add_check(
            "i2c_dev_node",
            "WARN",
            "/dev/i2c-* nodes exist, but no TIAS2781 bus is mapped",
            "Verify TIAS2781 ACPI device presence first.",
        )
    else:
        node_label = i2c_dev["target_dev_node"] or "/dev/i2c-<N>"
        add_check(
            "i2c_dev_node",
            "FAIL",
            f"{node_label} is missing",
            "Load i2c-dev (`sudo modprobe i2c-dev`) and keep /etc/modules-load.d/asus-sound-fix.conf.",
        )

    # 4. ALSA card presence
    alsa = status["alsa"]
    cards = alsa["cards"]
    controls = alsa["control_nodes"]
    if cards and controls:
        summary = ", ".join(f"{c['index']}:{c['id']}" for c in cards)
        add_check("alsa_card", "PASS", f"ALSA card(s) ready ({summary}; {len(controls)} control node(s))")
    elif cards:
        add_check(
            "alsa_card",
            "WARN",
            "ALSA card listed in /proc/asound/cards, but /dev/snd/controlC* not found",
            "Check udev/sound device permissions and `aplay -l`.",
        )
    else:
        add_check(
            "alsa_card",
            "FAIL",
            "No ALSA sound cards detected in /proc/asound/cards",
            "Verify SOF/HDA audio driver status (`dmesg | grep -iE 'sof|snd|tas2781'`).",
        )

    # 5. Systemd service enabled/active
    svc = status["service"]
    if not svc["systemctl_available"]:
        add_check(
            "systemd_service",
            "WARN",
            "systemctl unavailable in current environment",
            "Run on a systemd-booted system to inspect service state.",
        )
    elif svc["enabled"] and svc["active"]:
        add_check("systemd_service", "PASS", f"{SERVICE_NAME} is enabled and active")
    elif svc["enabled"] or svc["active"]:
        add_check(
            "systemd_service",
            "WARN",
            f"{SERVICE_NAME} state: enabled={svc['enabled_state']}, active={svc['active_state']}",
            f"Run `sudo systemctl enable --now {SERVICE_NAME}`.",
        )
    else:
        add_check(
            "systemd_service",
            "FAIL",
            f"{SERVICE_NAME} is neither enabled nor active ({svc['enabled_state']}/{svc['active_state']})",
            f"Run `sudo systemctl enable --now {SERVICE_NAME}`.",
        )

    # 6. Sleep hook installed
    hook = status["sleep_hook"]
    if hook["installed"] and hook["executable"]:
        add_check("sleep_hook", "PASS", f"Resume hook executable at {hook['path']}")
    elif hook["installed"]:
        add_check(
            "sleep_hook",
            "WARN",
            f"Resume hook exists at {hook['path']} but is not executable",
            f"Run `sudo chmod 755 {hook['path']}`.",
        )
    else:
        add_check(
            "sleep_hook",
            "FAIL",
            f"Sleep resume hook missing ({hook['path']})",
            "Reinstall the asus-sound-fix package or install systemd/system-sleep/asus-sound-fix.",
        )

    # Optional register check when explicitly requested
    regs = status["registers"]
    if regs is not None:
        if regs.get("readable") and chips_already_active(regs):
            add_check("tas2781_registers", "PASS", "Left (0x38) and right (0x3d) amplifiers active")
        elif regs.get("permission_denied"):
            add_check(
                "tas2781_registers",
                "WARN",
                "Cannot read I2C registers without root privileges",
                "Re-run with `sudo asus-sound-fix-ctl doctor --read-regs`.",
            )
        else:
            add_check(
                "tas2781_registers",
                "WARN",
                regs.get("error") or "TAS2781 registers are not in active state",
                "Run `sudo asus-sound-fix-ctl apply`.",
            )

    counts = {
        "pass": sum(1 for c in checks if c["status"] == "PASS"),
        "warn": sum(1 for c in checks if c["status"] == "WARN"),
        "fail": sum(1 for c in checks if c["status"] == "FAIL"),
    }
    overall = "FAIL" if counts["fail"] > 0 else ("WARN" if counts["warn"] > 0 else "PASS")

    return {
        "version": VERSION,
        "overall": overall,
        "summary": counts,
        "checks": checks,
    }


def apply_fix(
    *,
    force: bool = False,
    paths: SystemPaths = SystemPaths(),
    reg_reader: Callable[[int, SystemPaths], dict[str, Any]] = read_tas2781_registers,
    exec_runner: Callable[[Sequence[str]], int] | None = None,
) -> tuple[int, str]:
    """Apply TAS2781 fix idempotently unless --force is specified."""
    if not force:
        tias_devices = find_tias2781_devices(paths)
        primary_bus = next((d["bus"] for d in tias_devices if d.get("bus") is not None), None)
        if primary_bus is not None:
            reg_report = reg_reader(primary_bus, paths)
            if chips_already_active(reg_report):
                return (
                    0,
                    f"TAS2781 chips 0x38 and 0x3d on i2c-{primary_bus} are already active; "
                    "skipping re-reset (use --force to override).",
                )

    binary = str(paths.binary_path)
    if not paths.binary_path.exists():
        return 127, f"Binary not found: {binary}"

    if exec_runner is not None:
        rc = exec_runner([binary])
        return rc, f"Executed {binary} (exit code {rc})."

    proc = subprocess.run([binary], check=False)
    return proc.returncode, ""


def format_status_text(status: dict[str, Any]) -> str:
    """Format status dictionary as human-readable text."""
    lines: list[str] = [f"asus-sound-fix-ctl v{status['version']}"]

    dmi = status["dmi"]
    lines.append(
        f"DMI:           {dmi['sys_vendor'] or 'unknown'} | {dmi['product_name'] or 'unknown'}"
    )

    tias = status["tias2781"]
    if tias["found"]:
        dev_summary = ", ".join(
            f"{d['device']} -> i2c-{d['bus']}" if d["bus"] is not None else d["device"]
            for d in tias["devices"]
        )
        lines.append(f"ACPI TIAS2781: {dev_summary}")
    else:
        lines.append("ACPI TIAS2781: not found")

    i2c = status["i2c_dev"]
    lines.append(
        f"I2C-dev:       module={'loaded' if i2c['module_loaded'] else 'not-listed (built-in/unloaded)'}, "
        f"node={i2c['target_dev_node'] or 'n/a'} "
        f"({'present' if i2c['target_dev_node_exists'] else 'missing'})"
    )

    cards = status["alsa"]["cards"]
    if cards:
        card_str = ", ".join(f"card {c['index']} [{c['id']}] ({c['label']})" for c in cards)
    else:
        card_str = "none"
    lines.append(f"ALSA cards:    {card_str}")

    svc = status["service"]
    lines.append(
        f"Service:       {svc['unit']} (enabled={svc['enabled_state']}, active={svc['active_state']})"
    )

    hook = status["sleep_hook"]
    hook_state = (
        f"installed, {'executable' if hook['executable'] else 'NOT executable'} ({hook['path']})"
        if hook["installed"]
        else f"missing ({hook['path']})"
    )
    lines.append(f"Sleep hook:    {hook_state}")

    regs = status.get("registers")
    if regs is not None:
        lines.append("Registers (read-only Book 0 Page 0):")
        if regs.get("readable"):
            for chip in regs["chips"]:
                if chip.get("error"):
                    lines.append(
                        f"  {chip['address']} ({chip['channel']}): error={chip['error']}"
                    )
                else:
                    lines.append(
                        f"  {chip['address']} ({chip['channel']}): "
                        f"reg02={chip['reg_02_hex']} ({chip['power_mode']}), "
                        f"reg0a={chip['reg_0a_hex']} (expected {chip['expected_reg_0a']}), "
                        f"reg0e={chip['reg_0e_hex']} (expected {chip['expected_reg_0e']}), "
                        f"active={chip['active']}"
                    )
        else:
            lines.append(f"  {regs.get('error')}")

    return "\n".join(lines)


def format_doctor_text(report: dict[str, Any]) -> str:
    """Format doctor health check report as human-readable text."""
    lines = [f"asus-sound-fix doctor (overall: {report['overall']})"]
    for check in report["checks"]:
        lines.append(f"[{check['status']:4s}] {check['name']}: {check['detail']}")
        if check["hint"]:
            lines.append(f"       hint: {check['hint']}")
    summary = report["summary"]
    lines.append(
        f"Summary: {summary['pass']} passed, {summary['warn']} warnings, {summary['fail']} failed"
    )
    return "\n".join(lines)


def show_logs(lines_count: int = 40) -> int:
    """Display recent systemd service and sleep-hook journal logs."""
    queries = (
        ("Service logs (asus-sound-fix.service)", ["journalctl", "-u", SERVICE_NAME, "-n", str(lines_count), "--no-pager"]),
        ("Sleep & resume logs (asus-sound-fix / systemd-sleep)", ["journalctl", "-t", "asus-sound-fix", "-t", "systemd-sleep", "-n", str(lines_count), "--no-pager"]),
    )
    exit_code = 0
    for idx, (header, cmd) in enumerate(queries):
        if idx > 0:
            print()
        print(f"=== {header} ===")
        try:
            proc = subprocess.run(cmd, check=False)
            if proc.returncode != 0:
                exit_code = proc.returncode
        except FileNotFoundError:
            print("journalctl command not found.", file=sys.stderr)
            return 1
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asus-sound-fix-ctl",
        description="Diagnostic and management CLI for asus-sound-fix (TI TAS2781).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_status = subparsers.add_parser("status", help="Show hardware, service, and optional I2C register status.")
    p_status.add_argument("--json", action="store_true", help="Output JSON.")
    p_status.add_argument(
        "--read-regs",
        action="store_true",
        help="Perform a safe read-only SMBus read of TAS2781 registers (requires root).",
    )

    p_doctor = subparsers.add_parser("doctor", help="Run structured health checks with remediation hints.")
    p_doctor.add_argument("--json", action="store_true", help="Output JSON.")
    p_doctor.add_argument(
        "--read-regs",
        action="store_true",
        help="Include read-only TAS2781 register verification (requires root).",
    )

    p_apply = subparsers.add_parser(
        "apply",
        help="Apply TAS2781 configuration if not already active (or always with --force).",
    )
    p_apply.add_argument(
        "--force",
        action="store_true",
        help="Force running /usr/bin/asus-sound-fix even if chips are already active.",
    )

    p_logs = subparsers.add_parser("logs", help="Show recent service and system-sleep journal logs.")
    p_logs.add_argument(
        "-n",
        "--lines",
        type=int,
        default=40,
        help="Number of journal lines to show per section (default: 40).",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "status":
        status = collect_status(read_regs=args.read_regs)
        if args.json:
            print(json.dumps(status, indent=2))
        else:
            print(format_status_text(status))
        if args.read_regs and status["registers"] and status["registers"].get("permission_denied"):
            return 1
        return 0

    if args.command == "doctor":
        report = run_doctor(read_regs=args.read_regs)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(format_doctor_text(report))
        return 1 if report["overall"] == "FAIL" else 0

    if args.command == "apply":
        rc, msg = apply_fix(force=args.force)
        if msg:
            stream = sys.stderr if rc != 0 else sys.stdout
            print(msg, file=stream)
        return rc

    if args.command == "logs":
        if args.lines <= 0:
            print("--lines must be a positive integer", file=sys.stderr)
            return 2
        return show_logs(args.lines)

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
