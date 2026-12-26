"""Encrypted offline SQLite storage engine for Clip Vault (Fernet + PBKDF2)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

DEFAULT_DATA_DIR = Path.home() / ".local/share/clip-vault"
PBKDF2_ITERATIONS = 390_000

SENSITIVE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{25,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*['\"]?[^\s'\"]{6,}"),
]


def is_sensitive_text(text: str) -> bool:
    if not text or len(text) > 50_000:
        return False
    return any(p.search(text) for p in SENSITIVE_PATTERNS)


def _derive_fernet_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _chmod_private(path: Path, is_dir: bool = False) -> None:
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError:
        pass


@dataclass
class ClipEntry:
    id: int
    kind: str  # "text" | "image"
    preview: str
    content: bytes  # utf-8 text or PNG bytes
    tags: str
    pinned: bool
    sensitive: bool
    created_at: float
    expires_at: Optional[float]

    @property
    def text(self) -> str:
        if self.kind != "text":
            return ""
        return self.content.decode("utf-8", errors="replace")


@dataclass
class Snippet:
    id: int
    title: str
    category: str
    trigger: str
    body: str
    updated_at: float


class VaultLockedError(RuntimeError):
    """Raised when attempting to read/write while password-locked."""


class ClipVaultStore:
    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.data_dir.mkdir(parents=True, exist_ok=True)
        _chmod_private(self.data_dir, is_dir=True)
        self.db_path = self.data_dir / "vault.db"
        self.key_path = self.data_dir / "vault.key"
        self._fernet: Optional[Fernet] = None

        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        _chmod_private(self.db_path)
        self._init_schema()
        self._init_default_key_if_needed()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                digest TEXT NOT NULL UNIQUE,
                preview_enc BLOB NOT NULL,
                content_enc BLOB NOT NULL,
                tags TEXT NOT NULL DEFAULT '',
                pinned INTEGER NOT NULL DEFAULT 0,
                sensitive INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                expires_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_clips_created ON clips(created_at DESC);
            CREATE TABLE IF NOT EXISTS snippets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'General',
                trigger TEXT NOT NULL DEFAULT '',
                body_enc BLOB NOT NULL,
                updated_at REAL NOT NULL
            );
            """
        )
        self.conn.commit()

    def _get_meta(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()

    def _del_meta(self, key: str) -> None:
        self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
        self.conn.commit()

    @property
    def is_password_protected(self) -> bool:
        return bool(self._get_meta("pw_salt"))

    @property
    def is_unlocked(self) -> bool:
        return self._fernet is not None

    def get_setting(self, key: str, default: str) -> str:
        return self._get_meta(f"cfg:{key}", default)

    def set_setting(self, key: str, value: str) -> None:
        self._set_meta(f"cfg:{key}", value)

    def _init_default_key_if_needed(self) -> None:
        if self.is_password_protected:
            self._fernet = None
            return
        if not self.key_path.exists():
            raw_key = Fernet.generate_key()
            self.key_path.write_bytes(raw_key)
            _chmod_private(self.key_path)
        self._fernet = Fernet(self.key_path.read_bytes().strip())

    def unlock(self, password: str) -> bool:
        salt_b64 = self._get_meta("pw_salt")
        check_tok = self._get_meta("pw_check")
        if not salt_b64:
            self._init_default_key_if_needed()
            return True
        salt = base64.b64decode(salt_b64)
        candidate = Fernet(_derive_fernet_key(password, salt))
        try:
            if candidate.decrypt(check_tok.encode("ascii")) == b"clip-vault-ok":
                self._fernet = candidate
                return True
        except InvalidToken:
            return False
        return False

    def lock(self) -> None:
        if self.is_password_protected:
            self._fernet = None

    def _reencrypt_all(self, old_f: Fernet, new_f: Fernet) -> None:
        cur = self.conn.cursor()
        for row in cur.execute("SELECT id, preview_enc, content_enc FROM clips").fetchall():
            p = old_f.decrypt(row["preview_enc"])
            c = old_f.decrypt(row["content_enc"])
            cur.execute(
                "UPDATE clips SET preview_enc=?, content_enc=? WHERE id=?",
                (new_f.encrypt(p), new_f.encrypt(c), row["id"]),
            )
        for row in cur.execute("SELECT id, body_enc FROM snippets").fetchall():
            b = old_f.decrypt(row["body_enc"])
            cur.execute("UPDATE snippets SET body_enc=? WHERE id=?", (new_f.encrypt(b), row["id"]))
        self.conn.commit()

    def set_master_password(self, new_password: str) -> None:
        if self._fernet is None:
            raise VaultLockedError("Unlock the vault before changing password.")
        old_f = self._fernet
        if not new_password:
            # Revert to local 0600 keyfile
            raw_key = Fernet.generate_key()
            self.key_path.write_bytes(raw_key)
            _chmod_private(self.key_path)
            new_f = Fernet(raw_key)
            self._reencrypt_all(old_f, new_f)
            self._del_meta("pw_salt")
            self._del_meta("pw_check")
            self._fernet = new_f
            return

        salt = os.urandom(16)
        new_f = Fernet(_derive_fernet_key(new_password, salt))
        self._reencrypt_all(old_f, new_f)
        self._set_meta("pw_salt", base64.b64encode(salt).decode("ascii"))
        self._set_meta("pw_check", new_f.encrypt(b"clip-vault-ok").decode("ascii"))
        if self.key_path.exists():
            self.key_path.unlink()
        self._fernet = new_f

    def _require_fernet(self) -> Fernet:
        if self._fernet is None:
            raise VaultLockedError("Vault is locked. Enter your master password to unlock.")
        return self._fernet

    def _make_preview(self, kind: str, content: bytes) -> str:
        if kind == "image":
            return f"[Image PNG · {len(content) // 1024 or 1} KB]"
        text = content.decode("utf-8", errors="replace").strip().replace("\r\n", "\n")
        one_line = " ".join(text.split())
        return one_line[:140] + ("…" if len(one_line) > 140 else "")

    def add_clip(
        self,
        kind: str,
        content: bytes,
        *,
        tags: str = "",
        pinned: bool = False,
        ttl_seconds: Optional[int] = None,
    ) -> int:
        f = self._require_fernet()
        if not content:
            return -1
        now = time.time()
        digest = hashlib.sha256(kind.encode("ascii") + b":" + content).hexdigest()
        sensitive = False
        if kind == "text":
            sensitive = is_sensitive_text(content.decode("utf-8", errors="replace"))
        if sensitive and ttl_seconds is None:
            mins = int(self.get_setting("sensitive_ttl_min", "15") or 15)
            if mins > 0:
                ttl_seconds = mins * 60
        expires_at = (now + ttl_seconds) if (ttl_seconds and not pinned) else None

        existing = self.conn.execute("SELECT id, pinned FROM clips WHERE digest = ?", (digest,)).fetchone()
        if existing:
            self.conn.execute(
                "UPDATE clips SET created_at = ?, expires_at = CASE WHEN pinned=1 THEN NULL ELSE ? END WHERE id = ?",
                (now, expires_at, existing["id"]),
            )
            self.conn.commit()
            return int(existing["id"])

        preview_text = self._make_preview(kind, content)
        if sensitive and kind == "text":
            preview_text = "[Sensitive secret detected — auto-expires]"
        cur = self.conn.execute(
            """
            INSERT INTO clips(kind, digest, preview_enc, content_enc, tags, pinned, sensitive, created_at, expires_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                kind,
                digest,
                f.encrypt(preview_text.encode("utf-8")),
                f.encrypt(content),
                tags.strip(),
                1 if pinned else 0,
                1 if sensitive else 0,
                now,
                expires_at,
            ),
        )
        self.conn.commit()
        self.prune_expired_and_overflow()
        return int(cur.lastrowid)

    def add_text(self, text: str, **kwargs) -> int:
        return self.add_clip("text", text.encode("utf-8"), **kwargs)

    def list_clips(
        self,
        *,
        filter_mode: str = "all",  # "all" | "pinned" | "sensitive" | "images"
        search: str = "",
        limit: int = 200,
    ) -> list[ClipEntry]:
        f = self._require_fernet()
        self.prune_expired_and_overflow()
        where = []
        if filter_mode == "pinned":
            where.append("pinned = 1")
        elif filter_mode == "sensitive":
            where.append("sensitive = 1")
        elif filter_mode == "images":
            where.append("kind = 'image'")
        sql = "SELECT * FROM clips"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY pinned DESC, created_at DESC LIMIT ?"
        rows = self.conn.execute(sql, (limit,)).fetchall()
        needle = search.strip().lower()
        entries: list[ClipEntry] = []
        for r in rows:
            try:
                preview = f.decrypt(r["preview_enc"]).decode("utf-8", errors="replace")
                content = f.decrypt(r["content_enc"])
            except InvalidToken:
                continue
            entry = ClipEntry(
                id=int(r["id"]),
                kind=r["kind"],
                preview=preview,
                content=content,
                tags=r["tags"],
                pinned=bool(r["pinned"]),
                sensitive=bool(r["sensitive"]),
                created_at=float(r["created_at"]),
                expires_at=float(r["expires_at"]) if r["expires_at"] is not None else None,
            )
            if needle:
                hay = f"{entry.preview} {entry.tags} {entry.text}".lower()
                if needle not in hay:
                    continue
            entries.append(entry)
        return entries

    def set_pinned(self, clip_id: int, pinned: bool) -> None:
        self.conn.execute(
            "UPDATE clips SET pinned = ?, expires_at = CASE WHEN ?=1 THEN NULL ELSE expires_at END WHERE id = ?",
            (1 if pinned else 0, 1 if pinned else 0, clip_id),
        )
        self.conn.commit()

    def set_tags(self, clip_id: int, tags: str) -> None:
        self.conn.execute("UPDATE clips SET tags = ? WHERE id = ?", (tags.strip(), clip_id))
        self.conn.commit()

    def delete_clip(self, clip_id: int) -> None:
        self.conn.execute("DELETE FROM clips WHERE id = ?", (clip_id,))
        self.conn.commit()

    def clear_unpinned(self) -> int:
        cur = self.conn.execute("DELETE FROM clips WHERE pinned = 0")
        self.conn.commit()
        return cur.rowcount

    def prune_expired_and_overflow(self) -> int:
        now = time.time()
        removed = self.conn.execute(
            "DELETE FROM clips WHERE pinned = 0 AND expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        ).rowcount
        max_items = int(self.get_setting("max_history", "300") or 300)
        if max_items > 0:
            rows = self.conn.execute(
                "SELECT id FROM clips WHERE pinned = 0 ORDER BY created_at DESC LIMIT -1 OFFSET ?",
                (max_items,),
            ).fetchall()
            if rows:
                ids = [(r["id"],) for r in rows]
                self.conn.executemany("DELETE FROM clips WHERE id = ?", ids)
                removed += len(ids)
        self.conn.commit()
        return removed

    # Snippets
    def save_snippet(
        self, title: str, body: str, *, category: str = "General", trigger: str = "", snippet_id: Optional[int] = None
    ) -> int:
        f = self._require_fernet()
        now = time.time()
        body_enc = f.encrypt(body.encode("utf-8"))
        if snippet_id is not None:
            self.conn.execute(
                "UPDATE snippets SET title=?, category=?, trigger=?, body_enc=?, updated_at=? WHERE id=?",
                (title.strip(), category.strip() or "General", trigger.strip(), body_enc, now, snippet_id),
            )
            self.conn.commit()
            return snippet_id
        cur = self.conn.execute(
            "INSERT INTO snippets(title, category, trigger, body_enc, updated_at) VALUES(?, ?, ?, ?, ?)",
            (title.strip(), category.strip() or "General", trigger.strip(), body_enc, now),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def list_snippets(self, search: str = "") -> list[Snippet]:
        f = self._require_fernet()
        rows = self.conn.execute("SELECT * FROM snippets ORDER BY category, title").fetchall()
        needle = search.strip().lower()
        out: list[Snippet] = []
        for r in rows:
            try:
                body = f.decrypt(r["body_enc"]).decode("utf-8", errors="replace")
            except InvalidToken:
                continue
            s = Snippet(
                id=int(r["id"]),
                title=r["title"],
                category=r["category"],
                trigger=r["trigger"],
                body=body,
                updated_at=float(r["updated_at"]),
            )
            if needle and needle not in f"{s.title} {s.category} {s.trigger} {s.body}".lower():
                continue
            out.append(s)
        return out

    def delete_snippet(self, snippet_id: int) -> None:
        self.conn.execute("DELETE FROM snippets WHERE id = ?", (snippet_id,))
        self.conn.commit()

    def stats(self) -> dict[str, object]:
        total = self.conn.execute("SELECT COUNT(*) FROM clips").fetchone()[0]
        pinned = self.conn.execute("SELECT COUNT(*) FROM clips WHERE pinned = 1").fetchone()[0]
        sensitive = self.conn.execute("SELECT COUNT(*) FROM clips WHERE sensitive = 1").fetchone()[0]
        images = self.conn.execute("SELECT COUNT(*) FROM clips WHERE kind = 'image'").fetchone()[0]
        snippets = self.conn.execute("SELECT COUNT(*) FROM snippets").fetchone()[0]
        size_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
        return {
            "total_clips": total,
            "pinned": pinned,
            "sensitive": sensitive,
            "images": images,
            "snippets": snippets,
            "db_size_bytes": size_bytes,
            "password_protected": self.is_password_protected,
        }

    def close(self) -> None:
        self.conn.close()
