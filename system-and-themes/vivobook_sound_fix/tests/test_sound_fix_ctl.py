"""Unit tests for asus_sound_fix_ctl."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import asus_sound_fix_ctl as ctl


def _build_mock_system(
    root: Path,
    *,
    vendor: str = "ASUSTeK COMPUTER INC.",
    product: str = "ASUS Vivobook 14 Flip TP3407SA_TP3407SA",
    board: str = "TP3407SA",
    with_tias: bool = True,
    bus_num: int = 0,
    sysfs_entry_name: str = "i2c-TIAS2781:00",
    with_hid: bool = True,
    with_modalias: bool = True,
    with_i2c_dev_node: bool = True,
    with_i2c_dev_module: bool = True,
    alsa_cards_text: str = (
        " 0 [sofhdadsp      ]: sof-hda-dsp - sof-hda-dsp\n"
        "                      ASUSTeKCOMPUTERINC.-ASUSVivobook14FlipTP3407SA\n"
    ),
    with_snd_control: bool = True,
    with_sleep_hook: bool = True,
    sleep_hook_exec: bool = True,
    with_binary: bool = True,
) -> ctl.SystemPaths:
    dmi_dir = root / "sys/class/dmi/id"
    dmi_dir.mkdir(parents=True)
    (dmi_dir / "sys_vendor").write_text(vendor + "\n", encoding="utf-8")
    (dmi_dir / "product_name").write_text(product + "\n", encoding="utf-8")
    (dmi_dir / "board_name").write_text(board + "\n", encoding="utf-8")

    i2c_sysfs_dir = root / "sys/bus/i2c/devices"
    i2c_sysfs_dir.mkdir(parents=True)
    dev_dir = root / "dev"
    dev_dir.mkdir(parents=True)

    if with_tias:
        target_dir = root / f"sys/devices/pci0000:00/i2c_designware.0/i2c-{bus_num}/{sysfs_entry_name}"
        target_dir.mkdir(parents=True)
        if with_hid:
            (target_dir / "firmware_node").mkdir()
            (target_dir / "firmware_node/hid").write_text("TIAS2781\n", encoding="utf-8")
        if with_modalias:
            (target_dir / "modalias").write_text("acpi:TIAS2781:\n", encoding="utf-8")
        (i2c_sysfs_dir / sysfs_entry_name).symlink_to(target_dir)

    if with_i2c_dev_node:
        (dev_dir / f"i2c-{bus_num}").write_text("", encoding="utf-8")

    i2c_dev_module_dir = root / "sys/module/i2c_dev"
    if with_i2c_dev_module:
        i2c_dev_module_dir.mkdir(parents=True)

    asound_cards_file = root / "proc/asound/cards"
    asound_cards_file.parent.mkdir(parents=True)
    asound_cards_file.write_text(alsa_cards_text, encoding="utf-8")

    snd_dev_dir = root / "dev/snd"
    snd_dev_dir.mkdir(parents=True)
    if with_snd_control:
        (snd_dev_dir / "controlC0").write_text("", encoding="utf-8")

    sleep_hook = root / "usr/lib/systemd/system-sleep/asus-sound-fix"
    sleep_hook.parent.mkdir(parents=True)
    if with_sleep_hook:
        sleep_hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(sleep_hook, 0o755 if sleep_hook_exec else 0o644)

    unit_file = root / "usr/lib/systemd/system/asus-sound-fix.service"
    unit_file.parent.mkdir(parents=True)
    unit_file.write_text("[Unit]\nDescription=test\n", encoding="utf-8")

    modules_load_path = root / "etc/modules-load.d/asus-sound-fix.conf"
    modules_load_path.parent.mkdir(parents=True)
    modules_load_path.write_text("i2c-dev\n", encoding="utf-8")

    binary_path = root / "usr/bin/asus-sound-fix"
    binary_path.parent.mkdir(parents=True)
    if with_binary:
        binary_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(binary_path, 0o755)

    return ctl.SystemPaths(
        dmi_dir=dmi_dir,
        i2c_sysfs_dir=i2c_sysfs_dir,
        i2c_dev_module_dir=i2c_dev_module_dir,
        dev_dir=dev_dir,
        asound_cards_file=asound_cards_file,
        snd_dev_dir=snd_dev_dir,
        binary_path=binary_path,
        sleep_hook_paths=(sleep_hook,),
        unit_paths=(unit_file,),
        modules_load_path=modules_load_path,
    )


def _mock_systemctl(enabled: str = "enabled", active: str = "active"):
    def _runner(cmd):
        if cmd[:2] == ["systemctl", "is-enabled"]:
            return (0 if enabled == "enabled" else 1), enabled, ""
        if cmd[:2] == ["systemctl", "is-active"]:
            return (0 if active == "active" else 3), active, ""
        return 1, "", "unexpected command"

    return _runner


def _active_reg_report(bus: int = 0) -> dict:
    return {
        "bus": bus,
        "dev_node": f"/dev/i2c-{bus}",
        "readable": True,
        "permission_denied": False,
        "error": None,
        "chips": [
            ctl.decode_chip_registers(0x38, "left", 0x1E, 0x00, 0x1E, 0xC4),
            ctl.decode_chip_registers(0x3D, "right", 0x2E, 0x00, 0x2E, 0xC4),
        ],
    }


def _shutdown_reg_report(bus: int = 0) -> dict:
    return {
        "bus": bus,
        "dev_node": f"/dev/i2c-{bus}",
        "readable": True,
        "permission_denied": False,
        "error": None,
        "chips": [
            ctl.decode_chip_registers(0x38, "left", 0x1E, 0x02, 0x00, 0x00),
            ctl.decode_chip_registers(0x3D, "right", 0x2E, 0x02, 0x00, 0x00),
        ],
    }


class TestSoundFixCtl(unittest.TestCase):
    def test_dmi_parsing_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _build_mock_system(Path(tmp))
            dmi = ctl.read_dmi_info(paths)
            self.assertEqual(dmi["sys_vendor"], "ASUSTeK COMPUTER INC.")
            self.assertTrue(dmi["is_asus"])
            self.assertTrue(dmi["is_tp3407sa"])

            missing_paths = ctl.SystemPaths(dmi_dir=Path(tmp) / "nonexistent")
            dmi_missing = ctl.read_dmi_info(missing_paths)
            self.assertIsNone(dmi_missing["sys_vendor"])
            self.assertFalse(dmi_missing["is_asus"])
            self.assertFalse(dmi_missing["is_tp3407sa"])

    def test_find_tias2781_by_name_and_hid_modalias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _build_mock_system(Path(tmp), bus_num=0)
            devices = ctl.find_tias2781_devices(paths)
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0]["bus"], 0)
            self.assertTrue(devices[0]["dev_node_exists"])
            self.assertIn("sysfs_name", devices[0]["matched_by"])
            self.assertIn("firmware_node/hid", devices[0]["matched_by"])
            self.assertIn("modalias", devices[0]["matched_by"])

        with tempfile.TemporaryDirectory() as tmp:
            # Entry name does NOT contain TIAS2781, matched solely via hid/modalias
            paths = _build_mock_system(
                Path(tmp),
                bus_num=4,
                sysfs_entry_name="0-0038",
                with_hid=True,
                with_modalias=True,
            )
            devices = ctl.find_tias2781_devices(paths)
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0]["bus"], 4)
            self.assertEqual(devices[0]["matched_by"], ["firmware_node/hid", "modalias"])

    def test_find_tias2781_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _build_mock_system(Path(tmp), with_tias=False)
            self.assertEqual(ctl.find_tias2781_devices(paths), [])

    def test_read_alsa_cards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _build_mock_system(Path(tmp))
            alsa = ctl.read_alsa_cards(paths)
            self.assertEqual(len(alsa["cards"]), 1)
            self.assertEqual(alsa["cards"][0]["index"], 0)
            self.assertEqual(alsa["cards"][0]["id"], "sofhdadsp")
            self.assertEqual(len(alsa["control_nodes"]), 1)

            empty_paths = _build_mock_system(
                Path(tmp) / "empty", alsa_cards_text="", with_snd_control=False
            )
            alsa_empty = ctl.read_alsa_cards(empty_paths)
            self.assertEqual(alsa_empty["cards"], [])
            self.assertEqual(alsa_empty["control_nodes"], [])

    def test_register_decoding_and_idempotency(self) -> None:
        left_ok = ctl.decode_chip_registers(0x38, "left", 0x1E, 0x00, 0x1E, 0xC4)
        right_ok = ctl.decode_chip_registers(0x3D, "right", 0x2E, 0x00, 0x2E, 0xC4)
        self.assertTrue(left_ok["active"])
        self.assertEqual(left_ok["power_mode"], "active")
        self.assertTrue(right_ok["active"])

        # Mute / shutdown / wrong TDM slot / wrong 0x0e must all be inactive
        self.assertFalse(
            ctl.decode_chip_registers(0x38, "left", 0x1E, 0x01, 0x1E, 0xC4)["active"]
        )
        self.assertFalse(
            ctl.decode_chip_registers(0x38, "left", 0x1E, 0x02, 0x1E, 0xC4)["active"]
        )
        self.assertFalse(
            ctl.decode_chip_registers(0x38, "left", 0x1E, 0x00, 0x2E, 0xC4)["active"]
        )
        self.assertFalse(
            ctl.decode_chip_registers(0x3D, "right", 0x2E, 0x00, 0x2E, 0x00)["active"]
        )

        self.assertTrue(ctl.chips_already_active(_active_reg_report(0)))
        self.assertFalse(ctl.chips_already_active(_shutdown_reg_report(0)))
        self.assertFalse(ctl.chips_already_active({"readable": False, "chips": []}))

    def test_apply_idempotency_and_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _build_mock_system(Path(tmp), bus_num=0)
            called: list[list[str]] = []

            def fake_exec(cmd):
                called.append(list(cmd))
                return 0

            # Active chips + force=False => skip binary execution
            rc, msg = ctl.apply_fix(
                force=False,
                paths=paths,
                reg_reader=lambda bus, p: _active_reg_report(bus),
                exec_runner=fake_exec,
            )
            self.assertEqual(rc, 0)
            self.assertIn("already active", msg)
            self.assertEqual(called, [])

            # Active chips + force=True => executes binary
            rc, _ = ctl.apply_fix(
                force=True,
                paths=paths,
                reg_reader=lambda bus, p: _active_reg_report(bus),
                exec_runner=fake_exec,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(len(called), 1)

            # Shutdown chips + force=False => executes binary
            called.clear()
            rc, _ = ctl.apply_fix(
                force=False,
                paths=paths,
                reg_reader=lambda bus, p: _shutdown_reg_report(bus),
                exec_runner=fake_exec,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(len(called), 1)

            # Unreadable (e.g. permission denied) + force=False => falls through to binary
            called.clear()
            rc, _ = ctl.apply_fix(
                force=False,
                paths=paths,
                reg_reader=lambda bus, p: {
                    "bus": bus,
                    "readable": False,
                    "permission_denied": True,
                    "chips": [],
                },
                exec_runner=fake_exec,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(len(called), 1)

    def test_status_and_doctor_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _build_mock_system(Path(tmp), bus_num=2)
            status = ctl.collect_status(
                read_regs=True,
                paths=paths,
                runner=_mock_systemctl("enabled", "active"),
                reg_reader=lambda bus, p: _active_reg_report(bus),
            )
            # Ensure JSON serializable
            encoded = json.dumps(status)
            parsed = json.loads(encoded)
            self.assertEqual(parsed["tias2781"]["primary_bus"], 2)
            self.assertTrue(ctl.chips_already_active(parsed["registers"]))

            report = ctl.run_doctor(
                read_regs=True,
                paths=paths,
                runner=_mock_systemctl("enabled", "active"),
                reg_reader=lambda bus, p: _active_reg_report(bus),
            )
            self.assertEqual(report["overall"], "PASS")
            self.assertEqual(report["summary"]["fail"], 0)
            self.assertEqual(report["summary"]["warn"], 0)

        with tempfile.TemporaryDirectory() as tmp:
            broken_paths = _build_mock_system(
                Path(tmp),
                with_tias=False,
                with_i2c_dev_node=False,
                with_i2c_dev_module=False,
                alsa_cards_text="",
                with_snd_control=False,
                with_sleep_hook=False,
            )
            report = ctl.run_doctor(
                paths=broken_paths,
                runner=_mock_systemctl("disabled", "inactive"),
            )
            self.assertEqual(report["overall"], "FAIL")
            self.assertGreaterEqual(report["summary"]["fail"], 4)
            failed_names = {c["name"] for c in report["checks"] if c["status"] == "FAIL"}
            self.assertIn("acpi_tias2781", failed_names)
            self.assertIn("i2c_dev_node", failed_names)
            self.assertIn("alsa_card", failed_names)
            self.assertIn("systemd_service", failed_names)
            self.assertIn("sleep_hook", failed_names)

    def test_read_tas2781_registers_handles_permission_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _build_mock_system(Path(tmp), bus_num=0)
            with mock.patch("asus_sound_fix_ctl.os.open", side_effect=PermissionError("denied")):
                report = ctl.read_tas2781_registers(0, paths=paths)
            self.assertFalse(report["readable"])
            self.assertTrue(report["permission_denied"])
            self.assertIn("Permission denied", report["error"])


if __name__ == "__main__":
    unittest.main()
