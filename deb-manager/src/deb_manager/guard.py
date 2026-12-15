"""Generated Delete/Uninstall Guard password stored as a salted hash; plaintext hidden separately."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import string
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .config import CONFIG_DIR

GUARD_FILE = CONFIG_DIR / "delete_guard.json"
PROTECTED_PACKAGE_NAMES = frozenset({"deb-manager"})
_PBKDF2_ITERATIONS = 260_000
_ALPHABET = string.ascii_letters + string.digits + "@#%+=_-"


def generate_guard_password(length: int = 20) -> str:
    """Generate a high-entropy random password for guarding delete/uninstall actions."""
    n = max(int(length), 16)
    return "".join(secrets.choice(_ALPHABET) for _ in range(n))


def create_random_hidden_txt_path(base_home: Optional[Path] = None) -> Path:
    """Pick a randomized hidden folder path under the user's home directory for the .txt key."""
    home = Path(base_home) if base_home is not None else Path.home()
    roots = [
        home / ".local" / "share",
        home / ".cache",
        home / ".config",
        home / ".var",
    ]
    existing_roots = [r for r in roots if r.is_dir()] or [home]
    root = secrets.choice(existing_roots)
    dir1 = f".{secrets.token_hex(4)}"
    dir2 = f".{secrets.token_hex(4)}"
    fname = f"dm_{secrets.token_hex(5)}.txt"
    return root / dir1 / dir2 / fname


def _hash_password(password: str, salt_bytes: bytes, iterations: int = _PBKDF2_ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, iterations)


def is_guard_configured(guard_path: Path = GUARD_FILE) -> bool:
    """Return True if a Delete Guard password hash exists on disk."""
    if not guard_path.is_file():
        return False
    try:
        data = json.loads(guard_path.read_text(encoding="utf-8"))
        return bool(data.get("hash_hex") and data.get("salt_hex"))
    except (OSError, json.JSONDecodeError):
        return False


def initialize_guard(
    guard_path: Path = GUARD_FILE,
    base_home: Optional[Path] = None,
    password_override: Optional[str] = None,
) -> Path:
    """Generate a new guard password, save only its salted hash, and write plaintext to a hidden .txt."""
    password = password_override if password_override is not None else generate_guard_password()
    salt = secrets.token_bytes(16)
    digest = _hash_password(password, salt, _PBKDF2_ITERATIONS)

    guard_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "algorithm": "pbkdf2_sha256",
        "iterations": _PBKDF2_ITERATIONS,
        "salt_hex": salt.hex(),
        "hash_hex": digest.hex(),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    guard_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(guard_path, 0o600)
    except OSError:
        pass

    hidden_txt = create_random_hidden_txt_path(base_home=base_home)
    hidden_txt.parent.mkdir(parents=True, exist_ok=True)
    hidden_txt.write_text(
        "Deb Manager Delete Guard Password\n"
        "Use this password when intentionally uninstalling or deleting apps in Deb Manager:\n\n"
        f"{password}\n",
        encoding="utf-8",
    )
    try:
        os.chmod(hidden_txt.parent, 0o700)
        os.chmod(hidden_txt, 0o600)
    except OSError:
        pass
    return hidden_txt


def ensure_guard_initialized(
    guard_path: Path = GUARD_FILE,
    base_home: Optional[Path] = None,
) -> bool:
    """Ensure Delete Guard is initialized; returns True if newly created."""
    if is_guard_configured(guard_path):
        return False
    initialize_guard(guard_path=guard_path, base_home=base_home)
    return True


def verify_guard_password(candidate: str, guard_path: Path = GUARD_FILE) -> bool:
    """Verify candidate password against the stored salted PBKDF2-SHA256 hash."""
    if not candidate or not guard_path.is_file():
        return False
    try:
        data = json.loads(guard_path.read_text(encoding="utf-8"))
        salt = bytes.fromhex(str(data["salt_hex"]))
        expected = bytes.fromhex(str(data["hash_hex"]))
        iterations = int(data.get("iterations", _PBKDF2_ITERATIONS))
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return False
    actual = _hash_password(candidate, salt, iterations)
    return hmac.compare_digest(actual, expected)


def is_protected_package(package_name: str) -> bool:
    """Return True if the installed package is marked protected/essential and cannot be deleted."""
    clean = (package_name or "").strip()
    if not clean:
        return False
    if clean in PROTECTED_PACKAGE_NAMES:
        return True
    try:
        proc = subprocess.run(
            ["dpkg-query", "-W", "-f=${Essential}\t${Protected}\n", clean],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts = proc.stdout.strip().split("\t")
            return any(p.strip().lower() == "yes" for p in parts)
    except OSError:
        pass
    return False
