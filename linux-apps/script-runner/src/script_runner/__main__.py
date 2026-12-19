"""CLI / desktop entry point for Script Runner."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from . import APP_NAME, __version__


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="script-runner",
        description=f"{APP_NAME} — Drag-and-drop runner for .deb, .sh, .run, and Linux scripts (standard mode with on-demand Run as Admin).",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Optional .deb, .sh, .run, script files, or folders to queue on launch.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    initial_paths = [Path(p) for p in args.files]
    from .gui import run_gui

    return run_gui(initial_paths=initial_paths)


if __name__ == "__main__":
    raise SystemExit(main())
