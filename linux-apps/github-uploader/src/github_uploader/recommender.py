"""Smart repository and setup recommendation engine for local project folders."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re

from .config import redact_secrets
from .github_api import sanitize_repo_name

LARGE_FILE_BYTES = 50 * 1024 * 1024
SENSITIVE_FILENAMES = {".env", ".env.local", "credentials.json", "secrets.json", "id_rsa", "id_ed25519"}
SAFE_ENV_TEMPLATE_FILENAMES = {".env.example", ".env.sample", ".env.template", ".env.dist"}
ENV_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")
ENV_GUIDE_FILENAME = "ENV_SETUP.md"
ENV_GUIDE_MARKER = "<!-- generated-by: github-uploader -->"
IGNORED_SCAN_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", "build", ".pytest_cache"}

_ENV_ASSIGN_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=.*$")
_ENV_COMMENT_ASSIGN_RE = re.compile(r"^#\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=.*$")


@dataclass
class EnvFileEntry:
    """Metadata and sanitized template extracted from an excluded .env file."""

    source_path: Path
    repo_rel_path: Path
    variables: list[str] = field(default_factory=list)
    template_lines: list[str] = field(default_factory=list)
    example_rel_path: Path | None = None
    is_symlink: bool = False


def is_env_secret_file(filename: str) -> bool:
    """Return True if filename is a local .env secret/config file that must be excluded."""
    lower = filename.lower()
    if lower in SAFE_ENV_TEMPLATE_FILENAMES:
        return False
    if lower == ".env":
        return True
    if lower.startswith(".env."):
        return not lower.endswith(ENV_TEMPLATE_SUFFIXES)
    if lower.endswith(".env"):
        return not any(lower.endswith(f"{sfx}.env") for sfx in ENV_TEMPLATE_SUFFIXES)
    return False


def parse_env_template(env_path: Path) -> tuple[list[str], list[str]]:
    """Extract variable names and safe comment/template lines from a .env file without values."""
    try:
        raw_lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return [], []

    variables: list[str] = []
    seen_vars: set[str] = set()
    template_lines: list[str] = []

    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped:
            if template_lines and template_lines[-1] != "":
                template_lines.append("")
            continue
        if stripped.startswith("#"):
            comment_assign = _ENV_COMMENT_ASSIGN_RE.match(stripped)
            if comment_assign:
                template_lines.append(f"# {comment_assign.group(1)}=")
            else:
                template_lines.append(redact_secrets(stripped))
            continue
        assign = _ENV_ASSIGN_RE.match(stripped)
        if assign:
            key = assign.group(1)
            if key not in seen_vars:
                seen_vars.add(key)
                variables.append(key)
            template_lines.append(f"{key}=")

    while template_lines and template_lines[-1] == "":
        template_lines.pop()
    return variables, template_lines


def collect_env_entries(
    folders: list[Path],
    *,
    target_names: list[str] | None = None,
) -> list[EnvFileEntry]:
    """Discover excluded .env files under folders and extract sanitized variable templates."""
    entries: list[EnvFileEntry] = []
    if target_names is not None and len(target_names) != len(folders):
        raise ValueError("target_names length must match folders length")

    def _ignore_walk_error(_err: OSError) -> None:
        return None

    for idx, folder in enumerate(folders):
        resolved = folder.expanduser().resolve()
        if not resolved.is_dir():
            continue
        prefix = Path(target_names[idx]) if target_names is not None else None

        for root, dirs, files in os.walk(
            resolved,
            topdown=True,
            followlinks=False,
            onerror=_ignore_walk_error,
        ):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_SCAN_DIRS)
            root_path = Path(root)
            for fname in sorted(files):
                if not is_env_secret_file(fname):
                    continue
                item = root_path / fname
                if not (item.is_file() or item.is_symlink()):
                    continue

                rel = item.relative_to(resolved)
                repo_rel = (prefix / rel) if prefix is not None else rel

                example_rel: Path | None = None
                for candidate in (".env.example", ".env.sample", ".env.template", ".env.dist"):
                    candidate_path = root_path / candidate
                    if candidate_path.is_file():
                        ex_rel = candidate_path.relative_to(resolved)
                        example_rel = (prefix / ex_rel) if prefix is not None else ex_rel
                        break

                variables, template_lines = parse_env_template(item)
                if not variables and example_rel is not None:
                    ex_vars, ex_lines = parse_env_template(root_path / example_rel.name)
                    if ex_vars:
                        variables = ex_vars
                        template_lines = ex_lines

                entries.append(
                    EnvFileEntry(
                        source_path=item,
                        repo_rel_path=repo_rel,
                        variables=variables,
                        template_lines=template_lines,
                        example_rel_path=example_rel,
                        is_symlink=item.is_symlink(),
                    )
                )

    entries.sort(key=lambda e: e.repo_rel_path.as_posix().lower())
    return entries


def build_env_guide_markdown(entries: list[EnvFileEntry], *, repo_name: str = "") -> str:
    """Build ENV_SETUP.md explaining excluded .env files and how to recreate them locally."""
    title = f"# Environment Setup (`.env`) — {repo_name}" if repo_name.strip() else "# Environment Setup (`.env`)"
    lines = [
        ENV_GUIDE_MARKER,
        title,
        "",
        "Local `.env` file(s) were automatically excluded and ignored during upload so API keys, credentials, and local settings are never committed or pushed to GitHub.",
        "",
        "## What to Do",
        "",
        "1. **Create the `.env` file(s)** at the path(s) listed below in your local copy of this repository.",
        "   - If an example file (such as `.env.example`) exists in the same folder, copy it first (for example: `cp .env.example .env`).",
        "   - Otherwise, create a new `.env` file using the template block below.",
        "2. **Fill in your own values / API keys** for the variables your setup requires.",
        "3. **Keep `.env` untracked**: `.gitignore` is configured to ignore `.env` files so local secrets stay out of git commits.",
        "",
        "## Excluded Environment Files",
        "",
    ]

    for entry in entries:
        rel_posix = entry.repo_rel_path.as_posix()
        lines.append(f"### `{rel_posix}`")
        lines.append("")
        lines.append(f"- **Create at:** `{rel_posix}`")
        if entry.example_rel_path is not None:
            ex_posix = entry.example_rel_path.as_posix()
            lines.append(f"- **Example template:** `{ex_posix}` (`cp {ex_posix} {rel_posix}`)")
        if entry.is_symlink:
            lines.append("- **Note:** Locally configured as a symlink; create a regular file or symlink at this path.")
        if entry.variables:
            vars_inline = ", ".join(f"`{v}`" for v in entry.variables)
            lines.append(f"- **Variables ({len(entry.variables)}):** {vars_inline}")
        else:
            lines.append("- **Variables:** No `KEY=VALUE` entries detected (file may be empty or unreadable).")
        lines.append("")
        if entry.template_lines:
            lines.append("Template (values omitted for security):")
            lines.append("")
            lines.append("```env")
            lines.extend(entry.template_lines)
            lines.append("```")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


@dataclass
class FolderSummary:
    """Metadata discovered by inspecting a single project or collection folder."""

    path: Path
    name: str
    has_git: bool = False
    has_readme: bool = False
    has_deb_packaging: bool = False
    has_deb_files: bool = False
    languages: list[str] = field(default_factory=list)
    description: str = ""
    subprojects: list["FolderSummary"] = field(default_factory=list)
    nested_git_dirs: list[Path] = field(default_factory=list)
    large_files: list[tuple[Path, int]] = field(default_factory=list)
    sensitive_files: list[Path] = field(default_factory=list)
    file_count: int = 0
    total_bytes: int = 0


@dataclass
class RepoRecommendation:
    """Recommended GitHub repository settings and local initialization templates."""

    repo_name: str
    description: str
    private: bool
    branch: str
    gitignore_preset: str
    gitignore_content: str
    readme_content: str
    topics: list[str]
    is_collection: bool
    warnings: list[str] = field(default_factory=list)
    rationale: list[str] = field(default_factory=list)


def _extract_deb_description(folder: Path) -> str:
    control = folder / "packaging" / "DEBIAN" / "control"
    if not control.is_file():
        return ""
    try:
        for line in control.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("Description:"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return ""


def _extract_readme_summary(folder: Path) -> str:
    for candidate in ("README.md", "readme.md", "README.txt"):
        readme = folder / candidate
        if readme.is_file():
            try:
                lines = [
                    ln.strip()
                    for ln in readme.read_text(encoding="utf-8", errors="ignore").splitlines()
                ]
                for ln in lines:
                    if (
                        ln
                        and not ln.startswith("#")
                        and not ln.startswith("![")
                        and not ln.startswith("[![")
                        and not ln.startswith("<")
                        and not re.match(r"^version\s*:", ln, re.IGNORECASE)
                    ):
                        return ln[:240]
            except OSError:
                pass
    return ""


def _detect_languages(folder: Path) -> list[str]:
    langs: list[str] = []
    checks = [
        ("Python", ["*.py", "pyproject.toml", "requirements.txt"]),
        ("Debian", ["packaging/DEBIAN/control", "build-deb.sh"]),
        ("Node.js", ["package.json"]),
        ("Rust", ["Cargo.toml"]),
        ("Shell", ["*.sh"]),
    ]
    for label, globs in checks:
        for pattern in globs:
            try:
                if "/" in pattern:
                    if (folder / pattern).exists():
                        langs.append(label)
                        break
                elif any(folder.glob(pattern)) or (
                    (folder / "src").exists() and any((folder / "src").glob(pattern))
                ):
                    langs.append(label)
                    break
            except OSError:
                continue
    return langs


def inspect_folder(path: Path, *, scan_children: bool = True) -> FolderSummary:
    """Inspect a folder for project metadata, languages, subprojects, and potential hazards."""
    resolved = path.expanduser()
    summary = FolderSummary(
        path=resolved,
        name=resolved.name or str(resolved),
        has_git=(resolved / ".git").exists(),
        has_readme=(resolved / "README.md").is_file(),
        has_deb_packaging=(resolved / "packaging" / "DEBIAN" / "control").is_file(),
    )
    if not resolved.is_dir():
        return summary

    summary.languages = _detect_languages(resolved)
    summary.description = _extract_deb_description(resolved) or _extract_readme_summary(resolved)

    # Walk bounded depth/entries for stats, nested .git, large files, and .deb artifacts
    try:
        for entry in sorted(resolved.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir():
                if entry.name == ".git":
                    continue
                if scan_children and _looks_like_project(entry):
                    child = inspect_folder(entry, scan_children=False)
                    summary.subprojects.append(child)
                    if child.has_git:
                        summary.nested_git_dirs.append(entry / ".git")
    except OSError:
        pass

    # Walk with in-place directory pruning so huge trees (.git, node_modules, build, venv)
    # are skipped immediately instead of stalling the UI for tens of seconds.
    def _ignore_walk_error(_err: OSError) -> None:
        return None

    for root, dirs, files in os.walk(
        resolved,
        topdown=True,
        followlinks=False,
        onerror=_ignore_walk_error,
    ):
        root_path = Path(root)
        if root_path != resolved and ".git" in dirs:
            git_dir = root_path / ".git"
            if git_dir not in summary.nested_git_dirs:
                summary.nested_git_dirs.append(git_dir)
        dirs[:] = [d for d in dirs if d not in IGNORED_SCAN_DIRS]

        for fname in files:
            item = root_path / fname
            is_env = is_env_secret_file(fname)
            try:
                if not item.is_file():
                    if is_env and item.is_symlink() and item not in summary.sensitive_files:
                        summary.sensitive_files.append(item)
                    continue
                size = item.stat().st_size
            except OSError:
                continue
            summary.file_count += 1
            summary.total_bytes += size
            if item.suffix == ".deb":
                summary.has_deb_files = True
            if size >= LARGE_FILE_BYTES:
                summary.large_files.append((item, size))
            if fname in SENSITIVE_FILENAMES or is_env:
                summary.sensitive_files.append(item)

    return summary


def _looks_like_project(folder: Path) -> bool:
    if folder.name.startswith(".") or folder.name in IGNORED_SCAN_DIRS:
        return False
    markers = (
        "README.md",
        "build-deb.sh",
        "packaging",
        "src",
        "pyproject.toml",
        "package.json",
        "Cargo.toml",
        ".git",
    )
    return any((folder / m).exists() for m in markers) or any(folder.glob("*.py")) or any(folder.glob("*.sh"))


def build_gitignore(preset: str, *, include_deb_files: bool = False) -> str:
    """Return a clean .gitignore template for the chosen preset."""
    common = [
        "# OS & Editor",
        ".DS_Store",
        "Thumbs.db",
        "*~",
        "*.swp",
        ".vscode/",
        ".idea/",
        "",
        "# Secrets & Local Env",
        ".env",
        ".env.*",
        "!.env.example",
        "!.env.sample",
        "!.env.template",
        "*.env",
        "*.key",
        "*.pem",
    ]
    python_debian = [
        "",
        "# Python",
        "__pycache__/",
        "*.py[cod]",
        "*.egg-info/",
        ".pytest_cache/",
        ".mypy_cache/",
        ".venv/",
        "venv/",
        "",
        "# Debian / Build Artifacts",
        "build/",
        "*.buildinfo",
        "*.changes",
    ]
    if not include_deb_files:
        python_debian.extend(["dist/", "*.deb"])
    else:
        python_debian.append("# Keeping *.deb packages enabled by user setting")

    node = [
        "",
        "# Node.js",
        "node_modules/",
        "npm-debug.log*",
        "dist/",
        ".next/",
    ]
    rust = [
        "",
        "# Rust",
        "target/",
        "Cargo.lock",
    ]

    lines = list(common)
    if preset == "python-debian":
        lines.extend(python_debian)
    elif preset == "node":
        lines.extend(node)
    elif preset == "rust":
        lines.extend(rust)
    else:
        lines.extend(python_debian)
    return "\n".join(lines).rstrip() + "\n"


def build_readme(
    repo_name: str,
    description: str,
    summaries: list[FolderSummary],
    *,
    has_env_files: bool = False,
) -> str:
    """Generate a clean README.md matching the user's setup style plus project index."""
    lines = [f"# {repo_name}", ""]
    if description.strip():
        lines.extend([description.strip(), ""])

    items: list[FolderSummary] = []
    for s in summaries:
        if s.subprojects and len(summaries) == 1:
            items.extend(s.subprojects)
        else:
            items.append(s)

    if len(items) > 1:
        lines.extend(["## Included Projects", ""])
        for item in items:
            desc = f" — {item.description}" if item.description else ""
            lines.append(f"- **{item.name}**{desc}")
        lines.append("")
    elif len(items) == 1 and items[0].languages:
        lines.extend([f"**Stack:** {', '.join(items[0].languages)}", ""])

    if has_env_files:
        lines.extend([
            "## Environment Setup",
            "",
            f"Local `.env` files are excluded from this repository. See [{ENV_GUIDE_FILENAME}]({ENV_GUIDE_FILENAME}) for required environment variables and setup instructions.",
            "",
        ])

    return "\n".join(lines).rstrip() + "\n"


def recommend_repo_setup(
    selected_paths: list[Path],
    *,
    include_deb_files: bool = False,
) -> RepoRecommendation:
    """Analyze one or more folders and recommend GitHub repo name, visibility, and setup."""
    existing = [p.expanduser() for p in selected_paths if p.expanduser().exists()]
    if not existing:
        return RepoRecommendation(
            repo_name="Linux-Mint-Apps",
            description="Linux Mint / Debian applications and tools.",
            private=False,
            branch="main",
            gitignore_preset="python-debian",
            gitignore_content=build_gitignore("python-debian", include_deb_files=include_deb_files),
            readme_content="# Linux-Mint-Apps\n\nLinux Mint / Debian applications and tools.\n",
            topics=["linux-mint", "debian", "python"],
            is_collection=True,
            warnings=["No existing folders selected yet; showing default collection template."],
            rationale=["Defaulting to Linux-Mint-Apps collection layout."],
        )

    summaries = [inspect_folder(p) for p in existing]
    all_langs: set[str] = set()
    all_nested_git: list[Path] = []
    all_large: list[tuple[Path, int]] = []
    all_sensitive: list[Path] = []
    has_deb_apps = False
    subproject_names: list[str] = []

    for s in summaries:
        all_langs.update(s.languages)
        if s.has_deb_packaging or s.has_deb_files or "Debian" in s.languages:
            has_deb_apps = True
        for sub in s.subprojects:
            all_langs.update(sub.languages)
            if sub.has_deb_packaging or sub.has_deb_files or "Debian" in sub.languages:
                has_deb_apps = True
            subproject_names.append(sub.name)
        all_nested_git.extend(s.nested_git_dirs)
        all_large.extend(s.large_files)
        all_sensitive.extend(s.sensitive_files)

    is_collection = len(summaries) > 1 or (
        len(summaries) == 1 and len(summaries[0].subprojects) >= 2
    )

    rationale: list[str] = []
    if is_collection:
        if len(summaries) == 1 and summaries[0].name.lower() in ("projects", "apps", "linux-mint-apps"):
            repo_name = "Linux-Mint-Apps" if has_deb_apps else sanitize_repo_name(summaries[0].name)
        elif has_deb_apps:
            repo_name = "Linux-Mint-Apps"
        else:
            repo_name = sanitize_repo_name(f"{summaries[0].name}-collection")

        names = subproject_names if (len(summaries) == 1 and subproject_names) else [s.name for s in summaries]
        preview = ", ".join(names[:6]) + ("..." if len(names) > 6 else "")
        description = f"Collection of {len(names)} projects: {preview}"
        rationale.append(f"Detected {len(names)} projects; recommended a collection repository ({repo_name}).")
    else:
        single = summaries[0]
        repo_name = sanitize_repo_name(single.name)
        description = single.description or f"{single.name} project"
        rationale.append(f"Single project detected ({single.name}); repository name matched to folder.")

    if "Node.js" in all_langs and "Python" not in all_langs and not has_deb_apps:
        preset = "node"
    elif "Rust" in all_langs and "Python" not in all_langs and not has_deb_apps:
        preset = "rust"
    else:
        preset = "python-debian"
    rationale.append(f"Selected '{preset}' .gitignore preset based on detected stack ({', '.join(sorted(all_langs)) or 'General'}).")

    env_sensitive = [p for p in all_sensitive if is_env_secret_file(p.name)]
    other_sensitive = [p for p in all_sensitive if not is_env_secret_file(p.name)]
    private = bool(all_sensitive)
    warnings: list[str] = []
    if env_sensitive:
        names = ", ".join(p.name for p in env_sensitive[:4])
        warnings.append(
            f"Env file(s) detected ({names}); uploader will exclude/ignore them and generate {ENV_GUIDE_FILENAME}."
        )
    if other_sensitive:
        names = ", ".join(p.name for p in other_sensitive[:4])
        warnings.append(f"Sensitive file(s) detected ({names}). Recommended Private repo and .gitignore protection.")
    if all_sensitive:
        rationale.append("Recommended Private visibility because sensitive/env files were found.")
    else:
        rationale.append("Recommended Public visibility (no secret/env files detected).")

    if all_nested_git:
        warnings.append(
            f"Found {len(all_nested_git)} nested .git folder(s); uploader will skip nested .git metadata so files push cleanly."
        )
    if all_large:
        biggest = max(sz for _, sz in all_large) / (1024 * 1024)
        warnings.append(
            f"Found {len(all_large)} file(s) >= 50 MB (largest: {biggest:.1f} MB). GitHub rejects files > 100 MB."
        )

    topics: list[str] = []
    if has_deb_apps:
        topics.extend(["linux-mint", "debian", "ubuntu"])
    if "Python" in all_langs:
        topics.append("python")
    if "Node.js" in all_langs:
        topics.append("nodejs")
    if "Rust" in all_langs:
        topics.append("rust")
    if not topics:
        topics.append("linux")

    readme_content = build_readme(
        repo_name,
        description,
        summaries,
        has_env_files=bool(env_sensitive),
    )
    gitignore_content = build_gitignore(preset, include_deb_files=include_deb_files)

    return RepoRecommendation(
        repo_name=repo_name,
        description=description[:350],
        private=private,
        branch="main",
        gitignore_preset=preset,
        gitignore_content=gitignore_content,
        readme_content=readme_content,
        topics=topics,
        is_collection=is_collection,
        warnings=warnings,
        rationale=rationale,
    )
