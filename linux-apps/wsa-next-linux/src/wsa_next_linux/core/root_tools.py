"""Magisk & KernelSU-Next GitHub release resolver and verified local APK store.

Mirrors upstream src/core/Magisk.h, src/core/KernelSu.h, and src/core/ApkStore.h.
Never bundles third-party root APKs; fetches directly from official GitHub releases
and verifies SHA-256 digests.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .. import APP_TITLE, KERNELSU_NEXT_API_RELEASE, MAGISK_API_LATEST, __version__
from ..downloader import ProgressCallback, download_resumable, sha256_file


@dataclass
class RootApkSource:
    tool: str  # "magisk" | "kernelsu-next"
    version: str
    url: str
    size: int
    sha256: str


def _fetch_json(url: str, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"{APP_TITLE}/{__version__} (Linux)",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read(2 << 20).decode("utf-8"))


def _extract_sha256_from_asset(asset: dict) -> str:
    digest = str(asset.get("digest", "") or "")
    if digest.startswith("sha256:"):
        val = digest.split(":", 1)[1].strip().lower()
        if len(val) == 64:
            return val
    return ""


def find_latest_magisk(timeout: float = 15.0) -> RootApkSource:
    data = _fetch_json(MAGISK_API_LATEST, timeout=timeout)
    tag = str(data.get("tag_name", ""))
    for asset in data.get("assets", []):
        name = str(asset.get("name", ""))
        if name.startswith("Magisk-") and name.endswith(".apk") and "debug" not in name.lower():
            return RootApkSource(
                tool="magisk",
                version=tag,
                url=str(asset["browser_download_url"]),
                size=int(asset.get("size", 0) or 0),
                sha256=_extract_sha256_from_asset(asset),
            )
    raise RuntimeError(f"No official Magisk release APK found in {tag or 'latest release'}")


def find_kernelsu_next(tag: str, timeout: float = 15.0) -> RootApkSource:
    if not tag.startswith("v"):
        raise ValueError(f"KernelSU-Next tag must start with 'v', got: {tag!r}")
    url = KERNELSU_NEXT_API_RELEASE.format(tag=tag)
    data = _fetch_json(url, timeout=timeout)
    for asset in data.get("assets", []):
        name = str(asset.get("name", ""))
        if name.startswith("KernelSU_Next_") and name.endswith("-release.apk"):
            return RootApkSource(
                tool="kernelsu-next",
                version=tag,
                url=str(asset["browser_download_url"]),
                size=int(asset.get("size", 0) or 0),
                sha256=_extract_sha256_from_asset(asset),
            )
    raise RuntimeError(f"No KernelSU-Next manager APK found for tag {tag}")


def store_root_apk(
    source: RootApkSource,
    install_dir: Path,
    *,
    progress: ProgressCallback | None = None,
) -> Path:
    folder = install_dir / ("Magisk" if source.tool == "magisk" else "KernelSU-Next")
    folder.mkdir(parents=True, exist_ok=True)
    apk_path = folder / f"{source.tool}-{source.version}.apk"
    download_resumable(
        source.url,
        apk_path,
        expected_size=source.size,
        expected_sha256=source.sha256,
        progress=progress,
    )
    actual_sha = sha256_file(apk_path)
    meta = {
        "tool": source.tool,
        "version": source.version,
        "file": apk_path.name,
        "size": apk_path.stat().st_size,
        "sha256": actual_sha,
        "url": source.url,
    }
    (folder / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return apk_path


def verified_root_apk(tool: str, install_dir: Path) -> Path | None:
    folder = install_dir / ("Magisk" if tool == "magisk" else "KernelSU-Next")
    meta_file = folder / "metadata.json"
    if not meta_file.is_file():
        return None
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        apk_path = folder / meta["file"]
        if not apk_path.is_file():
            return None
        expected = str(meta.get("sha256", "")).lower()
        if len(expected) == 64 and sha256_file(apk_path) == expected:
            return apk_path
    except Exception:
        return None
    return None
