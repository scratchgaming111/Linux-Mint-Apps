"""CLI and GUI entrypoint for SpotDL Manager."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from typing import List, Optional

from . import __version__
from .ai_picker import ask_ai_for_songs, detect_ai_backend
from .config import (
    AI_BACKENDS,
    AUDIO_FORMATS,
    BITRATE_OPTIONS,
    ORGANIZATION_PRESETS,
    OVERWRITE_OPTIONS,
    PRESET_BY_KEY,
    AppConfig,
    DownloadHistoryEntry,
    PlaylistProfile,
    QueueItem,
    append_history,
    clear_history,
    ensure_dirs,
    find_deno_binary,
    find_ffmpeg_binary,
    find_playlist_profile,
    find_spotdl_binary,
    load_config,
    load_history,
    load_playlists,
    load_queue_items,
    remove_playlist_profile,
    resolve_default_destination,
    save_config,
    save_playlists,
    save_queue_items,
    scan_music_library,
    upsert_playlist_profile,
    validate_destination_path,
)
from .runner import (
    DownloadSummary,
    SpotDLRunner,
    classify_query,
    load_failed_queue,
    merge_failed_tracks,
    normalize_spotify_url,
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
        "--bitrate",
        choices=[br for br, _ in BITRATE_OPTIONS],
        help="Audio bitrate/quality",
    )
    dl.add_argument(
        "--overwrite",
        dest="overwrite_mode",
        choices=[m for m, _ in OVERWRITE_OPTIONS],
        help="Existing file handling mode",
    )
    dl.add_argument(
        "--threads",
        type=int,
        help="Concurrent download threads (1-16)",
    )
    dl.add_argument(
        "--sponsor-block",
        action="store_true",
        help="Skip YouTube non-music segments using SponsorBlock",
    )
    dl.add_argument(
        "--skip-explicit",
        action="store_true",
        help="Skip explicit tracks",
    )
    dl.add_argument(
        "--archive",
        action="store_true",
        help="Skip previously downloaded tracks tracked in archive.txt",
    )
    dl.add_argument(
        "--m3u",
        action="store_true",
        help="Generate an .m3u8 playlist file",
    )
    dl.add_argument(
        "--scan-for-songs",
        action="store_true",
        help="Scan destination folder for existing files before downloading",
    )
    dl.add_argument(
        "--cookies",
        dest="cookie_file",
        help="Path to Netscape cookies.txt file for YouTube auth",
    )
    dl.add_argument(
        "--ytm-data",
        action="store_true",
        help="Use YouTube Music metadata when downloading YouTube links",
    )
    dl.add_argument(
        "--retain-cover",
        dest="playlist_retain_track_cover",
        action="store_true",
        help="Retain each track's own album art inside playlists",
    )
    dl.add_argument(
        "--preload",
        dest="preload_urls",
        action="store_true",
        help="Preload download URLs before downloading",
    )
    dl.add_argument(
        "--proxy",
        help="HTTP(S) proxy URL (e.g. http://127.0.0.1:8080)",
    )
    dl.add_argument(
        "--yt-dlp-args",
        dest="yt_dlp_args",
        help="Extra arguments passed to yt-dlp",
    )
    dl.add_argument(
        "--max-filename-length",
        dest="max_filename_length",
        type=int,
        help="Maximum output filename length",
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

    qu = sub.add_parser(
        "queue",
        help="View or manage saved GUI download queue boxes",
    )
    qu.add_argument(
        "--add",
        nargs="+",
        metavar="QUERY",
        help="Add one or more URLs or search queries as queue boxes",
    )
    qu.add_argument(
        "--remove",
        metavar="QUERY",
        help="Remove matching queue box by URL/query",
    )
    qu.add_argument(
        "--clear",
        action="store_true",
        help="Remove all queue boxes",
    )
    qu.add_argument(
        "--download",
        action="store_true",
        help="Download all enabled queue boxes now",
    )

    hs = sub.add_parser(
        "history",
        help="View or clear recent download history",
    )
    hs.add_argument(
        "--clear",
        action="store_true",
        help="Clear saved download history",
    )

    lb = sub.add_parser(
        "library",
        help="Scan destination folder and display music library stats",
    )
    lb.add_argument(
        "--dest",
        dest="destination_dir",
        help="Destination folder to scan (default: configured folder)",
    )

    ai_cmd = sub.add_parser(
        "ai",
        help="Ask AI to pick songs from a prompt and optionally download or queue them",
    )
    ai_cmd.add_argument(
        "prompt",
        nargs="+",
        help="Natural language request (e.g. 'Pick a synthwave song for night driving')",
    )
    ai_cmd.add_argument(
        "--count",
        type=int,
        help="Number of songs to ask AI to pick (1-100)",
    )
    ai_cmd.add_argument(
        "--backend",
        choices=[b for b, _ in AI_BACKENDS],
        help="AI backend override (auto, agy, ollama, openai)",
    )
    ai_cmd.add_argument(
        "--model",
        help="AI model override",
    )
    ai_cmd.add_argument(
        "--download",
        action="store_true",
        help="Immediately download the AI-picked songs",
    )
    ai_cmd.add_argument(
        "--add-boxes",
        action="store_true",
        help="Add AI-picked songs as GUI queue boxes",
    )
    ai_cmd.add_argument(
        "--match-library",
        action="store_true",
        help="Hint AI with artists/songs from your existing destination folder",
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
    deno_bin = find_deno_binary()
    ok_dest, dest_msg = validate_destination_path(cfg.destination_dir)
    failed = load_failed_queue()
    playlists = load_playlists()
    queue_items = load_queue_items()
    history_items = load_history()
    _ai_key, ai_desc = detect_ai_backend(cfg)

    print(f"SpotDL Manager v{__version__}")
    print(f"  spotdl binary : {spotdl_bin or 'NOT FOUND'}")
    print(f"  ffmpeg binary : {ffmpeg_bin or 'NOT FOUND'}")
    print(f"  deno binary   : {deno_bin or 'NOT FOUND'}")
    print(f"  ai backend    : {ai_desc}")
    print(f"  destination   : {cfg.destination_dir} ({'OK' if ok_dest else dest_msg})")
    print(f"  audio format  : {cfg.audio_format} (bitrate: {cfg.bitrate})")
    print(f"  organization  : {cfg.organization_preset} -> {cfg.active_template()}")
    print(f"  example path  : {cfg.preview_path()}")
    print(f"  queue boxes   : {len(queue_items)} box(es)")
    print(f"  failed queue  : {len(failed)} track(s) set aside")
    print(f"  sync profiles : {len(playlists)} playlist(s)")
    print(f"  history       : {len(history_items)} run(s) logged")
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
    if args.bitrate:
        cfg.bitrate = args.bitrate
    if args.overwrite_mode:
        cfg.overwrite_mode = args.overwrite_mode
    if args.threads is not None:
        cfg.threads = max(1, min(16, args.threads))
    if args.sponsor_block:
        cfg.sponsor_block = True
    if args.skip_explicit:
        cfg.skip_explicit = True
    if args.archive:
        cfg.use_archive = True
    if args.m3u:
        cfg.generate_m3u = True
    if args.scan_for_songs:
        cfg.scan_for_songs = True
    if args.cookie_file:
        cfg.cookie_file = args.cookie_file
    if args.ytm_data:
        cfg.ytm_data = True
    if args.playlist_retain_track_cover:
        cfg.playlist_retain_track_cover = True
    if args.preload_urls:
        cfg.preload_urls = True
    if args.proxy:
        cfg.proxy = args.proxy
    if args.yt_dlp_args:
        cfg.yt_dlp_args = args.yt_dlp_args
    if args.max_filename_length is not None:
        cfg.max_filename_length = max(0, min(255, args.max_filename_length))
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
    append_history(
        DownloadHistoryEntry(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            action="CLI Download",
            queries=queries,
            destination=cfg.destination_dir,
            succeeded_count=summary.succeeded_count,
            skipped_count=summary.skipped_count,
            recovered_count=summary.recovered_on_retry_count,
            failed_count=len(summary.remaining_failed),
            cancelled=summary.cancelled,
            sample_tracks=summary.succeeded_items[:10],
        )
    )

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


def _cmd_queue(args: argparse.Namespace) -> int:
    ensure_dirs()
    items = load_queue_items()

    if args.clear:
        save_queue_items([])
        print("Cleared all queue boxes.")
        return 0

    if args.add:
        existing_norm = {
            normalize_spotify_url(i.query) for i in items if i.query.strip()
        }
        added = 0
        for q in parse_queries("\n".join(args.add)):
            norm = normalize_spotify_url(q)
            if norm not in existing_norm:
                existing_norm.add(norm)
                items.append(QueueItem(query=q, enabled=True))
                added += 1
        save_queue_items(items)
        print(f"Added {added} queue box(es) (total: {len(items)}).")
        return 0

    if args.remove:
        target = normalize_spotify_url(args.remove)
        before = len(items)
        items = [i for i in items if normalize_spotify_url(i.query) != target]
        if len(items) == before:
            print(f"No queue box matched '{args.remove}'.", file=sys.stderr)
            return 1
        save_queue_items(items)
        print(f"Removed matching queue box (remaining: {len(items)}).")
        return 0

    if args.download:
        queries = [i.query.strip() for i in items if i.enabled and i.query.strip()]
        if not queries:
            print("No enabled non-empty queue boxes to download.", file=sys.stderr)
            return 1
        cfg = load_config()
        runner = _make_cli_runner()
        summary = runner.run_download(queries, cfg)
        if summary.error_message:
            print(f"Error: {summary.error_message}", file=sys.stderr)
            return 1
        _update_failed_queue_after_run(summary, cfg)
        append_history(
            DownloadHistoryEntry(
                timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                action="CLI Queue",
                queries=queries,
                destination=cfg.destination_dir,
                succeeded_count=summary.succeeded_count,
                skipped_count=summary.skipped_count,
                recovered_count=summary.recovered_on_retry_count,
                failed_count=len(summary.remaining_failed),
                cancelled=summary.cancelled,
                sample_tracks=summary.succeeded_items[:10],
            )
        )
        print(
            f"\nQueue Summary: {summary.succeeded_count} downloaded, "
            f"{summary.skipped_count} skipped, "
            f"{summary.recovered_on_retry_count} recovered, "
            f"{len(summary.remaining_failed)} failed."
        )
        return 0 if not summary.remaining_failed else 2

    if not items:
        print("No queue boxes saved yet.")
        return 0

    print(f"Saved queue boxes ({len(items)}):")
    for idx, item in enumerate(items, start=1):
        _kind, badge = classify_query(item.query)
        mark = "x" if item.enabled else " "
        print(f"  {idx:2d}. [{mark}] [{badge}] {item.query or '(empty)'}")
    return 0


def _cmd_history(args: argparse.Namespace) -> int:
    ensure_dirs()
    if args.clear:
        clear_history()
        print("Cleared download history.")
        return 0

    entries = load_history()
    if not entries:
        print("No download history recorded yet.")
        return 0

    print(f"Download History ({len(entries)} entries):")
    for entry in entries[:25]:
        print(
            f"  {entry.timestamp} | {entry.action:12s} | "
            f"{entry.succeeded_count} dl, {entry.skipped_count} skip, "
            f"{entry.recovered_count} rec, {entry.failed_count} fail | "
            f"{', '.join(entry.queries[:2])}"
        )
    return 0


def _cmd_library(args: argparse.Namespace) -> int:
    cfg = load_config()
    target = args.destination_dir or cfg.destination_dir
    stats = scan_music_library(target)
    if not stats.exists:
        print(f"Destination folder not found: {target}", file=sys.stderr)
        return 1

    fmt_summary = ", ".join(
        f"{k.upper()}: {v}"
        for k, v in sorted(stats.by_format.items(), key=lambda kv: (-kv[1], kv[0]))
    ) or "None"
    print(f"Music Library: {target}")
    print(f"  Audio Tracks : {stats.total_files}")
    print(f"  Total Size   : {stats.formatted_size()}")
    print(f"  Subfolders   : {stats.total_folders}")
    print(f"  Lyrics (.lrc): {stats.lrc_count}")
    print(f"  Formats      : {fmt_summary}")
    return 0


def _cmd_ai(args: argparse.Namespace) -> int:
    ensure_dirs()
    cfg = load_config()
    if args.backend:
        cfg.ai_backend = args.backend
    if args.model:
        cfg.ai_model = args.model
    if args.match_library:
        cfg.ai_match_library = True

    prompt_text = " ".join(args.prompt).strip()
    result = ask_ai_for_songs(
        user_request=prompt_text,
        cfg=cfg,
        count=args.count,
        on_status=lambda st: print(f"==> {st}", flush=True),
    )
    if result.error_message:
        print(f"Error: {result.error_message}", file=sys.stderr)
        return 1

    print(
        f"\nAI ({result.model_used or result.backend_used}) picked {len(result.picks)} song(s):"
    )
    for idx, p in enumerate(result.picks, start=1):
        why = f" — {p.reason}" if p.reason else ""
        print(f"  {idx:2d}. {p.query}{why}")

    queries = [p.query for p in result.picks if p.query]
    if args.add_boxes and queries:
        items = load_queue_items()
        existing = {normalize_spotify_url(i.query) for i in items if i.query.strip()}
        added = 0
        for q in queries:
            norm = normalize_spotify_url(q)
            if norm not in existing:
                existing.add(norm)
                items.append(QueueItem(query=q, enabled=True))
                added += 1
        save_queue_items(items)
        print(f"Added {added} AI pick(s) to queue boxes.")

    if args.download and queries:
        runner = _make_cli_runner()
        summary = runner.run_download(queries, cfg)
        if summary.error_message:
            print(f"Error: {summary.error_message}", file=sys.stderr)
            return 1
        _update_failed_queue_after_run(summary, cfg)
        append_history(
            DownloadHistoryEntry(
                timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                action="CLI AI Pick",
                queries=queries,
                destination=cfg.destination_dir,
                succeeded_count=summary.succeeded_count,
                skipped_count=summary.skipped_count,
                recovered_count=summary.recovered_on_retry_count,
                failed_count=len(summary.remaining_failed),
                cancelled=summary.cancelled,
                sample_tracks=summary.succeeded_items[:10],
            )
        )
        print(
            f"\nAI Download Summary: {summary.succeeded_count} downloaded, "
            f"{summary.skipped_count} skipped, "
            f"{summary.recovered_on_retry_count} recovered, "
            f"{len(summary.remaining_failed)} failed."
        )
        return 0 if not summary.remaining_failed else 2

    return 0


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
    if args.command == "queue":
        return _cmd_queue(args)
    if args.command == "history":
        return _cmd_history(args)
    if args.command == "library":
        return _cmd_library(args)
    if args.command == "ai":
        return _cmd_ai(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
