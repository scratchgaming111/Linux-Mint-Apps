"""WSA-Next Linux — Cross-platform Linux port and upgrade of wesmar/wsa-next."""

from __future__ import annotations

__version__ = "0.6.1"
UPSTREAM_VERSION = "0.5.8"
APP_TITLE = "WSA-Next Linux"
APP_ID = "wsa-next-linux"
UPSTREAM_REPO = "wesmar/wsa-next"
UPSTREAM_URL = "https://github.com/wesmar/wsa-next"
SUPPORT_URL = "https://kvc.pl/wsa-next"

# Release manifest sources (matching upstream src/support/Config.h)
GITHUB_MANIFEST_X64 = (
    "https://github.com/wesmar/wsa-next/releases/download/components/manifest.json"
)
MIRROR_MANIFEST_X64 = "https://kvc.pl/android/manifest.json"
LOCAL_MANIFEST_X64 = "http://localhost/wsa-next/manifest.json"

GITHUB_MANIFEST_ARM64 = (
    "https://github.com/wesmar/wsa-next/releases/download/arm64-preview/manifest.json"
)
MIRROR_MANIFEST_ARM64 = "https://kvc.pl/android-arm64/manifest.json"
LOCAL_MANIFEST_ARM64 = "http://localhost/wsa-next-arm64/manifest.json"

GOOGLE_UNCERTIFIED_URL = "https://www.google.com/android/uncertified"

# Official root tool upstream repos (matching upstream src/core/Magisk.h & KernelSu.h)
MAGISK_API_LATEST = "https://api.github.com/repos/topjohnwu/Magisk/releases/latest"
KERNELSU_NEXT_API_RELEASE = (
    "https://api.github.com/repos/KernelSU-Next/KernelSU-Next/releases/tags/{tag}"
)

DEFAULT_DOWNLOAD_ATTEMPTS = 5
