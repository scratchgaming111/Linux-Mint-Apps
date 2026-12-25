"""Centralized vault storage backed by libsecret keyring with 0600 JSON fallback."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
from typing import Any

from .env_io import (
    ParsedEnvText,
    atomic_write_secret_file,
    ensure_gitignore_protects_env,
    is_valid_key,
    parse_env_text_detailed,
    render_env_example,
    render_env_text,
)

KEYRING_SCHEMA_NAME = "com.envmanager.secret"
GLOBAL_SCOPE = "global"


def default_config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "env-manager"


def default_generated_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "env-manager" / "generated"


def slugify(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (name or "").strip().lower()).strip(".-")
    return cleaned or "default"


class KeyringVault:
    """Stores secret values in GNOME Keyring (libsecret) when available."""

    def __init__(self, enabled: bool = True) -> None:
        self._secret: Any = None
        self._schema: Any = None
        if enabled:
            try:
                import gi

                gi.require_version("Secret", "1")
                from gi.repository import Secret

                self._secret = Secret
                self._schema = Secret.Schema.new(
                    KEYRING_SCHEMA_NAME,
                    Secret.SchemaFlags.NONE,
                    {
                        "scope": Secret.SchemaAttributeType.STRING,
                        "key": Secret.SchemaAttributeType.STRING,
                    },
                )
            except Exception:
                self._secret = None
                self._schema = None

    @property
    def available(self) -> bool:
        return self._secret is not None and self._schema is not None

    def get(self, scope: str, key: str) -> str | None:
        if not self.available:
            return None
        try:
            return self._secret.password_lookup_sync(
                self._schema,
                {"scope": scope, "key": key},
                None,
            )
        except Exception:
            return None

    def set(self, scope: str, key: str, value: str) -> bool:
        if not self.available:
            return False
        try:
            return bool(
                self._secret.password_store_sync(
                    self._schema,
                    {"scope": scope, "key": key},
                    self._secret.COLLECTION_DEFAULT,
                    f"Env Manager: {scope}/{key}",
                    value,
                    None,
                )
            )
        except Exception:
            return False

    def delete(self, scope: str, key: str) -> bool:
        if not self.available:
            return False
        try:
            return bool(
                self._secret.password_clear_sync(
                    self._schema,
                    {"scope": scope, "key": key},
                    None,
                )
            )
        except Exception:
            return False


@dataclass
class KeyMeta:
    """Non-secret metadata describing a stored environment variable."""

    name: str
    provider: str = "auto"
    description: str = ""
    stored_in: str = "config"  # "keyring" | "config"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "KeyMeta":
        return cls(
            name=str(data.get("name", "")).strip(),
            provider=str(data.get("provider", "auto") or "auto"),
            description=str(data.get("description", "")),
            stored_in=str(data.get("stored_in", "config")),
        )


@dataclass
class ProjectProfile:
    """A named project profile linking a folder to selected global keys + overrides."""

    name: str
    project_dir: str = ""
    link_mode: str = "symlink"  # "symlink" | "write"
    include_all_globals: bool = False
    global_keys: list[str] = field(default_factory=list)
    override_keys: dict[str, KeyMeta] = field(default_factory=dict)
    auto_gitignore: bool = True

    @property
    def slug(self) -> str:
        return slugify(self.name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "project_dir": self.project_dir,
            "link_mode": self.link_mode if self.link_mode in ("symlink", "write") else "symlink",
            "include_all_globals": bool(self.include_all_globals),
            "global_keys": sorted(set(self.global_keys)),
            "override_keys": {k: asdict(v) for k, v in self.override_keys.items()},
            "auto_gitignore": bool(self.auto_gitignore),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectProfile":
        raw_ov = data.get("override_keys") or {}
        overrides = {
            str(k): KeyMeta.from_dict({**v, "name": str(k)})
            for k, v in raw_ov.items()
            if isinstance(v, dict)
        }
        mode = str(data.get("link_mode", "symlink"))
        return cls(
            name=str(data.get("name", "")).strip(),
            project_dir=str(data.get("project_dir", "")),
            link_mode=mode if mode in ("symlink", "write") else "symlink",
            include_all_globals=bool(data.get("include_all_globals", False)),
            global_keys=[str(k) for k in data.get("global_keys", []) if str(k).strip()],
            override_keys=overrides,
            auto_gitignore=bool(data.get("auto_gitignore", True)),
        )


@dataclass
class SyncResult:
    """Outcome of syncing a project profile to its .env target."""

    profile_name: str
    target_path: Path | None
    generated_path: Path
    mode: str
    key_count: int
    gitignore_updated: bool
    message: str


@dataclass(frozen=True)
class ImportPreviewRow:
    """Planned action for a single key parsed from .env text."""

    key: str
    value: str
    action: str  # "add" | "update" | "link-global" | "skip-exists" | "skip-blank"


@dataclass(frozen=True)
class ImportSummary:
    """Outcome summary for importing .env text into a vault scope."""

    added: list[str]
    updated: list[str]
    linked_globals: list[str]
    skipped: list[str]
    comment_lines: int
    ignored_lines: int

    @property
    def imported(self) -> list[str]:
        return [*self.added, *self.updated]


@dataclass(frozen=True)
class ImportPlan:
    """Dry-run plan produced before applying a bulk .env text import."""

    parsed: ParsedEnvText
    rows: list[ImportPreviewRow]


class EnvStore:
    """Manages global API keys, project profiles, secret persistence, and .env syncing."""

    def __init__(
        self,
        config_dir: Path | None = None,
        generated_dir: Path | None = None,
        allow_keyring: bool = True,
    ) -> None:
        self.config_dir = Path(config_dir) if config_dir else default_config_dir()
        self.generated_dir = Path(generated_dir) if generated_dir else default_generated_dir()
        self.meta_path = self.config_dir / "profiles.json"
        self.fallback_path = self.config_dir / "secrets.json"
        self.keyring = KeyringVault(enabled=allow_keyring)

        self.global_keys: dict[str, KeyMeta] = {}
        self.profiles: dict[str, ProjectProfile] = {}
        self._fallback_secrets: dict[str, dict[str, str]] = {}
        self.load()

    @property
    def storage_backend_label(self) -> str:
        return "System Keyring (libsecret) + 0600 fallback" if self.keyring.available else "Local encrypted-perm vault (0600 JSON)"

    def _ensure_secure_dir(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.config_dir, 0o700)
        except OSError:
            pass

    def load(self) -> None:
        self.global_keys = {}
        self.profiles = {}
        self._fallback_secrets = {}
        if self.meta_path.exists():
            try:
                raw = json.loads(self.meta_path.read_text(encoding="utf-8"))
                for k, v in (raw.get("global_keys") or {}).items():
                    if isinstance(v, dict):
                        self.global_keys[str(k)] = KeyMeta.from_dict({**v, "name": str(k)})
                for p_raw in raw.get("profiles") or []:
                    if isinstance(p_raw, dict) and p_raw.get("name"):
                        prof = ProjectProfile.from_dict(p_raw)
                        self.profiles[prof.name] = prof
            except Exception:
                pass
        if self.fallback_path.exists():
            try:
                raw = json.loads(self.fallback_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for scope, mapping in raw.items():
                        if isinstance(mapping, dict):
                            self._fallback_secrets[str(scope)] = {str(k): str(v) for k, v in mapping.items()}
            except Exception:
                pass

    def save(self) -> None:
        self._ensure_secure_dir()
        meta_payload = {
            "version": 1,
            "global_keys": {k: asdict(v) for k, v in sorted(self.global_keys.items())},
            "profiles": [p.to_dict() for _, p in sorted(self.profiles.items())],
        }
        atomic_write_secret_file(self.meta_path, json.dumps(meta_payload, indent=2) + "\n", mode=0o600)
        atomic_write_secret_file(
            self.fallback_path,
            json.dumps(self._fallback_secrets, indent=2) + "\n",
            mode=0o600,
        )

    def _scope_for(self, profile: str | None) -> str:
        if not profile:
            return GLOBAL_SCOPE
        return f"profile:{slugify(profile)}"

    def _store_secret(self, scope: str, key: str, value: str) -> str:
        if self.keyring.set(scope, key, value):
            # Remove stale fallback copy if keyring succeeded
            bucket = self._fallback_secrets.get(scope)
            if bucket and key in bucket:
                bucket.pop(key, None)
                if not bucket:
                    self._fallback_secrets.pop(scope, None)
            return "keyring"
        self._fallback_secrets.setdefault(scope, {})[key] = value
        return "config"

    def _lookup_secret(self, scope: str, key: str, meta: KeyMeta | None = None) -> str:
        if meta is None or meta.stored_in == "keyring":
            val = self.keyring.get(scope, key)
            if val is not None:
                return val
        return self._fallback_secrets.get(scope, {}).get(key, "")

    def _clear_secret(self, scope: str, key: str) -> None:
        self.keyring.delete(scope, key)
        bucket = self._fallback_secrets.get(scope)
        if bucket and key in bucket:
            bucket.pop(key, None)
            if not bucket:
                self._fallback_secrets.pop(scope, None)

    def set_key(
        self,
        name: str,
        value: str,
        *,
        profile: str | None = None,
        provider: str = "auto",
        description: str = "",
    ) -> KeyMeta:
        clean_name = name.strip()
        if not is_valid_key(clean_name):
            raise ValueError(f"Invalid environment variable name: '{name}'")
        scope = self._scope_for(profile)
        stored_in = self._store_secret(scope, clean_name, value)
        if profile:
            prof = self.ensure_profile(profile)
            existing = prof.override_keys.get(clean_name)
            meta = KeyMeta(
                name=clean_name,
                provider=provider if provider != "auto" or not existing else existing.provider,
                description=description or (existing.description if existing else ""),
                stored_in=stored_in,
            )
            prof.override_keys[clean_name] = meta
        else:
            existing = self.global_keys.get(clean_name)
            meta = KeyMeta(
                name=clean_name,
                provider=provider if provider != "auto" or not existing else existing.provider,
                description=description or (existing.description if existing else ""),
                stored_in=stored_in,
            )
            self.global_keys[clean_name] = meta
        self.save()
        return meta

    def get_key(self, name: str, *, profile: str | None = None, default: str = "") -> str:
        clean_name = name.strip()
        if profile and profile in self.profiles:
            prof = self.profiles[profile]
            if clean_name in prof.override_keys:
                return self._lookup_secret(self._scope_for(profile), clean_name, prof.override_keys[clean_name])
            if prof.include_all_globals or clean_name in prof.global_keys:
                if clean_name in self.global_keys:
                    return self._lookup_secret(GLOBAL_SCOPE, clean_name, self.global_keys[clean_name])
            return default
        if clean_name in self.global_keys:
            return self._lookup_secret(GLOBAL_SCOPE, clean_name, self.global_keys[clean_name])
        return default

    def delete_key(self, name: str, *, profile: str | None = None) -> bool:
        clean_name = name.strip()
        scope = self._scope_for(profile)
        if profile:
            prof = self.profiles.get(profile)
            if not prof or clean_name not in prof.override_keys:
                return False
            prof.override_keys.pop(clean_name, None)
            self._clear_secret(scope, clean_name)
            self.save()
            return True
        if clean_name not in self.global_keys:
            return False
        self.global_keys.pop(clean_name, None)
        self._clear_secret(GLOBAL_SCOPE, clean_name)
        for prof in self.profiles.values():
            if clean_name in prof.global_keys:
                prof.global_keys.remove(clean_name)
        self.save()
        return True

    def ensure_profile(
        self,
        name: str,
        *,
        project_dir: str | None = None,
        link_mode: str | None = None,
        include_all_globals: bool | None = None,
    ) -> ProjectProfile:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Profile name cannot be empty.")
        prof = self.profiles.get(clean_name)
        if prof is None:
            prof = ProjectProfile(name=clean_name)
            self.profiles[clean_name] = prof
        if project_dir is not None:
            prof.project_dir = str(Path(project_dir).expanduser()) if project_dir.strip() else ""
        if link_mode in ("symlink", "write"):
            prof.link_mode = link_mode
        if include_all_globals is not None:
            prof.include_all_globals = bool(include_all_globals)
        self.save()
        return prof

    def delete_profile(self, name: str) -> bool:
        prof = self.profiles.pop(name, None)
        if prof is None:
            return False
        scope = self._scope_for(name)
        for key in list(prof.override_keys):
            self._clear_secret(scope, key)
        gen_path = self.generated_dir / f"{prof.slug}.env"
        if gen_path.exists():
            try:
                gen_path.unlink()
            except OSError:
                pass
        self.save()
        return True

    def resolve_env(self, profile: str | None = None) -> dict[str, str]:
        """Resolve effective KEY -> VALUE mapping for global scope or a named profile."""
        if not profile:
            return {
                k: self._lookup_secret(GLOBAL_SCOPE, k, meta)
                for k, meta in sorted(self.global_keys.items())
            }
        prof = self.profiles.get(profile)
        if prof is None:
            raise KeyError(f"Profile not found: '{profile}'")

        resolved: dict[str, str] = {}
        global_names = sorted(self.global_keys) if prof.include_all_globals else sorted(prof.global_keys)
        for k in global_names:
            meta = self.global_keys.get(k)
            if meta is not None:
                resolved[k] = self._lookup_secret(GLOBAL_SCOPE, k, meta)
        for k, meta in sorted(prof.override_keys.items()):
            resolved[k] = self._lookup_secret(self._scope_for(profile), k, meta)
        return resolved

    def plan_import_text(
        self,
        text: str,
        *,
        profile: str | None = None,
        overwrite: bool = True,
        preserve_existing_on_blank: bool = True,
        link_matching_globals: bool = True,
    ) -> ImportPlan:
        """Analyze raw .env text and return the planned action for every valid key."""
        parsed = parse_env_text_detailed(text)
        prof = self.profiles.get(profile) if profile else None
        rows: list[ImportPreviewRow] = []

        for key, val in parsed.values.items():
            if not is_valid_key(key):
                continue
            if profile:
                exists_override = prof is not None and key in prof.override_keys
                if exists_override:
                    if not overwrite:
                        action = "skip-exists"
                    elif preserve_existing_on_blank and val == "":
                        action = "skip-blank"
                    else:
                        action = "update"
                elif val == "" and link_matching_globals and key in self.global_keys:
                    action = "link-global"
                else:
                    action = "add"
            else:
                if key in self.global_keys:
                    if not overwrite:
                        action = "skip-exists"
                    elif preserve_existing_on_blank and val == "":
                        action = "skip-blank"
                    else:
                        action = "update"
                else:
                    action = "add"
            rows.append(ImportPreviewRow(key=key, value=val, action=action))

        return ImportPlan(parsed=parsed, rows=rows)

    def import_env_text(
        self,
        text: str,
        *,
        profile: str | None = None,
        overwrite: bool = True,
        preserve_existing_on_blank: bool = True,
        link_matching_globals: bool = True,
    ) -> ImportSummary:
        """Import key/value pairs directly from pasted or raw .env text."""
        plan = self.plan_import_text(
            text,
            profile=profile,
            overwrite=overwrite,
            preserve_existing_on_blank=preserve_existing_on_blank,
            link_matching_globals=link_matching_globals,
        )
        added: list[str] = []
        updated: list[str] = []
        linked_globals: list[str] = []
        skipped: list[str] = []
        links_changed = False

        needs_profile = bool(profile) and any(r.action in ("add", "update", "link-global") for r in plan.rows)
        prof = self.ensure_profile(profile) if needs_profile and profile else None

        for row in plan.rows:
            if row.action == "add":
                self.set_key(row.key, row.value, profile=profile)
                added.append(row.key)
            elif row.action == "update":
                self.set_key(row.key, row.value, profile=profile)
                updated.append(row.key)
            elif row.action == "link-global":
                if prof is not None and not prof.include_all_globals and row.key not in prof.global_keys:
                    prof.global_keys.append(row.key)
                    prof.global_keys.sort()
                    links_changed = True
                linked_globals.append(row.key)
            else:
                skipped.append(row.key)

        if links_changed:
            self.save()

        return ImportSummary(
            added=added,
            updated=updated,
            linked_globals=linked_globals,
            skipped=skipped,
            comment_lines=plan.parsed.comment_lines,
            ignored_lines=len(plan.parsed.ignored_lines),
        )

    def import_env_file(
        self,
        env_path: Path,
        *,
        profile: str | None = None,
        overwrite: bool = True,
        preserve_existing_on_blank: bool = True,
        link_matching_globals: bool = True,
    ) -> list[str]:
        """Import key/value pairs from a .env or .env.example file."""
        text = env_path.read_text(encoding="utf-8", errors="ignore")
        summary = self.import_env_text(
            text,
            profile=profile,
            overwrite=overwrite,
            preserve_existing_on_blank=preserve_existing_on_blank,
            link_matching_globals=link_matching_globals,
        )
        return summary.imported

    def sync_profile(self, name: str) -> SyncResult:
        """Render managed .env file and write or symlink it into the linked project directory."""
        prof = self.profiles.get(name)
        if prof is None:
            raise KeyError(f"Profile not found: '{name}'")
        values = self.resolve_env(name)
        header = (
            f"Generated by Env Manager for profile '{prof.name}'\n"
            "Do NOT commit this file to GitHub. Update keys via `env-manager`."
        )
        content = render_env_text(values, header=header)
        gen_path = self.generated_dir / f"{prof.slug}.env"
        atomic_write_secret_file(gen_path, content, mode=0o600)

        target_path: Path | None = None
        gitignore_updated = False
        if prof.project_dir.strip():
            proj_dir = Path(prof.project_dir).expanduser()
            proj_dir.mkdir(parents=True, exist_ok=True)
            target_path = proj_dir / ".env"
            if prof.link_mode == "symlink":
                if target_path.is_symlink() or target_path.exists():
                    target_path.unlink()
                target_path.symlink_to(gen_path)
            else:
                if target_path.is_symlink():
                    target_path.unlink()
                atomic_write_secret_file(target_path, content, mode=0o600)
            if prof.auto_gitignore:
                gitignore_updated = ensure_gitignore_protects_env(proj_dir)
            msg = f"Synced {len(values)} key(s) to {target_path} ({prof.link_mode})."
        else:
            msg = f"Generated {gen_path} with {len(values)} key(s) (no project folder linked)."

        return SyncResult(
            profile_name=prof.name,
            target_path=target_path,
            generated_path=gen_path,
            mode=prof.link_mode,
            key_count=len(values),
            gitignore_updated=gitignore_updated,
            message=msg,
        )

    def export_example(self, profile: str) -> Path:
        """Write a value-stripped .env.example to the linked project folder."""
        prof = self.profiles.get(profile)
        if prof is None:
            raise KeyError(f"Profile not found: '{profile}'")
        if not prof.project_dir.strip():
            raise ValueError(f"Profile '{profile}' has no linked project folder.")
        proj_dir = Path(prof.project_dir).expanduser()
        proj_dir.mkdir(parents=True, exist_ok=True)
        out_path = proj_dir / ".env.example"
        out_path.write_text(
            render_env_example(
                self.resolve_env(profile),
                header=f"Copy to .env and configure values (or run: env-manager sync {profile})",
            ),
            encoding="utf-8",
        )
        return out_path


def load_env(profile: str | None = None, *, inject: bool = True, override: bool = False) -> dict[str, str]:
    """Convenience helper for Python projects: load keys from Env Manager vault."""
    store = EnvStore()
    values = store.resolve_env(profile)
    if inject:
        for k, v in values.items():
            if override or k not in os.environ:
                os.environ[k] = v
    return values


def get_key(name: str, *, profile: str | None = None, default: str = "") -> str:
    """Convenience helper for Python projects: fetch a single key from Env Manager vault."""
    return EnvStore().get_key(name, profile=profile, default=default)
