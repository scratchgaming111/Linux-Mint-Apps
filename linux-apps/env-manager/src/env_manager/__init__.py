"""Env Manager — Centralized API key & .env manager for Linux Mint / Ubuntu."""

__version__ = "1.1.0"
__app_name__ = "Env Manager"
__pkg_name__ = "env-manager"

from .store import EnvStore, get_key, load_env

__all__ = ["EnvStore", "get_key", "load_env", "__version__", "__app_name__", "__pkg_name__"]
