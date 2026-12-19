from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import STEAM_APP_ID

# Known HITMAN3.exe MD5 hashes supported by Simple Mod Framework
KNOWN_GAME_HASHES: dict[str, str] = {
    "023b684ad9e0270bed4a0a82d685a4bc": "Epic (Base)",
    "feab6885268f174e57688f86f6fb9ac6": "Epic (Ansel Unlock)",
    "440c835b019ab026dbb0aee48aa9552a": "Steam (Base)",
    "fe1867aa38e373ef0592611416129c67": "Steam (Ansel Unlock)",
}

# Full HITMAN 3 / World of Assassination ships base chunks chunk0..chunk29
# (plus optional empty chunk30.rpkg placeholder). Starter Pack / incomplete installs
# omit campaign chunks.
REQUIRED_BASE_CHUNKS = tuple(f"chunk{i}.rpkg" for i in range(30))
MIN_CHUNK_BYTES = 1024 * 1024  # 1 MiB


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


@dataclass
class WineRuntimeInfo:
    available: bool
    kind: str  # "proton" | "wine" | "none"
    name: str
    wine_bin: str | None = None
    proton_script: str | None = None
    steam_root: str | None = None
    seven_zip_bin: str | None = None


@dataclass
class Hitman3Install:
    game_dir: str
    source: str  # "steam" | "heroic" | "lutris" | "custom"
    is_full_install: bool
    platform_name: str
    exe_md5: str | None
    runtime_dir: str
    retail_dir: str
    runtime_size_bytes: int
    present_chunks: int
    required_chunks: int
    smf_dir: str
    smf_configured: bool
    checks: list[CheckResult] = field(default_factory=list)
    missing_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["checks"] = [asdict(c) for c in self.checks]
        return data


def parse_vdf(text: str) -> dict[str, Any]:
    """Parse Valve KeyValues (VDF/ACF) text into nested dicts."""
    tokens = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"|(\{|\})', text)
    stack: list[dict[str, Any]] = [{}]
    pending_key: str | None = None

    for quoted, brace in tokens:
        if brace == "{":
            if pending_key is None:
                pending_key = "_root"
            new_obj: dict[str, Any] = {}
            stack[-1][pending_key] = new_obj
            stack.append(new_obj)
            pending_key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            pending_key = None
        else:
            value = quoted.replace("\\\\", "\\").replace('\\"', '"')
            if pending_key is None:
                pending_key = value
            else:
                stack[-1][pending_key] = value
                pending_key = None

    return stack[0]


def discover_steam_roots(home: Path | None = None) -> list[Path]:
    """Return deduplicated Steam root directories present on the system."""
    home = home or Path.home()
    candidates = [
        home / ".steam" / "steam",
        home / ".local" / "share" / "Steam",
        home / ".steam" / "debian-installation",
        home / ".var" / "app" / "com.valvesoftware.Steam" / "data" / "Steam",
    ]
    roots: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate.is_dir():
            resolved = str(candidate.resolve())
            if resolved not in seen:
                seen.add(resolved)
                roots.append(Path(resolved))
    return roots


def discover_steam_library_folders(steam_roots: list[Path] | None = None) -> list[Path]:
    """Return all Steam library folders (including external drives via libraryfolders.vdf)."""
    steam_roots = steam_roots if steam_roots is not None else discover_steam_roots()
    libraries: list[Path] = []
    seen: set[str] = set()

    def _add(lib_path: Path) -> None:
        if lib_path.is_dir():
            resolved = str(lib_path.resolve())
            if resolved not in seen:
                seen.add(resolved)
                libraries.append(Path(resolved))

    for root in steam_roots:
        _add(root)
        vdf_path = root / "steamapps" / "libraryfolders.vdf"
        if not vdf_path.is_file():
            continue
        try:
            parsed = parse_vdf(vdf_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue

        folder_section = parsed.get("libraryfolders") or parsed.get("LibraryFolders") or parsed
        if isinstance(folder_section, dict):
            for key, entry in folder_section.items():
                if isinstance(entry, dict) and "path" in entry:
                    _add(Path(str(entry["path"])))
                elif key.isdigit() and isinstance(entry, str):
                    _add(Path(entry))

    return libraries


def _compute_md5(file_path: Path) -> str | None:
    try:
        h = hashlib.md5()
        with file_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _dir_size_bytes(directory: Path) -> int:
    total = 0
    try:
        for entry in directory.iterdir():
            if entry.is_file():
                try:
                    total += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def inspect_hitman3_dir(
    game_dir: Path,
    source: str = "custom",
    app_manifest: dict[str, Any] | None = None,
) -> Hitman3Install:
    """Validate whether ``game_dir`` is a full HITMAN 3 / World of Assassination install."""
    game_dir = game_dir.expanduser().resolve()
    retail_dir = game_dir / "Retail"
    runtime_dir = game_dir / "Runtime"
    exe_path = retail_dir / "HITMAN3.exe"
    launcher_path = game_dir / "Launcher.exe"
    thumbs_path = retail_dir / "thumbs.dat"
    pkgdef_path = runtime_dir / "packagedefinition.txt"
    smf_dir = game_dir / "Simple Mod Framework"

    checks: list[CheckResult] = []
    missing_reasons: list[str] = []

    # 1. Game root & Launcher.exe
    has_root = game_dir.is_dir() and launcher_path.is_file()
    checks.append(
        CheckResult(
            "Game directory & Launcher.exe",
            has_root,
            str(launcher_path) if has_root else f"Missing {launcher_path}",
        )
    )
    if not has_root:
        missing_reasons.append("Launcher.exe not found in game directory")

    # 2. Retail/HITMAN3.exe + MD5 verification
    has_exe = exe_path.is_file() and exe_path.stat().st_size > 1024 * 1024
    exe_md5 = _compute_md5(exe_path) if has_exe else None
    platform_name = KNOWN_GAME_HASHES.get(exe_md5 or "", "Unknown / Custom Build")
    checks.append(
        CheckResult(
            "Retail/HITMAN3.exe",
            has_exe,
            f"{platform_name} (md5: {exe_md5})" if has_exe else f"Missing or invalid {exe_path}",
        )
    )
    if not has_exe:
        missing_reasons.append("Retail/HITMAN3.exe is missing or invalid")

    # 3. Retail/thumbs.dat readable & writable
    thumbs_ok = thumbs_path.is_file() and os.access(thumbs_path, os.R_OK | os.W_OK)
    checks.append(
        CheckResult(
            "Retail/thumbs.dat (R/W)",
            thumbs_ok,
            f"{thumbs_path.stat().st_size} bytes, writable" if thumbs_ok else f"Missing or not writable: {thumbs_path}",
        )
    )
    if not thumbs_ok:
        missing_reasons.append("Retail/thumbs.dat is missing or not writable")

    # 4. Runtime/packagedefinition.txt
    pkgdef_ok = pkgdef_path.is_file() and pkgdef_path.stat().st_size > 1024
    checks.append(
        CheckResult(
            "Runtime/packagedefinition.txt",
            pkgdef_ok,
            f"{pkgdef_path.stat().st_size} bytes" if pkgdef_ok else f"Missing or empty: {pkgdef_path}",
        )
    )
    if not pkgdef_ok:
        missing_reasons.append("Runtime/packagedefinition.txt is missing or empty")

    # 5. Full chunk0..chunk29 check (distinguishes Full WOA/H3 from Free Starter Pack)
    present_chunks = 0
    missing_chunks: list[str] = []
    if runtime_dir.is_dir():
        for chunk_name in REQUIRED_BASE_CHUNKS:
            chunk_file = runtime_dir / chunk_name
            if chunk_file.is_file() and chunk_file.stat().st_size >= MIN_CHUNK_BYTES:
                present_chunks += 1
            else:
                missing_chunks.append(chunk_name)
    else:
        missing_chunks = list(REQUIRED_BASE_CHUNKS)

    all_chunks_ok = present_chunks == len(REQUIRED_BASE_CHUNKS)
    runtime_size = _dir_size_bytes(runtime_dir) if runtime_dir.is_dir() else 0
    runtime_gb = runtime_size / (1024 ** 3)
    if all_chunks_ok:
        chunk_detail = f"All {present_chunks}/{len(REQUIRED_BASE_CHUNKS)} base chunks present ({runtime_gb:.1f} GiB)"
    else:
        preview = ", ".join(missing_chunks[:5]) + ("..." if len(missing_chunks) > 5 else "")
        chunk_detail = f"Only {present_chunks}/{len(REQUIRED_BASE_CHUNKS)} base chunks present (missing {preview}) — Starter Pack or incomplete install"
        missing_reasons.append(f"Incomplete Runtime chunks ({present_chunks}/{len(REQUIRED_BASE_CHUNKS)})")
    checks.append(CheckResult("Full Game Chunks (chunk0–chunk29)", all_chunks_ok, chunk_detail))

    # 6. Steam appmanifest state check (if Steam-managed)
    steam_ok = True
    if app_manifest is not None:
        state = app_manifest.get("AppState", app_manifest)
        state_flags = str(state.get("StateFlags", ""))
        bytes_to_dl = str(state.get("BytesToDownload", ""))
        bytes_dl = str(state.get("BytesDownloaded", ""))
        download_complete = (not bytes_to_dl) or (bytes_to_dl == bytes_dl)
        steam_ok = state_flags == "4" and download_complete
        checks.append(
            CheckResult(
                "Steam AppManifest State",
                steam_ok,
                f"StateFlags={state_flags} (Installed)" if steam_ok else f"StateFlags={state_flags}, downloaded {bytes_dl}/{bytes_to_dl}",
            )
        )
        if not steam_ok:
            missing_reasons.append("Steam installation/download is not complete (StateFlags != 4)")

    is_full = has_root and has_exe and thumbs_ok and pkgdef_ok and all_chunks_ok and steam_ok
    smf_configured = (smf_dir / "config.json").is_file()

    return Hitman3Install(
        game_dir=str(game_dir),
        source=source,
        is_full_install=is_full,
        platform_name=platform_name,
        exe_md5=exe_md5,
        runtime_dir=str(runtime_dir),
        retail_dir=str(retail_dir),
        runtime_size_bytes=runtime_size,
        present_chunks=present_chunks,
        required_chunks=len(REQUIRED_BASE_CHUNKS),
        smf_dir=str(smf_dir),
        smf_configured=smf_configured,
        checks=checks,
        missing_reasons=missing_reasons,
    )


def detect_wine_runtime(steam_roots: list[Path] | None = None) -> WineRuntimeInfo:
    """Find Steam Proton (preferred) or system Wine, plus native 7z."""
    steam_roots = steam_roots if steam_roots is not None else discover_steam_roots()
    seven_zip = shutil.which("7z") or shutil.which("7za")

    preferred = [
        "Proton - Experimental",
        "Proton Hotfix",
        "Proton 9.0 (Beta)",
        "Proton 9.0",
        "Proton 8.0",
    ]

    for root in steam_roots:
        common_dir = root / "steamapps" / "common"
        if not common_dir.is_dir():
            continue
        try:
            entries = [p.name for p in common_dir.iterdir() if p.is_dir()]
        except OSError:
            continue

        ordered = [name for name in preferred if name in entries] + sorted(
            [name for name in entries if name.lower().startswith("proton") and name not in preferred],
            reverse=True,
        )
        for folder in ordered:
            proton_dir = common_dir / folder
            wine_bin = proton_dir / "files" / "bin" / "wine"
            proton_script = proton_dir / "proton"
            if wine_bin.is_file():
                return WineRuntimeInfo(
                    available=True,
                    kind="proton",
                    name=folder,
                    wine_bin=str(wine_bin),
                    proton_script=str(proton_script) if proton_script.is_file() else None,
                    steam_root=str(root),
                    seven_zip_bin=seven_zip,
                )

    system_wine = shutil.which("wine") or shutil.which("wine64")
    if system_wine:
        return WineRuntimeInfo(
            available=True,
            kind="wine",
            name="System Wine",
            wine_bin=system_wine,
            seven_zip_bin=seven_zip,
        )

    return WineRuntimeInfo(
        available=False,
        kind="none",
        name="Not found",
        seven_zip_bin=seven_zip,
    )


def _discover_heroic_dirs(home: Path) -> list[Path]:
    dirs: list[Path] = []
    heroic_configs = [
        home / ".config" / "heroic" / "installed.json",
        home / ".var" / "app" / "com.heroicgameslauncher.hgl" / "config" / "heroic" / "installed.json",
    ]
    for cfg in heroic_configs:
        if not cfg.is_file():
            continue
        try:
            data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        items = data.get("installed", []) if isinstance(data, dict) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).lower()
            install_path = item.get("install_path")
            if install_path and ("hitman" in title):
                p = Path(str(install_path))
                if p.is_dir():
                    dirs.append(p)
    return dirs


def _discover_lutris_dirs(home: Path) -> list[Path]:
    dirs: list[Path] = []
    lutris_games = home / ".local" / "share" / "lutris" / "games"
    if not lutris_games.is_dir():
        return dirs
    for yml in lutris_games.glob("*.yml"):
        if "hitman" not in yml.name.lower():
            continue
        try:
            text = yml.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            m = re.match(r"^\s*(?:exe|working_dir)\s*:\s*(.+)$", line)
            if m:
                raw = m.group(1).strip().strip('"').strip("'")
                p = Path(raw)
                if p.name.lower() in {"hitman3.exe", "launcher.exe"}:
                    candidate = p.parent.parent if p.parent.name.lower() == "retail" else p.parent
                    if candidate.is_dir():
                        dirs.append(candidate)
    return dirs


def scan_all_installations(
    custom_paths: list[str | Path] | None = None,
    home: Path | None = None,
) -> list[Hitman3Install]:
    """Scan Steam, Heroic, Lutris, and custom paths for HITMAN 3 installations."""
    home = home or Path.home()
    candidates: list[tuple[Path, str, dict[str, Any] | None]] = []

    steam_roots = discover_steam_roots(home)
    for lib in discover_steam_library_folders(steam_roots):
        steamapps = lib / "steamapps"
        manifest_path = steamapps / f"appmanifest_{STEAM_APP_ID}.acf"
        app_manifest: dict[str, Any] | None = None
        install_dir_name = "HITMAN 3"
        if manifest_path.is_file():
            try:
                app_manifest = parse_vdf(manifest_path.read_text(encoding="utf-8", errors="replace"))
                state = app_manifest.get("AppState", app_manifest)
                install_dir_name = str(state.get("installdir") or "HITMAN 3")
            except OSError:
                app_manifest = None

        common = steamapps / "common"
        for folder_name in {install_dir_name, "HITMAN 3", "HITMAN World of Assassination"}:
            game_dir = common / folder_name
            if game_dir.is_dir():
                candidates.append((game_dir, "steam", app_manifest))

    for h_dir in _discover_heroic_dirs(home):
        candidates.append((h_dir, "heroic", None))

    for l_dir in _discover_lutris_dirs(home):
        candidates.append((l_dir, "lutris", None))

    for custom in custom_paths or []:
        c_path = Path(custom).expanduser()
        if c_path.is_dir():
            candidates.append((c_path, "custom", None))

    results: list[Hitman3Install] = []
    seen: set[str] = set()
    for game_dir, source, manifest in candidates:
        resolved = str(game_dir.resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        results.append(inspect_hitman3_dir(Path(resolved), source=source, app_manifest=manifest))

    results.sort(key=lambda item: (not item.is_full_install, -item.present_chunks, item.game_dir))
    return results
