"""Android userdata backup, restore, and integrity verification (.tar.zst + manifest)."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..downloader import sha256_file


@dataclass
class BackupInfo:
    archive: Path
    created_utc: str
    size_bytes: int
    sha256: str
    files: list[str]


def create_backup(install_dir: Path, backup_dir: Path, *, label: str = "") -> BackupInfo:
    """Back up userdata/metadata disks and local state JSON into a .tar.zst archive."""
    if not install_dir.is_dir():
        raise FileNotFoundError(f"Install directory not found: {install_dir}")

    candidates = [
        p.name
        for p in sorted(install_dir.iterdir())
        if p.is_file()
        and (
            p.name.startswith("userdata")
            or p.name.startswith("metadata")
            or p.name == "wsa-next-linux.json"
        )
    ]
    if not candidates:
        raise RuntimeError(f"No userdata, metadata, or state files found in {install_dir}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = f"-{label}" if label else ""
    use_zstd = bool(shutil.which("zstd"))
    archive = backup_dir / f"wsa-next-backup-{ts}{suffix}.{'tar.zst' if use_zstd else 'tar.gz'}"

    tar_bin = shutil.which("tar")
    if not tar_bin:
        raise RuntimeError("'tar' binary not found")
    flag = "--zstd" if use_zstd else "-z"
    cmd = [tar_bin, flag, "-cf", str(archive), "-C", str(install_dir), *candidates]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Backup failed: {proc.stderr.strip()}")

    digest = sha256_file(archive)
    meta = {
        "created_utc": ts,
        "archive": archive.name,
        "size_bytes": archive.stat().st_size,
        "sha256": digest,
        "files": candidates,
    }
    archive.with_suffix(archive.suffix + ".json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    return BackupInfo(
        archive=archive,
        created_utc=ts,
        size_bytes=meta["size_bytes"],
        sha256=digest,
        files=candidates,
    )


def list_backups(backup_dir: Path) -> list[BackupInfo]:
    if not backup_dir.is_dir():
        return []
    out: list[BackupInfo] = []
    for meta_file in sorted(backup_dir.glob("*.json"), reverse=True):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            archive = backup_dir / data["archive"]
            if not archive.is_file():
                continue
            out.append(
                BackupInfo(
                    archive=archive,
                    created_utc=str(data.get("created_utc", "")),
                    size_bytes=int(data.get("size_bytes", archive.stat().st_size)),
                    sha256=str(data.get("sha256", "")),
                    files=list(data.get("files", [])),
                )
            )
        except Exception:
            continue
    return out


def verify_backup(archive: Path) -> tuple[bool, str]:
    meta_file = archive.with_suffix(archive.suffix + ".json")
    if not archive.is_file():
        return False, f"Archive not found: {archive}"
    if not meta_file.is_file():
        return False, f"Checksum metadata not found: {meta_file.name}"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    expected = str(meta.get("sha256", "")).lower()
    actual = sha256_file(archive)
    if actual == expected:
        return True, f"Backup verified OK (sha256={actual[:16]}...)"
    return False, f"Checksum mismatch! expected={expected[:16]} actual={actual[:16]}"


def restore_backup(archive: Path, install_dir: Path, *, skip_verify: bool = False) -> None:
    if not skip_verify:
        ok, msg = verify_backup(archive)
        if not ok:
            raise ValueError(msg)
    tar_bin = shutil.which("tar")
    if not tar_bin:
        raise RuntimeError("'tar' binary not found")
    install_dir.mkdir(parents=True, exist_ok=True)
    flag = "--zstd" if archive.name.endswith(".zst") else "-z"
    proc = subprocess.run([tar_bin, flag, "-xf", str(archive), "-C", str(install_dir)], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Restore failed: {proc.stderr.strip()}")
