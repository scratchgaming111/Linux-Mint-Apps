"""Resumable HTTP downloader, SHA-256 verifier, and zstd streaming unpacker for Linux."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Callable

from . import APP_TITLE, DEFAULT_DOWNLOAD_ATTEMPTS, __version__
from .manifest import Component, Manifest

ProgressCallback = Callable[[str, int, int], None]  # (stage, done_bytes, total_bytes)
LogCallback = Callable[[str], None]


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def download_resumable(
    url: str,
    dest: Path,
    *,
    expected_size: int = 0,
    expected_sha256: str = "",
    attempts: int = DEFAULT_DOWNLOAD_ATTEMPTS,
    timeout: float = 30.0,
    progress: ProgressCallback | None = None,
    log: LogCallback | None = None,
) -> Path:
    """Download URL to dest with HTTP Range resume and SHA-256 verification."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")

    if dest.is_file() and expected_sha256:
        if sha256_file(dest) == expected_sha256.lower():
            if log:
                log(f"Verified existing {dest.name}")
            return dest

    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            existing = part.stat().st_size if part.is_file() else 0
            headers = {"User-Agent": f"{APP_TITLE}/{__version__} (Linux)"}
            mode = "wb"
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"
                mode = "ab"

            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status == 200 and existing > 0:
                    # Server ignored Range header; restart cleanly.
                    existing = 0
                    mode = "wb"
                total = expected_size
                if not total:
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.isdigit():
                        total = existing + int(cl)
                done = existing
                with part.open(mode) as fh:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(f"Downloading {dest.name}", done, total)

            if expected_sha256:
                actual = sha256_file(part)
                if actual != expected_sha256.lower():
                    part.unlink(missing_ok=True)
                    raise ValueError(
                        f"SHA-256 mismatch for {dest.name}: expected {expected_sha256}, got {actual}"
                    )
            part.replace(dest)
            return dest
        except Exception as exc:
            last_err = exc
            if log:
                log(f"Download attempt {attempt}/{attempts} failed for {dest.name}: {exc}")

    raise RuntimeError(f"Failed to download {url} after {attempts} attempts: {last_err}")


def decompress_zst(src: Path, dst: Path) -> Path:
    """Decompress a .zst file using the system zstd binary (supports --long=31 upstream windows)."""
    zstd_bin = shutil.which("zstd")
    if not zstd_bin:
        raise RuntimeError("System 'zstd' binary not found. Install it with: sudo apt install zstd")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    cmd = [zstd_bin, "-d", "-f", "-q", "--long=31", "-o", str(tmp), str(src)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"zstd decompression failed: {proc.stderr.strip()}")
    tmp.replace(dst)
    return dst


def extract_tar_zst(src: Path, target_dir: Path) -> None:
    tar_bin = shutil.which("tar")
    zstd_bin = shutil.which("zstd")
    if not tar_bin or not zstd_bin:
        raise RuntimeError("Both 'tar' and 'zstd' are required to extract .tar.zst archives")
    target_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [tar_bin, f"--use-compress-program={zstd_bin} -d --long=31", "-xf", str(src), "-C", str(target_dir)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"tar extraction failed: {proc.stderr.strip()}")


def load_installed_state(install_dir: Path) -> dict[str, dict[str, str]]:
    state_file = install_dir / "wsa-next-linux.json"
    if not state_file.is_file():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return data.get("components", {}) if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_installed_state(
    install_dir: Path,
    manifest: Manifest,
    components_state: dict[str, dict[str, str]],
    *,
    no_gapps: bool,
) -> Path:
    install_dir.mkdir(parents=True, exist_ok=True)
    state_file = install_dir / "wsa-next-linux.json"
    payload = {
        "name": manifest.name,
        "version": manifest.version,
        "android": manifest.android,
        "variant": "NoGApps" if no_gapps else "Google Play",
        "arch": manifest.arch,
        "source": manifest.source,
        "components": components_state,
    }
    state_file.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return state_file


def download_and_install_components(
    manifest: Manifest,
    install_dir: Path,
    *,
    no_gapps: bool = False,
    include_windows: bool = False,
    only_ids: set[str] | None = None,
    convert_vhdx_to_qcow2: bool = False,
    progress: ProgressCallback | None = None,
    log: LogCallback | None = None,
) -> list[Path]:
    """Download, verify, unpack (and optionally convert VHDX->qcow2) manifest components."""
    dl_dir = install_dir / ".download"
    dl_dir.mkdir(parents=True, exist_ok=True)
    state = load_installed_state(install_dir)
    installed_paths: list[Path] = []

    components = manifest.components_for(no_gapps=no_gapps, linux_only=not include_windows)
    if only_ids:
        components = [c for c in components if c.id in only_ids]

    for comp in components:
        target_path = install_dir / comp.target
        prev = state.get(comp.id, {})
        if (
            comp.kind != "archive"
            and target_path.is_file()
            and prev.get("packedSha256") == comp.packed_sha256
        ):
            if log:
                log(f"Skipping {comp.id}: already up to date ({comp.version})")
            installed_paths.append(target_path)
            continue

        packed_file = dl_dir / f"{comp.id}-{comp.packed_sha256[:12]}.zst"
        if log:
            log(f"Downloading component '{comp.id}' -> {comp.target}")
        download_resumable(
            comp.url,
            packed_file,
            expected_size=comp.packed_size,
            expected_sha256=comp.packed_sha256,
            progress=progress,
            log=log,
        )

        if comp.kind == "archive":
            extract_tar_zst(packed_file, target_path)
        else:
            decompress_zst(packed_file, target_path)
            if comp.sha256:
                actual = sha256_file(target_path)
                if actual != comp.sha256.lower():
                    raise ValueError(
                        f"Unpacked SHA-256 mismatch for {comp.id}: expected {comp.sha256}, got {actual}"
                    )
            if convert_vhdx_to_qcow2 and target_path.suffix.lower() == ".vhdx":
                qemu_img = shutil.which("qemu-img")
                if qemu_img:
                    qcow2_path = target_path.with_suffix(".qcow2")
                    if log:
                        log(f"Converting {target_path.name} -> {qcow2_path.name}")
                    proc = subprocess.run(
                        [qemu_img, "convert", "-f", "vhdx", "-O", "qcow2", str(target_path), str(qcow2_path)],
                        capture_output=True,
                        text=True,
                    )
                    if proc.returncode != 0:
                        raise RuntimeError(f"qemu-img convert failed: {proc.stderr.strip()}")
                    installed_paths.append(qcow2_path)

        state[comp.id] = {
            "version": comp.version,
            "target": comp.target,
            "packedSha256": comp.packed_sha256,
            "sha256": comp.sha256,
        }
        installed_paths.append(target_path)

    save_installed_state(install_dir, manifest, state, no_gapps=no_gapps)
    return installed_paths
