"""CLI and GUI entrypoint for Face ID Login."""

from __future__ import annotations

import argparse
import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="face-id-login", description="Local Face ID Login manager")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--pam-auth", action="store_true", help="Run PAM authentication helper (for pam_exec)")
    args = parser.parse_args(argv)

    if args.pam_auth:
        from .pam_auth import authenticate_pam_env

        return authenticate_pam_env()

    from .gui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
