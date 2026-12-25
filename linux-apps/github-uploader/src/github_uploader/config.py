"""Configuration and secure credential management for GitHub Uploader."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import tempfile
from typing import Any

DEFAULT_PROJECTS_DIR = "/home/linux/Projects"
DEFAULT_BRANCH = "main"
DEFAULT_COMMIT_MESSAGE = "first commit"

DEFAULT_PROVIDED_REPOS: list[dict[str, str]] = [
    {
        "name": "Linux-Mint-Apps",
        "owner": "scratchgaming111",
        "url": "https://github.com/scratchgaming111/Linux-Mint-Apps.git",
        "notes": "Provided Linux Mint Apps repository",
    }
]

KEYRING_SCHEMA_NAME = "com.github.uploader.token"
KEYRING_ACCOUNT_KEY = "github_pat"
GITHUB_TOKEN_ENV_NAME = "GITHUB_TOKEN"
ENV_MANAGER_PROFILE_NAME = "github-uploader"


def _lookup_env_manager_token(key_name: str = GITHUB_TOKEN_ENV_NAME) -> str:
    """Look up GITHUB_TOKEN from Env Manager vault if installed or present nearby."""
    import sys

    for candidate in (
        "/usr/lib/env-manager",
        str(Path(__file__).resolve().parents[3] / "env-manager" / "src"),
    ):
        if Path(candidate).is_dir() and candidate not in sys.path:
            sys.path.append(candidate)

    try:
        from env_manager.store import EnvStore

        store = EnvStore()
        # Prefer a dedicated 'github-uploader' profile override if defined, else global vault.
        if ENV_MANAGER_PROFILE_NAME in store.profiles:
            val = store.get_key(key_name, profile=ENV_MANAGER_PROFILE_NAME).strip()
            if val:
                return val
        return store.get_key(key_name).strip()
    except Exception:
        return ""


def default_config_path() -> Path:
    """Return the user config file path following XDG conventions."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / "github-uploader" / "config.json"


def default_staging_root() -> Path:
    """Return the root directory for multi-folder combined staging repositories."""
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / "github-uploader" / "staging"


class SecretBackend:
    """Stores and retrieves the GitHub API token via libsecret with file fallback."""

    def __init__(self, allow_keyring: bool = True) -> None:
        self._allow_keyring = allow_keyring
        self._secret_mod: Any = None
        self._schema: Any = None
        if allow_keyring:
            self._init_keyring()

    def _init_keyring(self) -> None:
        try:
            import gi

            gi.require_version("Secret", "1")
            from gi.repository import Secret

            self._secret_mod = Secret
            self._schema = Secret.Schema.new(
                KEYRING_SCHEMA_NAME,
                Secret.SchemaFlags.NONE,
                {"account": Secret.SchemaAttributeType.STRING},
            )
        except Exception:
            self._secret_mod = None
            self._schema = None

    @property
    def keyring_available(self) -> bool:
        """Return True if libsecret bindings are loaded."""
        return self._secret_mod is not None and self._schema is not None

    def get_token(self, fallback_token: str = "") -> str:
        """Load token from system keyring if available, else return fallback_token."""
        if self.keyring_available:
            try:
                token = self._secret_mod.password_lookup_sync(
                    self._schema, {"account": KEYRING_ACCOUNT_KEY}, None
                )
                if token:
                    return token
            except Exception:
                pass
        return fallback_token

    def set_token(self, token: str) -> bool:
        """Store token in system keyring. Returns True if stored in keyring."""
        if not self.keyring_available:
            return False
        try:
            if not token:
                self._secret_mod.password_clear_sync(
                    self._schema, {"account": KEYRING_ACCOUNT_KEY}, None
                )
                return True
            return bool(
                self._secret_mod.password_store_sync(
                    self._schema,
                    {"account": KEYRING_ACCOUNT_KEY},
                    self._secret_mod.COLLECTION_DEFAULT,
                    "GitHub Uploader API Token",
                    token,
                    None,
                )
            )
        except Exception:
            return False


@dataclass
class SavedRepo:
    """Represents a user-provided or bookmarked GitHub repository."""

    name: str
    url: str
    owner: str = ""
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SavedRepo":
        return cls(
            name=str(data.get("name", "")).strip(),
            url=str(data.get("url", "")).strip(),
            owner=str(data.get("owner", "")).strip(),
            notes=str(data.get("notes", "")).strip(),
        )


@dataclass
class AppConfig:
    """Persistent application configuration."""

    source_folders: list[str] = field(default_factory=lambda: [DEFAULT_PROJECTS_DIR])
    default_folder: str = DEFAULT_PROJECTS_DIR
    saved_repos: list[SavedRepo] = field(
        default_factory=lambda: [SavedRepo.from_dict(r) for r in DEFAULT_PROVIDED_REPOS]
    )
    selected_repo_url: str = DEFAULT_PROVIDED_REPOS[0]["url"]
    auth_mode: str = "pat"  # "pat" | "oauth" | "system_git"
    github_username: str = ""
    github_user_id: int = 0
    github_noreply_email: str = ""
    git_user_name: str = ""
    git_user_email: str = ""
    oauth_client_id: str = ""
    default_branch: str = DEFAULT_BRANCH
    include_deb_files: bool = False
    auto_create_readme: bool = True
    auto_apply_gitignore: bool = True
    exclude_env_files: bool = True
    auto_upload_releases: bool = True
    token_fallback: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["saved_repos"] = [asdict(repo) for repo in self.saved_repos]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        # Preserve an explicitly emptied source_folders list if the key exists.
        if "source_folders" in data and isinstance(data["source_folders"], list):
            folders = [str(Path(p)) for p in data["source_folders"] if str(p).strip()]
        else:
            folders = [DEFAULT_PROJECTS_DIR]

        raw_repos = data.get("saved_repos")
        if isinstance(raw_repos, list):
            repos = [SavedRepo.from_dict(item) for item in raw_repos if isinstance(item, dict) and item.get("url")]
        else:
            repos = [SavedRepo.from_dict(r) for r in DEFAULT_PROVIDED_REPOS]

        return cls(
            source_folders=folders,
            default_folder=str(data.get("default_folder", DEFAULT_PROJECTS_DIR)),
            saved_repos=repos,
            selected_repo_url=str(data.get("selected_repo_url", DEFAULT_PROVIDED_REPOS[0]["url"])),
            auth_mode=str(data.get("auth_mode", "pat")),
            github_username=str(data.get("github_username", "")),
            github_user_id=int(data.get("github_user_id") or 0),
            github_noreply_email=str(data.get("github_noreply_email", "")),
            git_user_name=str(data.get("git_user_name", "")),
            git_user_email=str(data.get("git_user_email", "")),
            oauth_client_id=str(data.get("oauth_client_id", "")),
            default_branch=str(data.get("default_branch", DEFAULT_BRANCH)) or DEFAULT_BRANCH,
            include_deb_files=bool(data.get("include_deb_files", False)),
            auto_create_readme=bool(data.get("auto_create_readme", True)),
            auto_apply_gitignore=bool(data.get("auto_apply_gitignore", True)),
            exclude_env_files=bool(data.get("exclude_env_files", True)),
            auto_upload_releases=bool(data.get("auto_upload_releases", True)),
            token_fallback=str(data.get("token_fallback", "")),
        )


class ConfigManager:
    """Loads, mutates, and persists AppConfig and tokens safely."""

    def __init__(
        self,
        config_path: Path | None = None,
        allow_keyring: bool = True,
        allow_external_env: bool = True,
    ) -> None:
        self.config_path = config_path or default_config_path()
        self.secrets = SecretBackend(allow_keyring=allow_keyring)
        self.allow_external_env = allow_external_env
        self.config = self.load()

    def load(self) -> AppConfig:
        """Load config from disk or initialize defaults."""
        if not self.config_path.exists():
            return AppConfig()
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return AppConfig.from_dict(raw)
        except Exception:
            pass
        return AppConfig()

    def save(self) -> None:
        """Persist configuration atomically to disk with restrictive 0600 permissions."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.config.to_dict(), indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{self.config_path.name}.",
            dir=str(self.config_path.parent),
        )
        try:
            os.chmod(tmp_name, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, self.config_path)
            os.chmod(self.config_path, 0o600)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def resolve_token(self) -> tuple[str, str]:
        """Return (token, source) preferring GITHUB_TOKEN from env, then Env Manager, then local vault."""
        if self.allow_external_env:
            env_tok = os.environ.get(GITHUB_TOKEN_ENV_NAME, "").strip()
            if env_tok:
                return env_tok, f"env:{GITHUB_TOKEN_ENV_NAME}"
            vault_tok = _lookup_env_manager_token(GITHUB_TOKEN_ENV_NAME)
            if vault_tok:
                return vault_tok, f"env-manager:{GITHUB_TOKEN_ENV_NAME}"

        kr_tok = self.secrets.get_token("")
        if kr_tok:
            return kr_tok, "keyring"
        if self.config.token_fallback:
            return self.config.token_fallback, "config"
        return "", "none"

    def token_source(self) -> str:
        """Return source label for the active GitHub token."""
        return self.resolve_token()[1]

    def get_token(self) -> str:
        """Return active GitHub token from GITHUB_TOKEN env, Env Manager, keyring, or local fallback."""
        return self.resolve_token()[0]

    def set_token(self, token: str) -> str:
        """Save token to keyring if possible, else secure local config. Returns storage target."""
        cleaned = token.strip()
        if not cleaned:
            self.secrets.set_token("")
            self.config.token_fallback = ""
            self.save()
            return "cleared"
        if self.secrets.set_token(cleaned):
            self.config.token_fallback = ""
            self.save()
            return "keyring"
        self.config.token_fallback = cleaned
        self.save()
        return "config"

    def add_source_folder(self, folder: str) -> bool:
        """Add a folder path if valid and not already present."""
        normalized = str(Path(folder).expanduser().resolve())
        if normalized in self.config.source_folders:
            return False
        self.config.source_folders.append(normalized)
        self.save()
        return True

    def remove_source_folder(self, folder: str) -> bool:
        """Remove any source folder, including the default location."""
        target = str(Path(folder).expanduser())
        before = len(self.config.source_folders)
        self.config.source_folders = [
            f for f in self.config.source_folders if f != folder and f != target
        ]
        if len(self.config.source_folders) != before:
            self.save()
            return True
        return False

    def restore_default_folder(self) -> bool:
        """Re-add the default Projects folder if currently absent."""
        default_dir = self.config.default_folder or DEFAULT_PROJECTS_DIR
        if default_dir not in self.config.source_folders:
            self.config.source_folders.insert(0, default_dir)
            self.save()
            return True
        return False

    def add_saved_repo(self, repo: SavedRepo) -> None:
        """Add or update a saved/provided repository entry by URL."""
        self.config.saved_repos = [
            r for r in self.config.saved_repos if r.url.rstrip("/") != repo.url.rstrip("/")
        ]
        self.config.saved_repos.insert(0, repo)
        self.save()

    def remove_saved_repo(self, url: str) -> bool:
        """Remove a saved repository entry by URL."""
        before = len(self.config.saved_repos)
        self.config.saved_repos = [
            r for r in self.config.saved_repos if r.url.rstrip("/") != url.rstrip("/")
        ]
        if len(self.config.saved_repos) != before:
            self.save()
            return True
        return False


def redact_secrets(text: str, secret: str = "") -> str:
    """Mask tokens or credentials before displaying command output."""
    masked = text
    if secret:
        masked = masked.replace(secret, "***TOKEN***")
    for prefix in ("ghp_", "github_pat_", "gho_", "ghu_", "ghs_", "ghr_"):
        idx = masked.find(prefix)
        while idx != -1:
            end = idx + len(prefix)
            while end < len(masked) and (masked[end].isalnum() or masked[end] == "_"):
                end += 1
            masked = masked[:idx] + "***TOKEN***" + masked[end:]
            idx = masked.find(prefix, idx + 11)
    return masked
