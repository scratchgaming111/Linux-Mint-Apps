"""User preferences persistence for Script2Deb."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "script2deb" / "config.json"
DEFAULT_MAINTAINER = "Local Admin <linux@localhost>"
DEFAULT_CATEGORY = "Utility"


def _default_output_dir() -> str:
    downloads = Path.home() / "Downloads"
    return str(downloads if downloads.is_dir() else Path.home())


@dataclass
class UserConfig:
    """Persistent user preferences stored in ~/.config/script2deb/config.json."""

    maintainer: str = DEFAULT_MAINTAINER
    default_output_dir: str = ""
    default_category: str = DEFAULT_CATEGORY

    def resolved_output_dir(self) -> Path:
        """Return an existing directory suitable as the default .deb output folder."""
        if self.default_output_dir:
            candidate = Path(self.default_output_dir).expanduser()
            if candidate.is_dir():
                return candidate
        return Path(_default_output_dir())


def load_config(config_path: Optional[Path] = None) -> UserConfig:
    """Load preferences from disk, returning defaults when missing or invalid."""
    path = config_path or DEFAULT_CONFIG_PATH
    defaults = UserConfig(
        maintainer=DEFAULT_MAINTAINER,
        default_output_dir=_default_output_dir(),
        default_category=DEFAULT_CATEGORY,
    )
    if not path.is_file():
        return defaults
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    return UserConfig(
        maintainer=str(raw.get("maintainer") or defaults.maintainer).strip() or defaults.maintainer,
        default_output_dir=str(raw.get("default_output_dir") or defaults.default_output_dir).strip(),
        default_category=str(raw.get("default_category") or defaults.default_category).strip() or defaults.default_category,
    )


def save_config(cfg: UserConfig, config_path: Optional[Path] = None) -> Path:
    """Persist user preferences to ~/.config/script2deb/config.json."""
    path = config_path or DEFAULT_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")
    return path
