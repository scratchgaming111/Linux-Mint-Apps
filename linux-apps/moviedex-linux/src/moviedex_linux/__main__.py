"""CLI and desktop GUI entry point for MovieDex Linux."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from . import APP_NAME, __version__
from .config import resolve_tmdb_api_key
from .db import Database
from .library import scan_folder
from .mpv_player import is_libmpv_available


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="moviedex-linux",
        description="Native Linux Mint MovieDex desktop app (PyQt6 + libmpv2 + SQLite, zero localhost server).",
    )
    p.add_argument("--version", action="version", version=f"{APP_NAME} Linux {__version__}")
    p.add_argument("--status", action="store_true", help="Print runtime diagnostics and exit")
    p.add_argument("--scan", metavar="DIR", help="Scan a folder into the local SQLite media library and exit")
    p.add_argument("--play", metavar="PATH_OR_URL", help="Launch directly into embedded playback")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.status:
        db = Database()
        s = db.stats()
        key_val, key_src = resolve_tmdb_api_key(db.get_setting("tmdb_api_key", ""))
        print(f"App:        {APP_NAME} Linux v{__version__}")
        print("Architecture: Native desktop (zero localhost server)")
        print(f"libmpv2:    {'OK' if is_libmpv_available() else 'missing'}")
        print(f"yt-dlp:     {shutil.which('yt-dlp') or 'missing'}")
        print(f"TMDB key:   {'configured via ' + key_src if key_val else 'not set (demo mode)'}")
        print(f"Database:   {db.path}")
        print(f"Stats:      {s}")
        db.close()
        return 0

    if args.scan:
        folder = Path(args.scan).expanduser().resolve()
        if not folder.is_dir():
            print(f"Error: folder not found: {folder}", file=sys.stderr)
            return 1
        db = Database()
        items = scan_folder(folder)
        for entry in items:
            db.upsert_local_file(entry)
        db.close()
        print(f"Indexed {len(items)} video file(s) from {folder}")
        return 0

    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication

    from .main_window import MainWindow
    from .theme import TOKYO_NIGHT_QSS

    app = QApplication(sys.argv)
    app.setApplicationName("MovieDex Linux")
    app.setDesktopFileName("moviedex-linux")
    app.setStyleSheet(TOKYO_NIGHT_QSS)

    icon = QIcon.fromTheme("moviedex-linux")
    if not icon.isNull():
        app.setWindowIcon(icon)

    win = MainWindow(initial_play=args.play or "")
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
