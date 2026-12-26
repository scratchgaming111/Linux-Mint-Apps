"""Fast offline storage scanner, 3-stage duplicate finder, cache cleaner, and XDG Trash helper."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import heapq
import os
from pathlib import Path
import shutil
from typing import Callable, Optional
from urllib.parse import quote

CATEGORIES: dict[str, set[str]] = {
    "Video": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".ts"},
    "Audio": {".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".wma"},
    "Images": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".svg", ".raw", ".heic"},
    "Archives": {".zip", ".tar", ".gz", ".bz2", ".xz", ".zst", ".7z", ".rar", ".deb", ".rpm"},
    "Disk Images": {".iso", ".img", ".qcow2", ".vdi", ".vmdk", ".ova"},
    "Documents": {".pdf", ".docx", ".doc", ".odt", ".xlsx", ".xls", ".pptx", ".txt", ".md", ".csv"},
    "Code": {".py", ".js", ".ts", ".rs", ".go", ".c", ".cpp", ".h", ".java", ".json", ".yaml", ".yml", ".toml", ".sh"},
}
_EXT_TO_CATEGORY: dict[str, str] = {
    ext: cat for cat, exts in CATEGORIES.items() for ext in exts
}


def human_size(num_bytes: int) -> str:
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if value < 1024 or unit == "PB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} PB"


def classify_extension(path: Path) -> str:
    return _EXT_TO_CATEGORY.get(path.suffix.lower(), "Other")


@dataclass
class DirEntryInfo:
    path: Path
    name: str
    is_dir: bool
    size_bytes: int = 0
    file_count: int = 0
    mtime: float = 0.0
    children: list["DirEntryInfo"] = field(default_factory=list)


@dataclass
class ScanResult:
    root: DirEntryInfo
    total_bytes: int
    total_files: int
    total_dirs: int
    skipped_paths: int
    categories: dict[str, int]
    largest_files: list[tuple[int, float, Path]]  # (size, mtime, path)


@dataclass
class DuplicateGroup:
    sha256: str
    size_bytes: int
    paths: list[Path]

    @property
    def wasted_bytes(self) -> int:
        return self.size_bytes * max(0, len(self.paths) - 1)


@dataclass
class CacheTarget:
    name: str
    description: str
    path: Path
    size_bytes: int
    file_count: int


def _dir_size_and_count(path: Path) -> tuple[int, int]:
    total = 0
    count = 0
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                            count += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total, count


def scan_directory(
    root_path: Path,
    *,
    one_filesystem: bool = True,
    top_n_files: int = 150,
    max_tree_depth: int = 3,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> ScanResult:
    root_path = Path(root_path).resolve()
    root_dev = os.stat(root_path).st_dev
    categories: dict[str, int] = defaultdict(int)
    largest_heap: list[tuple[int, float, str]] = []
    total_files = 0
    total_dirs = 0
    skipped = 0
    counter = 0

    def _walk(cur_path: Path, depth: int) -> DirEntryInfo:
        nonlocal total_files, total_dirs, skipped, counter
        node = DirEntryInfo(path=cur_path, name=cur_path.name or str(cur_path), is_dir=True)
        try:
            with os.scandir(cur_path) as it:
                entries = list(it)
        except OSError:
            skipped += 1
            return node

        total_dirs += 1
        children_keep: list[DirEntryInfo] = []
        for entry in entries:
            if cancel_check and cancel_check():
                raise RuntimeError("Scan cancelled")
            try:
                if entry.is_symlink():
                    continue
                st = entry.stat(follow_symlinks=False)
                if one_filesystem and st.st_dev != root_dev:
                    skipped += 1
                    continue
                p = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    sub = _walk(p, depth + 1)
                    node.size_bytes += sub.size_bytes
                    node.file_count += sub.file_count
                    if depth < max_tree_depth:
                        children_keep.append(sub)
                elif entry.is_file(follow_symlinks=False):
                    sz = st.st_size
                    node.size_bytes += sz
                    node.file_count += 1
                    total_files += 1
                    categories[classify_extension(p)] += sz
                    if len(largest_heap) < top_n_files:
                        heapq.heappush(largest_heap, (sz, st.st_mtime, entry.path))
                    elif sz > largest_heap[0][0]:
                        heapq.heapreplace(largest_heap, (sz, st.st_mtime, entry.path))
                    if depth < max_tree_depth:
                        children_keep.append(
                            DirEntryInfo(
                                path=p, name=entry.name, is_dir=False,
                                size_bytes=sz, file_count=1, mtime=st.st_mtime,
                            )
                        )
                    counter += 1
                    if progress_cb and counter % 400 == 0:
                        progress_cb(total_files, node.size_bytes, str(cur_path))
            except OSError:
                skipped += 1
                continue

        if depth < max_tree_depth:
            children_keep.sort(key=lambda c: c.size_bytes, reverse=True)
            node.children = children_keep
        return node

    root_node = _walk(root_path, 0)
    largest = sorted(
        ((sz, mt, Path(p)) for sz, mt, p in largest_heap),
        key=lambda x: x[0],
        reverse=True,
    )
    if progress_cb:
        progress_cb(total_files, root_node.size_bytes, str(root_path))
    return ScanResult(
        root=root_node,
        total_bytes=root_node.size_bytes,
        total_files=total_files,
        total_dirs=total_dirs,
        skipped_paths=skipped,
        categories=dict(sorted(categories.items(), key=lambda kv: kv[1], reverse=True)),
        largest_files=largest,
    )


def _partial_hash(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.blake2b(digest_size=24)
    size = path.stat().st_size
    with path.open("rb") as fh:
        h.update(fh.read(chunk_size))
        if size > chunk_size * 2:
            fh.seek(max(0, size - chunk_size))
            h.update(fh.read(chunk_size))
    return h.hexdigest()


def _full_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(262144), b""):
            h.update(chunk)
    return h.hexdigest()


def find_duplicates(
    root_path: Path,
    *,
    min_size: int = 4096,
    one_filesystem: bool = True,
    progress_cb: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> list[DuplicateGroup]:
    root_path = Path(root_path).resolve()
    root_dev = os.stat(root_path).st_dev
    by_size: dict[int, list[Path]] = defaultdict(list)

    stack = [root_path]
    scanned = 0
    while stack:
        cur = stack.pop()
        if cancel_check and cancel_check():
            raise RuntimeError("Duplicate scan cancelled")
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        st = entry.stat(follow_symlinks=False)
                        if one_filesystem and st.st_dev != root_dev:
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False) and st.st_size >= min_size:
                            by_size[st.st_size].append(Path(entry.path))
                            scanned += 1
                            if progress_cb and scanned % 500 == 0:
                                progress_cb(f"Indexed {scanned} files…")
                    except OSError:
                        continue
        except OSError:
            continue

    size_candidates = {sz: ps for sz, ps in by_size.items() if len(ps) > 1}
    if progress_cb:
        progress_cb(f"Hashing {sum(len(v) for v in size_candidates.values())} size-matched candidates…")

    groups: list[DuplicateGroup] = []
    for sz, paths in size_candidates.items():
        if cancel_check and cancel_check():
            raise RuntimeError("Duplicate scan cancelled")
        by_partial: dict[str, list[Path]] = defaultdict(list)
        for p in paths:
            try:
                by_partial[_partial_hash(p)].append(p)
            except OSError:
                continue
        for p_paths in by_partial.values():
            if len(p_paths) < 2:
                continue
            by_full: dict[str, list[Path]] = defaultdict(list)
            for p in p_paths:
                try:
                    by_full[_full_sha256(p)].append(p)
                except OSError:
                    continue
            for digest, dup_paths in by_full.items():
                if len(dup_paths) > 1:
                    groups.append(
                        DuplicateGroup(sha256=digest, size_bytes=sz, paths=sorted(dup_paths))
                    )

    groups.sort(key=lambda g: g.wasted_bytes, reverse=True)
    return groups


def discover_cache_targets(home: Optional[Path] = None) -> list[CacheTarget]:
    home = Path(home) if home else Path.home()
    candidates = [
        ("Thumbnail Cache", "Generated image/video preview thumbnails", home / ".cache/thumbnails"),
        ("pip Cache", "Downloaded Python wheel & package cache", home / ".cache/pip"),
        ("npm Cache", "Downloaded Node.js package cache", home / ".cache/npm"),
        ("uv Cache", "uv Python package cache", home / ".cache/uv"),
        ("Mesa Shader Cache", "Compiled GPU shader cache (rebuilt automatically)", home / ".cache/mesa_shader_cache"),
        ("Fontconfig Cache", "Font rendering cache", home / ".cache/fontconfig"),
        ("Trash Bin", "Files currently waiting in ~/.local/share/Trash", home / ".local/share/Trash/files"),
        ("Browser Cache (Firefox)", "Firefox HTTP/media cache", home / ".cache/mozilla/firefox"),
        ("Browser Cache (Chrome)", "Google Chrome cache", home / ".cache/google-chrome"),
        ("Browser Cache (Chromium)", "Chromium cache", home / ".cache/chromium"),
    ]
    targets: list[CacheTarget] = []
    for name, desc, path in candidates:
        if path.exists():
            sz, cnt = _dir_size_and_count(path)
            if sz > 0 or cnt > 0:
                targets.append(CacheTarget(name=name, description=desc, path=path, size_bytes=sz, file_count=cnt))
    targets.sort(key=lambda t: t.size_bytes, reverse=True)
    return targets


def move_to_trash(path: Path) -> Path:
    """Move a file or directory to the XDG Trash with a proper .trashinfo file."""
    src = Path(path)
    if not src.exists() and not src.is_symlink():
        raise FileNotFoundError(str(src))
    trash_root = Path.home() / ".local/share/Trash"
    files_dir = trash_root / "files"
    info_dir = trash_root / "info"
    files_dir.mkdir(parents=True, exist_ok=True)
    info_dir.mkdir(parents=True, exist_ok=True)

    target_name = src.name
    dst = files_dir / target_name
    counter = 1
    while dst.exists() or (info_dir / f"{target_name}.trashinfo").exists():
        stem = src.stem if not src.is_dir() else src.name
        ext = src.suffix if not src.is_dir() else ""
        target_name = f"{stem}_{counter}{ext}"
        dst = files_dir / target_name
        counter += 1

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    info_content = (
        "[Trash Info]\n"
        f"Path={quote(str(src.resolve()))}\n"
        f"DeletionDate={now}\n"
    )
    info_file = info_dir / f"{target_name}.trashinfo"
    info_file.write_text(info_content, encoding="utf-8")
    try:
        shutil.move(str(src), str(dst))
    except Exception:
        info_file.unlink(missing_ok=True)
        raise
    return dst


def clear_cache_target(target: CacheTarget) -> int:
    """Safely remove contents inside a known cache directory (never removes the root dir itself)."""
    reclaimed = 0
    if not target.path.exists():
        return 0
    # Special case: if clearing Trash itself, also clean matching trashinfo entries
    is_trash_files = target.path.name == "files" and target.path.parent.name == "Trash"
    for entry in list(target.path.iterdir()):
        try:
            if entry.is_dir() and not entry.is_symlink():
                sz, _ = _dir_size_and_count(entry)
                shutil.rmtree(entry)
                reclaimed += sz
            else:
                reclaimed += entry.stat(follow_symlinks=False).st_size
                entry.unlink()
            if is_trash_files:
                info = target.path.parent / "info" / f"{entry.name}.trashinfo"
                info.unlink(missing_ok=True)
        except OSError:
            continue
    return reclaimed


def list_mounts() -> list[tuple[str, str, int, int, int]]:
    """Return list of (mountpoint, fstype, total, used, free) for local real filesystems."""
    seen: set[str] = set()
    results: list[tuple[str, str, int, int, int]] = []
    skip_fs = {
        "proc", "sysfs", "tmpfs", "devtmpfs", "devpts", "cgroup", "cgroup2",
        "squashfs", "overlay", "debugfs", "tracefs", "securityfs", "pstore",
        "bpf", "fusectl", "mqueue", "hugetlbfs", "configfs", "autofs", "efivarfs",
    }
    try:
        lines = Path("/proc/mounts").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        mp, fstype = parts[1], parts[2]
        if fstype in skip_fs or mp in seen:
            continue
        if not mp.startswith(("/",)):
            continue
        seen.add(mp)
        try:
            du = shutil.disk_usage(mp)
            if du.total > 0:
                results.append((mp, fstype, du.total, du.used, du.free))
        except OSError:
            continue
    if not results:
        du = shutil.disk_usage(str(Path.home()))
        results.append((str(Path.home()), "local", du.total, du.used, du.free))
    return results
