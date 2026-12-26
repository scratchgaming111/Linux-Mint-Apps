"""CLI and launcher for Media Forge."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from . import __app_name__, __version__
from .engine import PRESETS, ConvertOptions, convert_file, human_size, probe_media


def _cmd_info(args: argparse.Namespace) -> int:
    for item in args.files:
        p = Path(item)
        if not p.exists():
            print(f"Missing: {p}", file=sys.stderr)
            continue
        info = probe_media(p)
        print(f"{info.path}")
        print(f"  type:       {info.kind}")
        print(f"  size:       {human_size(info.size_bytes)}")
        print(f"  resolution: {info.resolution}")
        print(f"  duration:   {info.duration_text}")
        print(f"  codec:      {info.codec or '—'}")
        if info.bitrate_kbps:
            print(f"  bitrate:    {info.bitrate_kbps} kbps")
    return 0


def _cmd_convert(args: argparse.Namespace) -> int:
    if args.preset not in PRESETS:
        print(f"Unknown preset '{args.preset}'. Available:", ", ".join(PRESETS), file=sys.stderr)
        return 2
    opts = ConvertOptions(
        preset_id=args.preset,
        output_dir=Path(args.output_dir) if args.output_dir else None,
        target_mb=args.target_mb,
        quality=args.quality,
        max_dim=args.max_dim,
        strip_metadata=args.strip_meta,
        normalize_audio=args.normalize,
        start_time=args.start or "",
        end_time=args.end or "",
        overwrite=args.overwrite,
    )
    failures = 0
    for item in args.files:
        src = Path(item)
        try:
            out = convert_file(src, opts, log_cb=lambda m: print(f"  {m}"))
            before = human_size(src.stat().st_size)
            after = human_size(out.stat().st_size)
            print(f"OK: {src.name} ({before}) -> {out} ({after})")
        except Exception as exc:
            print(f"ERROR: {src}: {exc}", file=sys.stderr)
            failures += 1
    return 1 if failures else 0


def _cmd_presets(_args: argparse.Namespace) -> int:
    for pid, p in PRESETS.items():
        print(f"{pid:<16} [{p.kind:<5}] {p.label} — {p.description}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] == "gui":
        from .gui import run_gui
        return run_gui(argv[1:] if argv else [])

    parser = argparse.ArgumentParser(
        prog="media-forge",
        description=f"{__app_name__} v{__version__} — offline batch video, audio & image converter",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("gui", help="Launch the PyQt6 desktop app")
    sub.add_parser("presets", help="List available conversion presets")

    p_info = sub.add_parser("info", help="Inspect media file metadata")
    p_info.add_argument("files", nargs="+")

    p_conv = sub.add_parser("convert", help="Convert one or more media files")
    p_conv.add_argument("files", nargs="+")
    p_conv.add_argument("--preset", "-p", required=True, help="Preset id (see `media-forge presets`)")
    p_conv.add_argument("--output-dir", "-o", default="", help="Output directory")
    p_conv.add_argument("--target-mb", type=float, default=10.0, help="Target size in MB (for mp4-target-mb)")
    p_conv.add_argument("--quality", type=int, default=85, help="Image quality 1-100")
    p_conv.add_argument("--max-dim", type=int, default=0, help="Max width/height in pixels (0 = keep)")
    p_conv.add_argument("--strip-meta", action="store_true", help="Strip EXIF/container metadata")
    p_conv.add_argument("--normalize", action="store_true", help="Normalize audio loudness")
    p_conv.add_argument("--start", default="", help="Trim start time (e.g. 00:00:05)")
    p_conv.add_argument("--end", default="", help="Trim end time (e.g. 00:00:25)")
    p_conv.add_argument("--overwrite", action="store_true", help="Overwrite existing output files")

    args = parser.parse_args(argv)
    if args.command == "presets":
        return _cmd_presets(args)
    if args.command == "info":
        return _cmd_info(args)
    if args.command == "convert":
        return _cmd_convert(args)
    parser.print_help()
    return 0
