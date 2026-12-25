"""Pure-Python .env parsing, safe formatting, discovery, and atomic .gitignore helpers."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex
import tempfile

ENV_EXAMPLE_NAMES = (".env.example", ".env.sample", ".env.template", ".env.dist")
IGNORED_SCAN_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", "build", "dist", ".pytest_cache"}

_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ASSIGN_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def is_valid_key(name: str) -> bool:
    """Return True if name is a valid POSIX/env variable identifier."""
    return bool(_KEY_RE.match((name or "").strip()))


def mask_value(value: str, visible_tail: int = 4) -> str:
    """Return a masked representation of a secret value without exposing it."""
    if not value:
        return "(empty)"
    if len(value) <= visible_tail + 2:
        return "*" * len(value)
    return f"{'*' * min(len(value) - visible_tail, 12)}{value[-visible_tail:]}"


def redact_value(text: str, secret: str) -> str:
    """Replace occurrences of secret in text with a placeholder."""
    if secret and len(secret) >= 4:
        return text.replace(secret, "***REDACTED***")
    return text


def _unquote_env_value(raw: str) -> str:
    val = raw.strip()
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        inner = val[1:-1]
        return (
            inner.replace("\\n", "\n")
            .replace("\\r", "\r")
            .replace("\\t", "\t")
            .replace('\\"', '"')
            .replace("\\\\", "\\")
        )
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1]
    # Strip trailing inline comment starting with whitespace + #
    idx = val.find(" #")
    if idx != -1:
        val = val[:idx].rstrip()
    return val


def format_env_value(value: str) -> str:
    """Format a value safely for a .env file."""
    if value == "":
        return ""
    needs_quotes = any(ch in value for ch in (" ", "\t", "#", '"', "'", "\n", "\r", "=", "$"))
    if not needs_quotes:
        return value
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


@dataclass(frozen=True)
class ParsedEnvText:
    """Detailed result of parsing raw .env text."""

    values: dict[str, str]
    comment_lines: int
    ignored_lines: list[tuple[int, str]]


def parse_env_text_detailed(text: str) -> ParsedEnvText:
    """Parse .env text and report comment/ignored line metadata."""
    result: dict[str, str] = {}
    comment_lines = 0
    ignored_lines: list[tuple[int, str]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            comment_lines += 1
            continue
        match = _ASSIGN_RE.match(stripped)
        if not match:
            ignored_lines.append((line_no, stripped))
            continue
        key, raw_val = match.group(1), match.group(2)
        result[key] = _unquote_env_value(raw_val)
    return ParsedEnvText(
        values=result,
        comment_lines=comment_lines,
        ignored_lines=ignored_lines,
    )


def parse_env_text(text: str) -> dict[str, str]:
    """Parse .env text into an ordered dict of key -> value pairs."""
    return parse_env_text_detailed(text).values


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse a .env file from disk."""
    return parse_env_text(path.read_text(encoding="utf-8", errors="ignore"))


def render_env_text(values: dict[str, str], *, header: str = "") -> str:
    """Render key/value pairs as a .env file."""
    lines: list[str] = []
    if header:
        for line in header.splitlines():
            lines.append(f"# {line}" if line and not line.startswith("#") else line)
        lines.append("")
    for key, val in values.items():
        lines.append(f"{key}={format_env_value(val)}")
    return "\n".join(lines).rstrip() + "\n"


def render_env_example(values: dict[str, str], *, header: str = "") -> str:
    """Render keys with blank values safe for committing as .env.example."""
    blank = {k: "" for k in values}
    return render_env_text(blank, header=header or "Copy to .env and fill in values (or manage via env-manager).")


def render_shell_exports(values: dict[str, str]) -> str:
    """Render POSIX shell-safe export lines."""
    return "\n".join(f"export {key}={shlex.quote(val)}" for key, val in values.items()) + ("\n" if values else "")


def atomic_write_secret_file(path: Path, content: str, mode: int = 0o600) -> None:
    """Write content atomically with restrictive permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.chmod(tmp_name, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
        os.chmod(path, mode)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def ensure_gitignore_protects_env(project_dir: Path) -> bool:
    """Ensure <project_dir>/.gitignore ignores .env files. Returns True if updated."""
    gitignore = project_dir / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8", errors="ignore") if gitignore.exists() else ""
    rules = {
        line.strip()
        for line in existing.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    needed = [p for p in (".env", ".env.*", "!.env.example") if p not in rules]
    if not needed:
        return False
    block = "\n".join(["# Managed by Env Manager (never commit secrets)", *needed]) + "\n"
    if existing:
        sep = "" if existing.endswith("\n") else "\n"
        new_text = f"{existing}{sep}\n{block}"
    else:
        new_text = block
    gitignore.write_text(new_text, encoding="utf-8")
    return True


@dataclass(frozen=True)
class DiscoveredEnvFile:
    """A .env or template file discovered inside a projects folder."""

    path: Path
    project_dir: Path
    is_template: bool
    key_names: list[str]


def scan_env_files(root_dir: Path) -> list[DiscoveredEnvFile]:
    """Scan root_dir for .env and .env.example files without returning values."""
    resolved = root_dir.expanduser()
    if not resolved.is_dir():
        return []
    found: list[DiscoveredEnvFile] = []

    for cur_root, dirs, files in os.walk(resolved, topdown=True, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_SCAN_DIRS)
        root_path = Path(cur_root)
        for fname in sorted(files):
            lower = fname.lower()
            is_template = lower in ENV_EXAMPLE_NAMES
            is_env = lower == ".env" or (lower.startswith(".env.") and not is_template) or lower.endswith(".env")
            if not (is_template or is_env):
                continue
            item = root_path / fname
            try:
                keys = list(parse_env_file(item).keys())
            except OSError:
                keys = []
            found.append(
                DiscoveredEnvFile(
                    path=item,
                    project_dir=root_path,
                    is_template=is_template,
                    key_names=keys,
                )
            )
    return found
