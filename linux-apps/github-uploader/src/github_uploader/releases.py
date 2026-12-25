"""Automatic GitHub Release detection & .deb asset uploader for versioned projects."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Callable

from .github_api import GitHubApiError, GitHubClient, ReleaseInfo

LogCallback = Callable[[str], None]

_DEB_NAME_RE = re.compile(r"^(?P<pkg>[A-Za-z0-9.+_-]+)_(?P<version>[A-Za-z0-9.+:~-]+)_(?P<arch>[A-Za-z0-9-]+)\.deb$")
_SKIP_DIRS = {".git", "build", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache"}


@dataclass
class DiscoveredRelease:
    """A locally built package version found under a project's dist/ directory."""

    package: str
    version: str
    tag_name: str
    deb_files: list[Path] = field(default_factory=list)


@dataclass
class ReleaseSyncSummary:
    """Outcome summary from syncing local project versions to GitHub Releases."""

    created_releases: list[str] = field(default_factory=list)
    uploaded_assets: list[str] = field(default_factory=list)
    skipped_tags: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def format_summary(self) -> str:
        parts = [
            f"created={len(self.created_releases)}",
            f"uploaded={len(self.uploaded_assets)}",
            f"skipped={len(self.skipped_tags)}",
        ]
        if self.errors:
            parts.append(f"errors={len(self.errors)}")
        return "Releases sync: " + ", ".join(parts)


def parse_deb_filename(filename: str) -> tuple[str, str, str] | None:
    """Parse `<pkg>_<version>_<arch>.deb` into (pkg, version, arch), or None if unmatched."""
    match = _DEB_NAME_RE.match(Path(filename).name)
    if not match:
        return None
    return match.group("pkg"), match.group("version"), match.group("arch")


def discover_deb_releases(folders: list[Path]) -> list[DiscoveredRelease]:
    """Scan folders for built `dist/*.deb` artifacts grouped by `(package, version)`."""
    grouped: dict[tuple[str, str], DiscoveredRelease] = {}
    seen_files: set[Path] = set()

    for raw_folder in folders:
        root = Path(raw_folder).expanduser().resolve()
        if not root.is_dir():
            continue
        for cur_root, dirs, files in os.walk(root, topdown=True, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
            cur_path = Path(cur_root)
            if cur_path.name != "dist":
                continue
            for fname in sorted(files):
                if not fname.endswith(".deb"):
                    continue
                deb_path = (cur_path / fname).resolve()
                if deb_path in seen_files or not deb_path.is_file():
                    continue
                parsed = parse_deb_filename(fname)
                if not parsed:
                    continue
                pkg, version, _arch = parsed
                seen_files.add(deb_path)
                key = (pkg, version)
                if key not in grouped:
                    grouped[key] = DiscoveredRelease(
                        package=pkg,
                        version=version,
                        tag_name=f"{pkg}-v{version}",
                    )
                grouped[key].deb_files.append(deb_path)

    return [grouped[k] for k in sorted(grouped)]


def sync_new_version_releases(
    client: GitHubClient,
    owner: str,
    repo: str,
    folders: list[Path],
    *,
    target_branch: str = "main",
    dry_run: bool = False,
    log: LogCallback | None = None,
) -> ReleaseSyncSummary:
    """Create GitHub Releases and upload `.deb` assets for any new project versions."""
    emit = log or (lambda _m: None)
    summary = ReleaseSyncSummary()

    discovered = discover_deb_releases(folders)
    if not discovered:
        emit("No built dist/*.deb packages found to publish as releases.")
        return summary

    try:
        existing_list = client.list_releases(owner, repo, limit=200)
    except GitHubApiError as exc:
        summary.errors.append(f"Failed to list releases on {owner}/{repo}: {exc}")
        emit(f"ERROR: {summary.errors[-1]}")
        return summary

    existing: dict[str, ReleaseInfo] = {rel.tag_name: rel for rel in existing_list}

    for rel_item in discovered:
        rel = existing.get(rel_item.tag_name)
        missing_assets = [
            deb for deb in rel_item.deb_files if rel is None or deb.name not in rel.asset_names
        ]
        if rel is not None and not missing_assets:
            summary.skipped_tags.append(rel_item.tag_name)
            continue

        if dry_run:
            action = "create release + upload" if rel is None else "upload missing asset(s)"
            names = ", ".join(p.name for p in missing_assets)
            emit(f"[DRY RUN] Would {action} for {rel_item.tag_name}: {names}")
            if rel is None:
                summary.created_releases.append(rel_item.tag_name)
            summary.uploaded_assets.extend(p.name for p in missing_assets)
            continue

        if rel is None:
            asset_list_md = "\n".join(f"- `{p.name}`" for p in rel_item.deb_files)
            body = (
                f"Automated release for **{rel_item.package}** `v{rel_item.version}` "
                f"(uploaded by GitHub Uploader).\n\n"
                f"### Packages\n{asset_list_md}\n"
            )
            try:
                rel = client.create_release(
                    owner,
                    repo,
                    tag_name=rel_item.tag_name,
                    name=f"{rel_item.package} v{rel_item.version}",
                    body=body,
                    target_commitish=target_branch,
                )
                existing[rel.tag_name] = rel
                summary.created_releases.append(rel.tag_name)
                emit(f"Created release: {rel.tag_name} ({rel.html_url})")
            except GitHubApiError as exc:
                msg = f"Failed to create release {rel_item.tag_name}: {exc}"
                summary.errors.append(msg)
                emit(f"ERROR: {msg}")
                continue

        for deb in missing_assets:
            try:
                size_mb = deb.stat().st_size / (1024 * 1024)
                emit(f"Uploading {deb.name} ({size_mb:.2f} MB) -> {rel.tag_name}...")
                client.upload_release_asset(rel, deb)
                rel.asset_names.append(deb.name)
                summary.uploaded_assets.append(deb.name)
                emit(f"Uploaded asset: {deb.name}")
            except GitHubApiError as exc:
                msg = f"Failed to upload {deb.name} to {rel.tag_name}: {exc}"
                summary.errors.append(msg)
                emit(f"ERROR: {msg}")

    emit(summary.format_summary())
    return summary
