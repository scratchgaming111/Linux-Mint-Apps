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
from .scanner import inspect_deb_file, query_supported_architectures, scan_deb_packages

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


def verify_admin_password(password: str) -> Tuple[bool, str]:
    """Validate the user's sudo/admin password without caching credentials or logging secrets."""
    if os.geteuid() == 0:
        return True, "Running as root."
    if not password:
        return False, "Please enter your admin password."
    try:
        proc = subprocess.run(
            ["sudo", "-S", "-k", "-v", "-p", ""],
            input=f"{password}\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Failed to run sudo check: {exc}"
    if proc.returncode == 0:
        return True, "Admin password verified."
    return False, "Incorrect admin password or account lacks sudo privileges."


def _build_privileged_cmd(
    base_cmd: List[str],
    use_pkexec: bool,
    admin_password: Optional[str] = None,
) -> List[str]:
    """Wrap command with sudo -S, pkexec, or sudo when not running as root."""
    if os.geteuid() == 0:
        return ["env", "DEBIAN_FRONTEND=noninteractive", *base_cmd]
    if admin_password is not None:
        return ["sudo", "-S", "-k", "-p", "", "env", "DEBIAN_FRONTEND=noninteractive", *base_cmd]
    if use_pkexec:
        return ["pkexec", "env", "DEBIAN_FRONTEND=noninteractive", *base_cmd]
    return ["sudo", "env", "DEBIAN_FRONTEND=noninteractive", *base_cmd]


def _run_streaming_command(
    cmd: List[str],
    on_log: Optional[Callable[[str], None]] = None,
    stdin_text: Optional[str] = None,
) -> int:
    """Execute a command and stream combined stdout/stderr lines."""
    log = on_log or (lambda _m: None)
    log(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE if stdin_text is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    if stdin_text is not None and proc.stdin is not None:
        try:
            proc.stdin.write(stdin_text)
            proc.stdin.flush()
        except OSError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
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

    apt_cmd = ["/usr/bin/apt-get", "-s", "install", "--reinstall", "--no-remove"]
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
    if "the following packages will be removed:" in output.lower():
        return ActionResult(
            False,
            1,
            "Blocked: APT proposed removing existing packages (--no-remove).",
            output=output,
        )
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
    admin_password: Optional[str] = None,
) -> ActionResult:
    """Install or update one or more local .deb packages in a single APT transaction."""
    log = on_log or (lambda _m: None)
    resolved_args, err = _validate_deb_paths(deb_paths)
    if err is not None:
        return err
    assert resolved_args is not None

    apt_cmd = ["/usr/bin/apt-get", "install", "-y", "--reinstall", "--no-remove"]
    if allow_downgrades:
        apt_cmd.append("--allow-downgrades")
    apt_cmd.extend(resolved_args)

    cmd = _build_privileged_cmd(apt_cmd, use_pkexec=use_pkexec, admin_password=admin_password)
    stdin_payload = f"{admin_password}\n" if admin_password is not None and os.geteuid() != 0 else None
    rc = _run_streaming_command(cmd, on_log=log, stdin_text=stdin_payload)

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


def refresh_apt_cache(
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> ActionResult:
    """Run `apt-get update` to detect newly published upgradable versions."""
    log = on_log or (lambda _m: None)
    apt_cmd = ["/usr/bin/apt-get", "update"]
    cmd = _build_privileged_cmd(apt_cmd, use_pkexec=use_pkexec, admin_password=admin_password)
    stdin_payload = f"{admin_password}\n" if admin_password is not None and os.geteuid() != 0 else None
    rc = _run_streaming_command(cmd, on_log=log, stdin_text=stdin_payload)
    if rc == 0:
        msg = "APT package lists refreshed."
        log(f"[Done] {msg}")
        return ActionResult(True, rc, msg)
    if rc in (126, 127):
        return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
    return ActionResult(False, rc, f"apt-get update exited with code {rc}.")


def simulate_system_upgrade(full_upgrade: bool = False) -> ActionResult:
    """Run unprivileged `apt-get -s upgrade --with-new-pkgs` or `dist-upgrade` dry-run."""
    if full_upgrade:
        apt_cmd = ["/usr/bin/apt-get", "-s", "dist-upgrade"]
        mode_label = "dist-upgrade"
    else:
        apt_cmd = ["/usr/bin/apt-get", "-s", "upgrade", "--with-new-pkgs"]
        mode_label = "upgrade --with-new-pkgs"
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
    if not full_upgrade and "the following packages will be removed:" in output.lower():
        return ActionResult(
            False,
            1,
            "Blocked: APT proposed removing packages during safe system upgrade.",
            output=output,
        )
    if proc.returncode == 0:
        return ActionResult(True, 0, f"System {mode_label} dry-run succeeded.", output=output)
    return ActionResult(
        False,
        proc.returncode,
        f"System {mode_label} simulation exited with code {proc.returncode}.",
        output=output,
    )


def upgrade_system_apt(
    full_upgrade: bool = False,
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> ActionResult:
    """Upgrade all installed system APT packages via `upgrade --with-new-pkgs` or `dist-upgrade`."""
    log = on_log or (lambda _m: None)
    if full_upgrade:
        apt_cmd = ["/usr/bin/apt-get", "dist-upgrade", "-y"]
        label = "dist-upgrade"
    else:
        apt_cmd = ["/usr/bin/apt-get", "upgrade", "-y", "--with-new-pkgs"]
        label = "upgrade --with-new-pkgs"

    rc = _run_privileged_command(
        apt_cmd,
        use_pkexec=use_pkexec,
        admin_password=admin_password,
        on_log=log,
    )
    if rc == 0:
        msg = f"System APT {label} complete."
        log(f"[Done] {msg}")
        return ActionResult(True, rc, msg)
    if rc in (126, 127):
        return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
    msg = f"System APT {label} exited with code {rc}."
    log(f"[Error] {msg}")
    return ActionResult(False, rc, msg)


def simulate_dependency_upgrades(apt_packages: List[str]) -> ActionResult:
    """Run unprivileged `apt-get -s install` dry-run for missing/upgradable APT dependencies."""
    clean = sorted({p.strip() for p in apt_packages if p.strip()})
    if not clean:
        return ActionResult(True, 0, "No APT packages require simulation (local project items only).")
    apt_cmd = ["/usr/bin/apt-get", "-s", "install", "--no-remove", *clean]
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
    if "the following packages will be removed:" in output.lower():
        return ActionResult(
            False,
            1,
            "Blocked: APT proposed removing existing packages (--no-remove).",
            output=output,
        )
    if proc.returncode == 0:
        return ActionResult(True, 0, f"Dry-run succeeded for {len(clean)} APT package(s).", output=output)
    return ActionResult(False, proc.returncode, f"Simulation exited with code {proc.returncode}.", output=output)


def _run_privileged_command(
    base_cmd: List[str],
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> int:
    """Execute `base_cmd` with elevated privileges via sudo -S or pkexec."""
    cmd = _build_privileged_cmd(base_cmd, use_pkexec=use_pkexec, admin_password=admin_password)
    stdin_payload = f"{admin_password}\n" if admin_password is not None and os.geteuid() != 0 else None
    return _run_streaming_command(cmd, on_log=on_log, stdin_text=stdin_payload)


def _run_flatpak_updates(
    flatpak_items: List[object],
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> Optional[ActionResult]:
    """Update user and/or system Flatpak apps/runtimes. Returns None on full success."""
    log = on_log or (lambda _m: None)
    user_refs = sorted(
        {
            getattr(i, "flatpak_ref", "") or getattr(i, "name", "")
            for i in flatpak_items
            if getattr(i, "flatpak_scope", "user") == "user"
        }
    )
    sys_refs = sorted(
        {
            getattr(i, "flatpak_ref", "") or getattr(i, "name", "")
            for i in flatpak_items
            if getattr(i, "flatpak_scope", "") == "system"
        }
    )
    user_refs = [r for r in user_refs if r]
    sys_refs = [r for r in sys_refs if r]

    if user_refs:
        log(f"[Flatpak] Updating {len(user_refs)} user Flatpak item(s) (no admin password needed)...")
        rc = _run_streaming_command(
            ["flatpak", "update", "-y", "--noninteractive", "--user", *user_refs],
            on_log=log,
        )
        if rc != 0:
            return ActionResult(False, rc, f"User Flatpak update failed (exit {rc}).")

    if sys_refs:
        log(f"[Flatpak] Updating {len(sys_refs)} system Flatpak item(s)...")
        rc = _run_privileged_command(
            ["flatpak", "update", "-y", "--noninteractive", "--system", *sys_refs],
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if rc in (126, 127):
            return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
        if rc != 0:
            return ActionResult(False, rc, f"System Flatpak update failed (exit {rc}).")
    return None


def _has_flatpak_apps(scope_flag: str) -> bool:
    """Return True if at least one Flatpak app/runtime is installed in the given scope."""
    if shutil.which("flatpak") is None:
        return False
    try:
        proc = subprocess.run(
            ["flatpak", "list", scope_flag, "--columns=application"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return False
        lines = [
            ln.strip()
            for ln in proc.stdout.splitlines()
            if ln.strip() and ln.strip() != "Application ID"
        ]
        return bool(lines)
    except (OSError, subprocess.SubprocessError):
        return False


def _run_all_flatpak_updates(
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> Optional[ActionResult]:
    """Upgrade all user and system Flatpak apps/runtimes when Flatpak is installed."""
    if shutil.which("flatpak") is None:
        return None
    log = on_log or (lambda _m: None)

    if _has_flatpak_apps("--user"):
        log("[Flatpak] Updating all user Flatpak apps & runtimes (no admin password needed)...")
        rc = _run_streaming_command(
            ["flatpak", "update", "-y", "--noninteractive", "--user"],
            on_log=log,
        )
        if rc != 0:
            return ActionResult(False, rc, f"User Flatpak update failed (exit {rc}).")

    if _has_flatpak_apps("--system"):
        log("[Flatpak] Updating all system Flatpak apps & runtimes...")
        rc = _run_privileged_command(
            ["flatpak", "update", "-y", "--noninteractive", "--system"],
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if rc in (126, 127):
            return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
        if rc != 0:
            return ActionResult(False, rc, f"System Flatpak update failed (exit {rc}).")
    return None


def _run_snap_updates(
    snap_items: Optional[List[object]] = None,
    upgrade_all: bool = False,
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> Optional[ActionResult]:
    """Upgrade selected or all Snap packages when `snap` is installed."""
    if shutil.which("snap") is None:
        return None
    log = on_log or (lambda _m: None)
    names = sorted({getattr(i, "name", "").strip() for i in (snap_items or []) if getattr(i, "name", "").strip()})
    if not upgrade_all and not names:
        return None

    cmd = ["snap", "refresh"] if upgrade_all else ["snap", "refresh", *names]
    log(f"[Snap] Running {' '.join(cmd)}...")
    rc = _run_privileged_command(
        cmd,
        use_pkexec=use_pkexec,
        admin_password=admin_password,
        on_log=log,
    )
    if rc in (126, 127):
        return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
    if rc != 0:
        return ActionResult(False, rc, f"Snap update failed (exit {rc}).")
    return None


def _run_fwupd_updates(
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> Optional[ActionResult]:
    """Install available device firmware updates via `fwupdmgr`."""
    if shutil.which("fwupdmgr") is None:
        return None
    log = on_log or (lambda _m: None)
    log("[Firmware] Updating device firmware via fwupdmgr...")
    rc = _run_privileged_command(
        ["fwupdmgr", "update", "-y", "--no-reboot-check"],
        use_pkexec=use_pkexec,
        admin_password=admin_password,
        on_log=log,
    )
    if rc in (0, 2):
        if rc == 2:
            log("[Firmware] No firmware updates available.")
        return None
    if rc in (126, 127):
        return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
    return ActionResult(False, rc, f"Firmware update failed (exit {rc}).")


def upgrade_dependencies(
    apt_packages: List[str],
    local_items: Optional[List[object]] = None,
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
    flatpak_items: Optional[List[object]] = None,
    snap_items: Optional[List[object]] = None,
    fwupd_items: Optional[List[object]] = None,
) -> ActionResult:
    """Install/upgrade selected APT, Flatpak, Snap, Firmware, and local project dependencies."""
    log = on_log or (lambda _m: None)
    clean_apt = sorted({p.strip() for p in apt_packages if p.strip()})
    locals_list = list(local_items or [])
    fp_list = list(flatpak_items or [])
    snap_list = list(snap_items or [])
    fw_list = list(fwupd_items or [])

    if not clean_apt and not locals_list and not fp_list and not snap_list and not fw_list:
        return ActionResult(False, 1, "No dependencies or updates selected.")

    # 1. Local project updates require no admin password
    for item in locals_list:
        eco = getattr(item, "ecosystem", "")
        name = getattr(item, "name", "")
        proj_dir = getattr(item, "project_dir", None)
        if not name or proj_dir is None:
            continue
        proj_path = Path(proj_dir)
        if eco == "npm":
            cmd = ["npm", "update", name]
        elif eco == "cargo":
            cmd = ["cargo", "update", "-p", name]
        elif eco == "pip":
            pip_bin = None
            for cand in (proj_path / ".venv" / "bin" / "pip", proj_path / "venv" / "bin" / "pip"):
                if cand.is_file():
                    pip_bin = str(cand)
                    break
            if not pip_bin:
                log(f"[Local Skip] No virtualenv pip in {proj_path} for {name}")
                continue
            cmd = [pip_bin, "install", "--upgrade", name]
        else:
            continue

        log(f"[Local] Updating {name} in {proj_path} (no admin password needed)...")
        proc = subprocess.Popen(
            cmd,
            cwd=str(proj_path),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\r\n")
            if line:
                log(line)
        proc.stdout.close()
        rc = proc.wait()
        if rc != 0:
            msg = f"Local {eco} update failed for {name} (exit {rc})."
            log(f"[Error] {msg}")
            return ActionResult(False, rc, msg)

    # 2. APT installs/upgrades require admin privileges
    if clean_apt:
        apt_cmd = ["/usr/bin/apt-get", "install", "-y", "--no-remove", *clean_apt]
        rc = _run_privileged_command(
            apt_cmd,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if rc in (126, 127):
            return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
        if rc != 0:
            msg = f"APT exited with code {rc}. Check the Install Log for details."
            log(f"[Error] {msg}")
            return ActionResult(False, rc, msg)

    # 3. Flatpak updates (user without admin, system with admin)
    if fp_list:
        fp_err = _run_flatpak_updates(
            fp_list,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if fp_err is not None:
            return fp_err

    # 4. Snap updates
    if snap_list:
        snap_err = _run_snap_updates(
            snap_items=snap_list,
            upgrade_all=False,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if snap_err is not None:
            return snap_err

    # 5. Firmware updates
    if fw_list:
        fw_err = _run_fwupd_updates(
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if fw_err is not None:
            return fw_err

    total = len(clean_apt) + len(locals_list) + len(fp_list) + len(snap_list) + len(fw_list)
    msg = f"Successfully processed {total} update/dependency item(s)."
    log(f"[Done] {msg}")
    return ActionResult(True, 0, msg)


def autoremove_apt_packages(
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> ActionResult:
    """Remove unused auto-installed dependencies & old kernels via `apt-get autoremove -y`."""
    log = on_log or (lambda _m: None)
    rc = _run_privileged_command(
        ["/usr/bin/apt-get", "autoremove", "-y"],
        use_pkexec=use_pkexec,
        admin_password=admin_password,
        on_log=log,
    )
    if rc == 0:
        msg = "Unused packages cleaned up (apt-get autoremove)."
        log(f"[Done] {msg}")
        return ActionResult(True, 0, msg)
    if rc in (126, 127):
        return ActionResult(False, rc, "Authentication cancelled or pkexec unavailable.")
    return ActionResult(False, rc, f"apt-get autoremove exited with code {rc}.")


def run_all_in_one_upgrade(
    deb_paths: List[Path],
    apt_packages: List[str],
    flatpak_items: Optional[List[object]] = None,
    local_items: Optional[List[object]] = None,
    run_autoremove: bool = False,
    use_pkexec: bool = True,
    admin_password: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
    *,
    refresh_sources: bool = False,
    cfg: Optional[AppConfig] = None,
    upgrade_system_apt_all: bool = False,
    full_upgrade: bool = False,
    missing_apt_packages: Optional[List[str]] = None,
    upgrade_all_flatpaks: bool = False,
    snap_items: Optional[List[object]] = None,
    upgrade_all_snaps: bool = False,
    fwupd_items: Optional[List[object]] = None,
    upgrade_firmware: bool = False,
) -> ActionResult:
    """Run unified All-in-One Upgrade across system software (APT, Flatpak, Snap, Firmware) and local .deb projects."""
    log = on_log or (lambda _m: None)
    fp_list = list(flatpak_items or [])
    locals_list = list(local_items or [])
    snap_list = list(snap_items or [])
    fw_list = list(fwupd_items or [])
    clean_apt = sorted({p.strip() for p in apt_packages if p.strip()})
    clean_missing_apt = sorted({p.strip() for p in (missing_apt_packages or []) if p.strip()})
    effective_debs = list(deb_paths)

    nothing_selected = (
        not effective_debs
        and not clean_apt
        and not clean_missing_apt
        and not fp_list
        and not locals_list
        and not snap_list
        and not fw_list
        and not run_autoremove
        and not refresh_sources
        and not upgrade_system_apt_all
        and not upgrade_all_flatpaks
        and not upgrade_all_snaps
        and not upgrade_firmware
    )
    if nothing_selected:
        return ActionResult(True, 0, "Everything is already up to date.")

    if refresh_sources:
        log("\n[System Upgrade] Refreshing APT package lists and tracked .deb URLs...")
        ref_res = refresh_apt_cache(
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if not ref_res.success:
            return ref_res
        if cfg is not None and cfg.tracked_urls:
            url_res = refresh_tracked_urls(cfg, on_log=log)
            if url_res.downloaded:
                sr = scan_deb_packages(cfg)
                seen_paths = {str(p) for p in effective_debs}
                for rec_pkg in sr.recommended_packages:
                    if str(rec_pkg.path) not in seen_paths:
                        effective_debs.append(rec_pkg.path)
                        seen_paths.add(str(rec_pkg.path))

    if effective_debs:
        log(f"\n[All-in-One] Installing/updating {len(effective_debs)} local .deb package(s)...")
        deb_res = install_deb_packages(
            effective_debs,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if not deb_res.success:
            return deb_res

    if upgrade_system_apt_all:
        mode_desc = "full distribution upgrade (dist-upgrade)" if full_upgrade else "system upgrade (upgrade --with-new-pkgs)"
        log(f"\n[All-in-One] Running APT {mode_desc} for all system packages...")
        sys_res = upgrade_system_apt(
            full_upgrade=full_upgrade,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if not sys_res.success:
            return sys_res
        if clean_missing_apt or locals_list:
            dep_res = upgrade_dependencies(
                clean_missing_apt,
                local_items=locals_list,
                use_pkexec=use_pkexec,
                admin_password=admin_password,
                on_log=log,
            )
            if not dep_res.success:
                return dep_res
    elif clean_apt or locals_list or fp_list:
        log("\n[All-in-One] Upgrading selected APT, project dependencies, and Flatpaks...")
        dep_res = upgrade_dependencies(
            clean_apt,
            local_items=locals_list,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
            flatpak_items=fp_list,
        )
        if not dep_res.success:
            return dep_res

    if upgrade_all_flatpaks:
        fp_err = _run_all_flatpak_updates(
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if fp_err is not None:
            return fp_err
    elif fp_list and upgrade_system_apt_all:
        fp_err = _run_flatpak_updates(
            fp_list,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if fp_err is not None:
            return fp_err

    if upgrade_all_snaps or snap_list:
        snap_err = _run_snap_updates(
            snap_items=snap_list,
            upgrade_all=upgrade_all_snaps,
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if snap_err is not None:
            return snap_err

    if upgrade_firmware or fw_list:
        fw_err = _run_fwupd_updates(
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if fw_err is not None:
            return fw_err

    if run_autoremove:
        log("\n[All-in-One] Cleaning unused packages (autoremove)...")
        auto_res = autoremove_apt_packages(
            use_pkexec=use_pkexec,
            admin_password=admin_password,
            on_log=log,
        )
        if not auto_res.success:
            return auto_res

    if upgrade_system_apt_all:
        msg = "System & All-in-One Upgrade complete!"
    else:
        total = len(effective_debs) + len(clean_apt) + len(fp_list) + len(locals_list) + len(snap_list) + len(fw_list)
        msg = f"All-in-One Upgrade complete! Processed {total} item(s)."
    log(f"\n[Done] {msg}")
    return ActionResult(True, 0, msg)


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
    admin_password: Optional[str] = None,
) -> ActionResult:
    """Uninstall one or more packages via apt-get."""
    log = on_log or (lambda _m: None)
    clean_names = [n.strip() for n in package_names if n.strip()]
    if not clean_names:
        return ActionResult(False, 1, "No installed packages selected for removal.")

    apt_cmd = ["/usr/bin/apt-get", "remove", "-y", *clean_names]
    rc = _run_privileged_command(
        apt_cmd,
        use_pkexec=use_pkexec,
        admin_password=admin_password,
        on_log=log,
    )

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
