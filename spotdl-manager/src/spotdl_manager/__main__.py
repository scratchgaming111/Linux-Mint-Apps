"""CLI and GUI entrypoint for SpotDL Manager."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from typing import List, Optional

from . import __version__
from .config import (
    AUDIO_FORMATS,
    ORGANIZATION_PRESETS,
    PRESET_BY_KEY,
    AppConfig,
    PlaylistProfile,
    ensure_dirs,
    find_ffmpeg_binary,
    find_spotdl_binary,
    find_playlist_profile,
    load_config,
    load_playlists,
    remove_playlist_profile,
    resolve_default_destination,
    save_config,
    save_playlists,
    upsert_playlist_profile,
    validate_destination_path,
)
from .runner import (
    DownloadSummary,
    SpotDLRunner,
    load_failed_queue,
    merge_failed_tracks,
    parse_queries,
    prune_failed_tracks,
    save_failed_queue,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spotdl-manager",
        description="SpotDL Manager — Download Spotify playlists/songs with folder organization and automatic failed-track retry.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("gui", help="Launch the GTK 3 desktop application (default)")
    sub.add_parser("status", help="Show spotdl/ffmpeg setup and current defaults")
    sub.add_parser("presets", help="List available folder organization presets")

    pv = sub.add_parser(
        "preview",
        help="Inspect tracks for Spotify URLs or search queries without downloading",
    )
    pv.add_argument(
        "queries",
        nargs="+",
        help="Spotify URLs, YouTube|Spotify pairs, or search terms",
    )
    pv.add_argument(
        "--preload",
        action="store_true",
        help="Also resolve download URLs during preview (slower)",
    )

    dl = sub.add_parser(
        "download",
        help="Download Spotify playlists, albums, tracks, or search queries",
    )
    dl.add_argument(
        "queries",
        nargs="+",
        help="Spotify URLs, YouTube|Spotify pairs, .spotdl files, or search terms",
    )
    dl.add_argument(
        "--format",
        dest="audio_format",
        choices=[fmt for fmt, _ in AUDIO_FORMATS],
        help="Output audio format (default: saved preference or mp3)",
    )
    dl.add_argument(
        "--dest",
        dest="destination_dir",
        help=f"Destination folder (default: {resolve_default_destination()})",
    )
    dl.add_argument(
        "--preset",
        choices=list(PRESET_BY_KEY.keys()),
        help="Folder organization preset",
    )
    dl.add_argument(
        "--template",
        dest="custom_template",
        help="Custom spotDL output template (sets preset to custom)",
    )
    dl.add_argument(
        "--no-auto-retry",
        action="store_true",
        help="Set aside failed songs without automatically retrying after Phase 1",
    )
    dl.add_argument(
        "--save-default",
        action="store_true",
        help="Persist format, destination, and preset as your new defaults",
    )

    rt = sub.add_parser("retry-failed", help="Retry all previously failed downloads")
    rt.add_argument("--dest", dest="destination_dir", help="Override destination folder")

    pl = sub.add_parser(
        "playlists",
        help="List or manage saved playlist sync profiles",
    )
    pl.add_argument(
        "--add",
        nargs=2,
        metavar=("NAME", "URL"),
        help="Add or update a playlist profile",
    )
    pl.add_argument(
        "--preset",
        choices=list(PRESET_BY_KEY.keys()),
        default="artist_year_album",
        help="Organization preset for --add",
    )
    pl.add_argument(
        "--dest",
        dest="destination_dir",
        default="",
        help="Destination folder override for --add",
    )
    pl.add_argument(
        "--remove",
        metavar="NAME",
        help="Remove a saved playlist profile by name",
    )

    sy = sub.add_parser(
        "sync",
        help="Sync one named playlist profile or all saved playlist profiles",
    )
    sy.add_argument(
        "name",
        nargs="?",
        help="Optional playlist profile name (omit to sync all profiles)",
    )
    sy.add_argument(
        "--dest",
        dest="destination_dir",
        help="Temporarily override destination folder",
    )
    sy.add_argument(
        "--preset",
        choices=list(PRESET_BY_KEY.keys()),
        help="Temporarily override organization preset",
    )

    return parser


def _update_failed_queue_after_run(summary: DownloadSummary, cfg: AppConfig) -> None:
    """Prune succeeded tracks and merge newly failed tracks into the persistent queue."""
    existing_failed = load_failed_queue()
    pruned = prune_failed_tracks(
        existing_failed, summary.succeeded_urls, summary.succeeded_items
    )
    if summary.remaining_failed:
        updated = merge_failed_tracks(pruned, summary.remaining_failed)
    else:
        updated = pruned
    save_failed_queue(
        updated,
        destination_dir=cfg.destination_dir,
        save_to_destination=cfg.save_failed_to_destination,
    )


def _make_cli_runner() -> SpotDLRunner:
    return SpotDLRunner(
        on_log=lambda line: print(line, flush=True),
        on_status=lambda st: print(f"\n==> {st}", flush=True),
        on_rate_limit=lambda _line: print(
            "\n[WARNING] Rate limit (HTTP 429) detected. Consider lowering threads or waiting.",
            file=sys.stderr,
            flush=True,
        ),
    )


def _cmd_status() -> int:
    cfg = load_config()
    spotdl_bin = find_spotdl_binary()
    ffmpeg_bin = find_ffmpeg_binary()
    ok_dest, dest_msg = validate_destination_path(cfg.destination_dir)
    failed = load_failed_queue()
    playlists = load_playlists()

    print(f"SpotDL Manager v{__version__}")
    print(f"  spotdl binary : {spotdl_bin or 'NOT FOUND'}")
    print(f"  ffmpeg binary : {ffmpeg_bin or 'NOT FOUND'}")
    print(f"  destination   : {cfg.destination_dir} ({'OK' if ok_dest else dest_msg})")
    print(f"  audio format  : {cfg.audio_format} (bitrate: {cfg.bitrate})")
    print(f"  organization  : {cfg.organization_preset} -> {cfg.active_template()}")
    print(f"  example path  : {cfg.preview_path()}")
    print(f"  failed queue  : {len(failed)} track(s) set aside")
    print(f"  sync profiles : {len(playlists)} playlist(s)")
    return 0


def _cmd_presets() -> int:
    print("Available folder organization presets:")
    for p in ORGANIZATION_PRESETS:
        print(f"  {p['key']:20s} : {p['label']}")
        print(f"  {'':20s}   Template: {p['template']}")
        print(f"  {'':20s}   Example : {p['example']}")
    return 0


def _cmd_preview(args: argparse.Namespace) -> int:
    ensure_dirs()
    cfg = load_config()
    queries = parse_queries("\n".join(args.queries))
    if not queries:
        print("Error: no valid queries provided.", file=sys.stderr)
        return 1

    runner = _make_cli_runner()
    result = runner.preview_queries(queries, cfg=cfg, preload=args.preload)
    if result.error_message:
        print(f"Error: {result.error_message}", file=sys.stderr)
        return 1

    if not result.tracks:
        print("No tracks found for the given queries.")
        return 0

    print(f"\nFound {len(result.tracks)} track(s):")
    for idx, t in enumerate(result.tracks, start=1):
        dur = f" [{t.duration_text}]" if t.duration_text else ""
        yr = f" ({t.year})" if t.year else ""
        alb = f" — {t.album}" if t.album else ""
        artist = t.artist or "Unknown Artist"
        print(f"  {idx:3d}. {artist} - {t.title}{alb}{yr}{dur}")
        if t.url:
            print(f"       {t.url}")
    return 0


def _cmd_download(args: argparse.Namespace) -> int:
    ensure_dirs()
    cfg: AppConfig = load_config()
    if args.audio_format:
        cfg.audio_format = args.audio_format
    if args.destination_dir:
        cfg.destination_dir = args.destination_dir
    if args.preset:
        cfg.organization_preset = args.preset
    if args.custom_template:
        cfg.organization_preset = "custom"
        cfg.custom_template = args.custom_template
    if args.no_auto_retry:
        cfg.auto_retry_failed = False

    if args.save_default:
        save_config(cfg, sync_spotdl=True)

    queries = parse_queries("\n".join(args.queries))
    if not queries:
        print("Error: no valid queries provided.", file=sys.stderr)
        return 1

    runner = _make_cli_runner()
    summary = runner.run_download(queries, cfg)
    if summary.error_message:
        print(f"Error: {summary.error_message}", file=sys.stderr)
        return 1

    _update_failed_queue_after_run(summary, cfg)

    print(
        f"\nSummary: {summary.succeeded_count} downloaded, "
        f"{summary.skipped_count} skipped, "
        f"{summary.recovered_on_retry_count} recovered on retry, "
        f"{len(summary.remaining_failed)} remaining failed."
    )
    return 0 if not summary.remaining_failed else 2


def _cmd_retry_failed(args: argparse.Namespace) -> int:
    ensure_dirs()
    cfg = load_config()
    if args.destination_dir:
        cfg.destination_dir = args.destination_dir

    failed = load_failed_queue()
    if not failed:
        print("No failed downloads are currently set aside.")
        return 0

    runner = _make_cli_runner()
    summary = runner.retry_failed_tracks(failed, cfg)
    if summary.error_message:
        print(f"Error: {summary.error_message}", file=sys.stderr)
        return 1

    save_failed_queue(
        summary.remaining_failed,
        destination_dir=cfg.destination_dir,
        save_to_destination=cfg.save_failed_to_destination,
    )
    print(
        f"\nRetry Summary: {summary.recovered_on_retry_count} recovered, "
        f"{len(summary.remaining_failed)} still failed."
    )
    return 0 if not summary.remaining_failed else 2


def _cmd_playlists(args: argparse.Namespace) -> int:
    ensure_dirs()
    profiles = load_playlists()

    if args.add:
        name, url = args.add
        profile = PlaylistProfile(
            name=name.strip(),
            url=url.strip(),
            preset=args.preset,
            destination=args.destination_dir.strip(),
        )
        profiles = upsert_playlist_profile(profiles, profile)
        save_playlists(profiles)
        print(f"Saved playlist profile '{profile.name}'.")
        return 0

    if args.remove:
        before = len(profiles)
        profiles = remove_playlist_profile(profiles, args.remove)
        if len(profiles) == before:
            print(f"Playlist profile '{args.remove}' not found.", file=sys.stderr)
            return 1
        save_playlists(profiles)
        print(f"Removed playlist profile '{args.remove}'.")
        return 0

    if not profiles:
        print("No synced playlist profiles saved yet.")
        return 0

    cfg = load_config()
    print(f"Saved playlist sync profiles ({len(profiles)}):")
    for p in profiles:
        dest = p.destination or f"(default: {cfg.destination_dir})"
        synced = p.last_synced or "Never"
        print(f"  - {p.name}")
        print(f"      URL         : {p.url}")
        print(f"      Preset      : {p.preset}")
        print(f"      Destination : {dest}")
        print(f"      Last Synced : {synced}")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    ensure_dirs()
    cfg = load_config()
    profiles = load_playlists()
    if not profiles:
        print("No playlist sync profiles found. Add one with `spotdl-manager playlists --add NAME URL`.")
        return 1

    if args.name:
        target = find_playlist_profile(profiles, args.name)
        if target is None:
            print(f"Error: playlist profile '{args.name}' not found.", file=sys.stderr)
            return 1
        targets = [target]
    else:
        targets = list(profiles)

    runner = _make_cli_runner()
    any_failed = False
    for profile in targets:
        effective = PlaylistProfile(
            name=profile.name,
            url=profile.url,
            preset=args.preset or profile.preset,
            destination=args.destination_dir or profile.destination,
            last_synced=profile.last_synced,
        )
        summary = runner.sync_playlist(effective, cfg)
        if summary.error_message:
            print(f"Error syncing '{profile.name}': {summary.error_message}", file=sys.stderr)
            any_failed = True
            continue
        if summary.cancelled:
            print(f"Sync cancelled during '{profile.name}'.")
            return 1

        profile.last_synced = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        profiles = upsert_playlist_profile(profiles, profile)
        save_playlists(profiles)
        _update_failed_queue_after_run(summary, cfg)
        if summary.remaining_failed:
            any_failed = True
        print(
            f"\nSynced '{profile.name}': {summary.succeeded_count} downloaded, "
            f"{summary.skipped_count} skipped, "
            f"{len(summary.remaining_failed)} failed."
        )

    return 2 if any_failed else 0


def main(argv: Optional[List[str]] = None) -> int:
    """CLI/GUI entrypoint."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command is None or args.command == "gui":
        from .gui import launch_gui

        return launch_gui()
    if args.command == "status":
        return _cmd_status()
    if args.command == "presets":
        return _cmd_presets()
    if args.command == "preview":
        return _cmd_preview(args)
    if args.command == "download":
        return _cmd_download(args)
    if args.command == "retry-failed":
        return _cmd_retry_failed(args)
    if args.command == "playlists":
        return _cmd_playlists(args)
    if args.command == "sync":
        return _cmd_sync(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
