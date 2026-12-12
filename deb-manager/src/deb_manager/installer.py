"""Package import, URL downloading, and APT/dpkg installation helpers."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from . import __version__
from .config import DEFAULT_INBOX_DIR, AppConfig, TrackedUrl, save_config
from .scanner import inspect_deb_file, query_supported_architectures

_FILENAME_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', re.IGNORECASE)

_ARCH_ALIASES: Dict[str, Tuple[str, ...]] = {
    "amd64": ("amd64", "x86_64", "x64"),
    "arm64": ("arm64", "aarch64"),
    "armhf": ("armhf", "armv7l", "armv7"),
    "i386": ("i386", "i686", "x86"),
    "all": ("all", "any", "noarch"),
}


@dataclass
class ImportResult:
    """Summary of files, folders, and URLs added via drag-and-drop or dialogs."""

    added_files: List[Path] = field(default_factory=list)
    added_folders: List[Path] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)


@dataclass
class ActionResult:
    """Result of an install, update, simulate, or remove operation."""

    success: bool
    returncode: int
    message: str
    output: str = ""


@dataclass
class UrlRefreshResult:
    """Result of checking and downloading tracked .deb URLs."""

    downloaded: List[Path] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


@dataclass
class CleanupResult:
    """Summary of trashing or deleting superseded .deb builds."""

    trashed: List[Path] = field(default_factory=list)
    deleted: List[Path] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def _is_under_any(target: Path, folders: Iterable[Path]) -> bool:
    """Return True if target resides inside any folder in `folders`."""
    try:
        resolved_target = target.resolve()
    except OSError:
        resolved_target = target
    for folder in folders:
        try:
            resolved_folder = folder.resolve()
            resolved_target.relative_to(resolved_folder)
            return True
        except (OSError, ValueError):
            continue
    return False


def import_local_paths(paths: Iterable[Path], cfg: AppConfig) -> ImportResult:
    """Import dropped or selected .deb files and folders into configuration/inbox."""
    result = ImportResult()
    watched = cfg.normalized_folders()
    inbox = Path(cfg.inbox_dir or DEFAULT_INBOX_DIR).expanduser()

    for raw_path in paths:
        p = Path(raw_path).expanduser()
        if not p.exists():
            result.skipped.append(f"Missing path: {p}")
            continue

        if p.is_dir():
            resolved_str = str(p.resolve())
            existing_set = {str(w.resolve()) for w in watched if w.exists()}
            if resolved_str not in existing_set:
                cfg.watched_folders.append(str(p))
                watched.append(p)
                result.added_folders.append(p)
            else:
                result.skipped.append(f"Folder already watched: {p}")
            continue

        if p.suffix.lower() != ".deb":
            result.skipped.append(f"Not a .deb file: {p.name}")
            continue

        info = inspect_deb_file(p)
        if info is None:
            result.skipped.append(f"Invalid .deb package: {p.name}")
            continue

        if _is_under_any(p, watched):
            result.added_files.append(p)
            continue

        if cfg.copy_dropped_to_inbox:
            inbox.mkdir(parents=True, exist_ok=True)
            dest = inbox / p.name
            if dest.exists():
                dest_info = inspect_deb_file(dest)
                # Keep distinct filename if a different version/package shares the filename
                if dest_info is None or (
                    dest_info.package != info.package or dest_info.version != info.version
                ):
                    safe_name = f"{info.package}_{info.version}_{info.architecture}.deb"
                    dest = inbox / safe_name
            try:
                if not dest.exists() or dest.stat().st_size != p.stat().st_size:
                    shutil.copy2(p, dest)
                result.added_files.append(dest)
            except OSError as exc:
                result.skipped.append(f"Failed to copy {p.name}: {exc}")
        else:
            resolved_str = str(p.resolve())
            if resolved_str not in cfg.tracked_files:
                cfg.tracked_files.append(resolved_str)
            result.added_files.append(p)

    save_config(cfg)
    return result


def _derive_download_filename(url: str, headers: object) -> str:
    """Determine a safe .deb filename from HTTP headers or URL."""
    content_disp = ""
    if hasattr(headers, "get"):
        content_disp = str(headers.get("Content-Disposition") or "")
    m = _FILENAME_RE.search(content_disp)
    if m:
        candidate = Path(urllib.parse.unquote(m.group(1))).name
        if candidate:
            return candidate if candidate.lower().endswith(".deb") else f"{candidate}.deb"

    parsed = urllib.parse.urlparse(url)
    base = Path(urllib.parse.unquote(parsed.path)).name
    if base:
        return base if base.lower().endswith(".deb") else f"{base}.deb"
    return "downloaded_package.deb"


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _github_release_api_url(url: str) -> Optional[str]:
    """Convert a GitHub repo or release page URL to its GitHub REST API endpoint."""
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc.lower() not in ("github.com", "www.github.com"):
        return None
    if parsed.path.lower().endswith(".deb"):
        return None

    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]

    if len(parts) == 2:
        return f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    if parts[2] == "releases":
        if len(parts) == 3 or (len(parts) == 4 and parts[3] == "latest"):
            return f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
        if len(parts) >= 5 and parts[3] == "tag":
            tag = urllib.parse.quote(parts[4], safe="")
            return f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{tag}"
    return None


def _asset_arch_priority(
    asset_name: str, host_arch: str, supported_arches: Set[str]
) -> Optional[int]:
    """Rank a release asset filename by architecture compatibility (lower is better)."""
    lowered = asset_name.lower()
    matched_groups: List[str] = []
    for deb_arch, aliases in _ARCH_ALIASES.items():
        for alias in aliases:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", lowered):
                matched_groups.append(deb_arch)
                break

    if not matched_groups:
        return 3
    if host_arch and host_arch in matched_groups:
        return 0
    if "all" in matched_groups:
        return 1
    if any(arch in supported_arches for arch in matched_groups):
        return 2
    return None


def _resolve_github_release_deb_url(
    url: str,
    on_log: Optional[Callable[[str], None]] = None,
) -> str:
    """Resolve a GitHub repo or release URL to the best matching .deb asset URL."""
    api_url = _github_release_api_url(url)
    if api_url is None:
        return url

    log = on_log or (lambda _m: None)
    log(f"[GitHub] Querying release metadata: {api_url}")
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"DebManager/{__version__}",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    assets = payload.get("assets") if isinstance(payload, dict) else None
    if not isinstance(assets, list):
        raise ValueError(f"GitHub release returned no assets for {url}")

    deb_assets = [
        a
        for a in assets
        if isinstance(a, dict)
        and str(a.get("name", "")).lower().endswith(".deb")
        and a.get("browser_download_url")
    ]
    if not deb_assets:
        raise ValueError(f"No .deb assets found in GitHub release: {url}")

    host_arch, supported_arches = query_supported_architectures()
    scored: List[Tuple[int, str, str]] = []
    for asset in deb_assets:
        name = str(asset["name"])
        prio = _asset_arch_priority(name, host_arch, supported_arches)
        if prio is not None:
            scored.append((prio, name, str(asset["browser_download_url"])))

    if not scored:
        arch_label = host_arch or "host"
        raise ValueError(f"No .deb release asset matches {arch_label} architecture in {url}")

    scored.sort(key=lambda item: (item[0], item[1].lower()))
    chosen_url = scored[0][2]
    log(f"[GitHub] Selected asset: {scored[0][1]}")
    return chosen_url


def _record_tracked_url(
    cfg: AppConfig,
    url: str,
    filename: str,
    package: str,
    etag: str,
    last_modified: str,
) -> None:
    """Insert or update a tracked URL entry with HTTP caching headers and persist."""
    now = _utc_now_iso()
    existing = next((u for u in cfg.tracked_urls if u.get("url") == url), None)
    if existing is None:
        cfg.tracked_urls.append(
            TrackedUrl(
                url=url,
                filename=filename,
                package=package,
                etag=etag,
                last_modified=last_modified,
                last_checked=now,
            ).to_dict()
        )
    else:
        existing["filename"] = filename
        existing["package"] = package
        existing["etag"] = etag
        existing["last_modified"] = last_modified
        existing["last_checked"] = now
    save_config(cfg)


def _download_url_internal(
    url: str,
    cfg: AppConfig,
    on_log: Optional[Callable[[str], None]] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
    conditional: bool = False,
    existing_entry: Optional[Dict[str, str]] = None,
) -> Optional[Path]:
    """Download a .deb from HTTP(S) or GitHub release URL; returns None on HTTP 304."""
    log = on_log or (lambda _m: None)
    prog = on_progress or (lambda _d, _t: None)

    cleaned = url.strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid .deb URL: {cleaned}")

    inbox = Path(cfg.inbox_dir or DEFAULT_INBOX_DIR).expanduser()
    inbox.mkdir(parents=True, exist_ok=True)

    fetch_url = _resolve_github_release_deb_url(cleaned, on_log=log)
    headers: Dict[str, str] = {"User-Agent": f"DebManager/{__version__} (+https://debian.org)"}

    if conditional and existing_entry:
        prev_name = existing_entry.get("filename", "").strip()
        local_exists = bool(prev_name and (inbox / prev_name).is_file())
        if local_exists:
            if existing_entry.get("etag"):
                headers["If-None-Match"] = existing_entry["etag"]
            if existing_entry.get("last_modified"):
                headers["If-Modified-Since"] = existing_entry["last_modified"]

    log(f"[Download] Fetching {fetch_url} ...")
    req = urllib.request.Request(fetch_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            final_url = resp.geturl() or fetch_url
            filename = _derive_download_filename(final_url, resp.headers)
            total_header = resp.headers.get("Content-Length")
            total_bytes = int(total_header) if total_header and total_header.isdigit() else 0
            etag = str(resp.headers.get("ETag") or "").strip()
            last_modified = str(resp.headers.get("Last-Modified") or "").strip()

            tmp_path = inbox / f".{filename}.part"
            downloaded = 0
            try:
                with open(tmp_path, "wb") as fh:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        fh.write(chunk)
                        downloaded += len(chunk)
                        prog(downloaded, total_bytes)
            except Exception:
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
                raise
    except urllib.error.HTTPError as exc:
        if conditional and exc.code == 304:
            if existing_entry is not None:
                existing_entry["last_checked"] = _utc_now_iso()
                save_config(cfg)
            log(f"[Update Check] Up to date (304 Not Modified): {cleaned}")
            return None
        raise

    target_path = inbox / filename
    tmp_path.replace(target_path)

    info = inspect_deb_file(target_path)
    if info is None:
        target_path.unlink(missing_ok=True)
        raise ValueError(f"Downloaded file from {cleaned} is not a valid .deb package.")

    # Normalize filename if generic
    canonical_name = f"{info.package}_{info.version}_{info.architecture}.deb"
    if filename == "downloaded_package.deb":
        canonical_path = inbox / canonical_name
        target_path.replace(canonical_path)
        target_path = canonical_path

    _record_tracked_url(cfg, cleaned, target_path.name, info.package, etag, last_modified)
    log(f"[Download] Saved {info.package} {info.version} -> {target_path}")
    return target_path


def download_deb_from_url(
    url: str,
    cfg: AppConfig,
    on_log: Optional[Callable[[str], None]] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """Download a .deb package from an HTTP/HTTPS or GitHub release URL into the inbox."""
    result = _download_url_internal(
        url,
        cfg,
        on_log=on_log,
        on_progress=on_progress,
        conditional=False,
    )
    assert result is not None
    return result


def refresh_tracked_urls(
    cfg: AppConfig,
    on_log: Optional[Callable[[str], None]] = None,
) -> UrlRefreshResult:
    """Check saved .deb URLs conditionally for updates and collect per-URL errors."""
    log = on_log or (lambda _m: None)
    result = UrlRefreshResult()
    for entry in list(cfg.tracked_urls):
        url = entry.get("url", "").strip()
        if not url:
            continue
        try:
            saved = _download_url_internal(
                url,
                cfg,
                on_log=log,
                conditional=True,
                existing_entry=entry,
            )
            if saved is None:
                result.unchanged.append(url)
            else:
                result.downloaded.append(saved)
        except (urllib.error.URLError, json.JSONDecodeError, ValueError, OSError) as exc:
            err_msg = f"{url}: {exc}"
            log(f"[Update Check] Failed for {err_msg}")
            result.errors.append(err_msg)
    return result


def _build_privileged_cmd(base_cmd: List[str], use_pkexec: bool) -> List[str]:
    """Wrap command with pkexec or sudo when not running as root."""
    if os.geteuid() == 0:
        return ["env", "DEBIAN_FRONTEND=noninteractive", *base_cmd]
    if use_pkexec:
        return ["pkexec", "env", "DEBIAN_FRONTEND=noninteractive", *base_cmd]
    return ["sudo", "env", "DEBIAN_FRONTEND=noninteractive", *base_cmd]


def _run_streaming_command(
    cmd: List[str],
    on_log: Optional[Callable[[str], None]] = None,
) -> int:
    """Execute a command and stream combined stdout/stderr lines."""
    log = on_log or (lambda _m: None)
    log(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert proc.stdout is not None
    try:
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\r\n")
            if line:
                log(line)
    finally:
        proc.stdout.close()
    return proc.wait()


def _validate_deb_paths(
    deb_paths: List[Path],
) -> Tuple[Optional[List[str]], Optional[ActionResult]]:
    """Validate and resolve local .deb paths for APT operations."""
    if not deb_paths:
        return None, ActionResult(False, 1, "No .deb packages selected.")

    resolved_args: List[str] = []
    for p in deb_paths:
        if not p.is_file():
            return None, ActionResult(False, 1, f"Package file not found: {p}")
        resolved_args.append(str(p.resolve()))
    return resolved_args, None


def simulate_install_packages(
    deb_paths: List[Path],
    allow_downgrades: bool = False,
) -> ActionResult:
    """Run an unprivileged `apt-get -s install` dry-run preview."""
    resolved_args, err = _validate_deb_paths(deb_paths)
    if err is not None:
        return err
    assert resolved_args is not None

    apt_cmd = ["/usr/bin/apt-get", "-s", "install", "--reinstall"]
    if allow_downgrades:
        apt_cmd.append("--allow-downgrades")
    apt_cmd.extend(resolved_args)

    try:
        proc = subprocess.run(
            apt_cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return ActionResult(False, 1, f"Failed to run apt-get simulation: {exc}")

    output = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
    if proc.returncode == 0:
        return ActionResult(
            True,
            0,
            f"Simulation succeeded for {len(deb_paths)} package(s).",
            output=output,
        )
    return ActionResult(
        False,
        proc.returncode,
        f"Simulation exited with code {proc.returncode}.",
        output=output,
    )


def install_deb_packages(
    deb_paths: List[Path],
    use_pkexec: bool = True,
    allow_downgrades: bool = False,
    on_log: Optional[Callable[[str], None]] = None,
) -> ActionResult:
    """Install or update one or more local .deb packages in a single APT transaction."""
    log = on_log or (lambda _m: None)
    resolved_args, err = _validate_deb_paths(deb_paths)
    if err is not None:
        return err
    assert resolved_args is not None

    apt_cmd = ["/usr/bin/apt-get", "install", "-y", "--reinstall"]
    if allow_downgrades:
        apt_cmd.append("--allow-downgrades")
    apt_cmd.extend(resolved_args)

    cmd = _build_privileged_cmd(apt_cmd, use_pkexec=use_pkexec)
    rc = _run_streaming_command(cmd, on_log=log)

    if rc == 0:
        msg = f"Successfully installed/updated {len(deb_paths)} package(s)."
        log(f"[Done] {msg}")
        return ActionResult(True, rc, msg)
    if rc in (126, 127):
        msg = "Authentication cancelled or pkexec unavailable."
        log(f"[Cancelled] {msg}")
        return ActionResult(False, rc, msg)

    msg = f"APT exited with code {rc}. Check the activity log for details."
    log(f"[Error] {msg}")
    return ActionResult(False, rc, msg)


def cleanup_older_builds(
    deb_paths: Iterable[Path],
    cfg: Optional[AppConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> CleanupResult:
    """Move superseded .deb files to Trash via `gio trash`, falling back to unlink."""
    log = on_log or (lambda _m: None)
    result = CleanupResult()
    seen: Set[str] = set()
    removed_keys: Set[str] = set()

    for raw in deb_paths:
        p = Path(raw)
        try:
            key = str(p.resolve())
        except OSError:
            key = str(p)
        if key in seen or not p.is_file():
            continue
        seen.add(key)

        trashed = False
        try:
            proc = subprocess.run(
                ["gio", "trash", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                trashed = True
        except OSError:
            trashed = False

        if trashed:
            result.trashed.append(p)
            removed_keys.update({str(p), key})
            log(f"[Cleanup] Moved to Trash: {p}")
            continue

        try:
            p.unlink()
            result.deleted.append(p)
            removed_keys.update({str(p), key})
            log(f"[Cleanup] Deleted: {p}")
        except OSError as exc:
            err_msg = f"{p}: {exc}"
            result.errors.append(err_msg)
            log(f"[Cleanup Error] {err_msg}")

    if cfg is not None and removed_keys and cfg.tracked_files:
        new_tracked = [f for f in cfg.tracked_files if f not in removed_keys]
        if len(new_tracked) != len(cfg.tracked_files):
            cfg.tracked_files = new_tracked
            save_config(cfg)

    return result


def remove_packages(
    package_names: List[str],
    use_pkexec: bool = True,
    on_log: Optional[Callable[[str], None]] = None,
) -> ActionResult:
    """Uninstall one or more packages via apt-get."""
    log = on_log or (lambda _m: None)
    clean_names = [n.strip() for n in package_names if n.strip()]
    if not clean_names:
        return ActionResult(False, 1, "No installed packages selected for removal.")

    apt_cmd = ["/usr/bin/apt-get", "remove", "-y", *clean_names]
    cmd = _build_privileged_cmd(apt_cmd, use_pkexec=use_pkexec)
    rc = _run_streaming_command(cmd, on_log=log)

    if rc == 0:
        msg = f"Removed {len(clean_names)} package(s)."
        log(f"[Done] {msg}")
        return ActionResult(True, rc, msg)
    if rc in (126, 127):
        msg = "Authentication cancelled or pkexec unavailable."
        log(f"[Cancelled] {msg}")
        return ActionResult(False, rc, msg)

    msg = f"Package removal exited with code {rc}."
    log(f"[Error] {msg}")
    return ActionResult(False, rc, msg)
