from __future__ import annotations

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mint_driver.guard import (
    AudioGuardError,
    assert_not_audio_packages,
    check_apt_simulation_for_audio,
    is_audio_module,
    is_audio_package,
    is_audio_pci_device,
)
from mint_driver.tasks import TASKS, recommended_task_ids, resolve_task_order


class TestAudioGuard(unittest.TestCase):
    def test_blocks_audio_packages(self) -> None:
        for pkg in (
            "firmware-sof-signed",
            "sof-firmware",
            "alsa-utils",
            "libasound2t64:i386",
            "pipewire",
            "wireplumber",
            "pulseaudio",
            "libpulse0:amd64",
            "vivobook-sound-fix",
            "libspa-0.2-bluetooth",
        ):
            self.assertTrue(is_audio_package(pkg), f"Expected audio block for {pkg}")

    def test_allows_graphics_and_gaming_packages(self) -> None:
        for pkg in (
            "intel-media-va-driver-non-free:i386",
            "intel-opencl-icd",
            "libze-intel-gpu1",
            "mesa-vulkan-drivers:i386",
            "libgamemodeauto0:i386",
            "mangohud",
            "lutris",
            "wine64",
            "winetricks",
            "intel-gpu-tools",
            "nvme-cli",
        ):
            self.assertFalse(is_audio_package(pkg), f"Unexpected audio block for {pkg}")

    def test_no_task_references_audio_package(self) -> None:
        for task in TASKS:
            assert_not_audio_packages(task.packages)

    def test_assert_raises_on_audio(self) -> None:
        with self.assertRaises(AudioGuardError):
            assert_not_audio_packages(["mangohud", "firmware-sof-signed"])

    def test_audio_pci_and_modules(self) -> None:
        self.assertTrue(is_audio_pci_device("0401", "Intel Lunar Lake-M HD Audio Controller"))
        self.assertTrue(is_audio_pci_device("0403", "Some Device"))
        self.assertFalse(is_audio_pci_device("0300", "Intel Graphics [8086:64a0]"))
        self.assertTrue(is_audio_module("snd_sof_pci_intel_lnl"))
        self.assertFalse(is_audio_module("xe"))

    def test_apt_simulation_scanner(self) -> None:
        sim = "\n".join(
            [
                "Inst mangohud (0.6.9.1-2build1 Ubuntu:24.04/noble [amd64])",
                "Remv firmware-sof-signed [2023.12.1-1ubuntu1.11]",
                "Inst libasound2t64:i386 (1.2.11-1ubuntu0.6 Ubuntu:24.04/noble [i386])",
            ]
        )
        flagged = check_apt_simulation_for_audio(sim)
        self.assertEqual(
            flagged,
            ["Remv firmware-sof-signed", "Inst libasound2t64:i386"],
        )


class TestTaskResolution(unittest.TestCase):
    def test_expands_dependencies_in_order(self) -> None:
        ordered = resolve_task_order(["intel-vaapi"])
        ids = [t.id for t in ordered]
        self.assertEqual(ids, ["i386-arch", "intel-kobuk-ppa", "intel-vaapi"])

    def test_recommended_resolves_cleanly(self) -> None:
        ordered = resolve_task_order(recommended_task_ids())
        ids = [t.id for t in ordered]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn("kisak-mesa", ids)
        self.assertIn("lnl-guc-firmware", ids)
        self.assertIn("gaming-core", ids)

    def test_unknown_task_raises(self) -> None:
        with self.assertRaises(ValueError):
            resolve_task_order(["nonexistent-task"])


if __name__ == "__main__":
    unittest.main()
