"""Strict guard ensuring audio drivers, firmware, and services are never modified."""

from __future__ import annotations

import re

AUDIO_PACKAGE_PREFIXES = (
    "sof-",
    "firmware-sof",
    "alsa-",
    "libasound",
    "pipewire",
    "libpipewire",
    "wireplumber",
    "libwireplumber",
    "pulseaudio",
    "libpulse",
    "vivobook-sound-fix",
    "vivobook_sound_fix",
    "tas2781",
    "pavucontrol",
    "easyeffects",
    "pulseeffects",
    "jackd",
    "libjack",
    "sound-theme",
)

AUDIO_PACKAGE_EXACT = {
    "libspa-0.2-bluetooth",
    "libspa-0.2-modules",
    "gstreamer1.0-alsa",
    "gstreamer1.0-pipewire",
    "libcanberra-pulse",
    "libatopology2t64",
    "libatopology2",
}

AUDIO_KERNEL_MODULES = (
    "snd_",
    "sof-",
    "sof_audio",
    "soundwire_",
    "tas2781",
)

AUDIO_PCI_CLASSES = {"0401", "0403"}


class AudioGuardError(RuntimeError):
    """Raised when an operation attempts to touch an audio driver or package."""


def normalize_pkg_name(pkg: str) -> str:
    """Strip :arch suffix and version pins from a Debian package spec."""
    base = pkg.strip().lower()
    base = base.split("=", 1)[0]
    base = base.split(":", 1)[0]
    return base


def is_audio_package(pkg: str) -> bool:
    """Return True if the package name belongs to the protected audio stack."""
    name = normalize_pkg_name(pkg)
    if not name:
        return False
    if name in AUDIO_PACKAGE_EXACT:
        return True
    return any(name.startswith(prefix) for prefix in AUDIO_PACKAGE_PREFIXES)


def assert_not_audio_packages(packages: list[str] | tuple[str, ...]) -> None:
    """Raise AudioGuardError if any package in the list is protected audio software."""
    blocked = [p for p in packages if is_audio_package(p)]
    if blocked:
        raise AudioGuardError(
            "Blocked protected audio package(s): " + ", ".join(blocked)
        )


def is_audio_pci_device(pci_class: str, description: str = "") -> bool:
    """Return True if a PCI device is an audio controller that must be ignored."""
    cls = pci_class.strip().lower()
    if cls in AUDIO_PCI_CLASSES:
        return True
    desc = description.lower()
    return any(
        token in desc
        for token in (
            "multimedia audio",
            "hd audio",
            "audio controller",
            "sound controller",
        )
    )


def is_audio_module(module_name: str) -> bool:
    """Return True if a kernel module belongs to the audio subsystem."""
    mod = module_name.strip().lower()
    return any(mod.startswith(prefix) for prefix in AUDIO_KERNEL_MODULES)


def check_apt_simulation_for_audio(sim_output: str) -> list[str]:
    """Return any protected audio packages that apt-get -s plans to modify or remove."""
    flagged: list[str] = []
    # Matches apt simulation lines:
    #   Inst pkgname [old] (new ...)
    #   Remv pkgname [old] ...
    pattern = re.compile(r"^(Inst|Remv|Purg)\s+([^\s\[]+)")
    for line in sim_output.splitlines():
        m = pattern.match(line.strip())
        if not m:
            continue
        action, pkg = m.group(1), m.group(2)
        if is_audio_package(pkg):
            flagged.append(f"{action} {pkg}")
    return flagged
