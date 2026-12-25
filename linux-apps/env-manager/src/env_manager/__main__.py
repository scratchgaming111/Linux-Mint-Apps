"""CLI & GUI entry point for Env Manager."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from . import cli
from .store import EnvStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="env-manager",
        description="Centralized API key & .env manager for Linux projects.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", help="Show vault location, secret backend, and linked profiles")

    p_list = sub.add_parser("list", help="List stored keys (masked by default)")
    p_list.add_argument("--profile", help="Profile name (defaults to global)")
    p_list.add_argument("--show-values", action="store_true", help="Print unmasked values")

    p_set = sub.add_parser("set", help="Set a key in global vault or a profile (use '-' to read stdin)")
    p_set.add_argument("key")
    p_set.add_argument("value")
    p_set.add_argument("--profile", help="Target profile name (defaults to global)")
    p_set.add_argument("--provider", default="auto", help="Provider hint for testing")
    p_set.add_argument("--description", default="", help="Optional description")

    p_get = sub.add_parser("get", help="Print a single stored key value")
    p_get.add_argument("key")
    p_get.add_argument("--profile", help="Profile name")

    p_del = sub.add_parser("delete", help="Delete a stored key")
    p_del.add_argument("key")
    p_del.add_argument("--profile", help="Profile name")

    p_imp = sub.add_parser("import", help="Import keys from a .env or .env.example file")
    p_imp.add_argument("path")
    p_imp.add_argument("--profile", help="Target profile (defaults to global)")
    p_imp.add_argument("--no-overwrite", action="store_true", help="Keep existing keys")

    p_impt = sub.add_parser("import-text", help="Import pasted multi-line .env text from stdin")
    p_impt.add_argument("--profile", help="Target profile (defaults to global)")
    p_impt.add_argument("--no-overwrite", action="store_true", help="Keep existing keys")
    p_impt.add_argument(
        "--allow-blank-overwrite",
        action="store_true",
        help="Allow blank KEY= entries to overwrite existing non-empty values",
    )
    p_impt.add_argument(
        "--no-link-globals",
        action="store_true",
        help="Do not link blank keys that exist in global vault when importing into a profile",
    )

    p_prof = sub.add_parser("create-profile", help="Create or update a project profile")
    p_prof.add_argument("name")
    p_prof.add_argument("--folder", help="Linked project folder path")
    p_prof.add_argument("--link-mode", choices=("symlink", "write"), default="symlink")
    p_prof.add_argument("--include-all-globals", action="store_true")

    p_sync = sub.add_parser("sync", help="Generate/sync managed .env file to linked project(s)")
    p_sync.add_argument("profile", nargs="?", help="Profile name to sync")
    p_sync.add_argument("--all", action="store_true", help="Sync all profiles")

    p_exp = sub.add_parser("export", help="Print shell-quoted export lines")
    p_exp.add_argument("profile", nargs="?", help="Profile name (defaults to global)")

    p_run = sub.add_parser("run", help="Run a command with vault keys injected into its environment")
    p_run.add_argument("--profile", help="Profile name (defaults to global)")
    p_run.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to execute after --")

    p_test = sub.add_parser("test", help="Test one or all API keys live")
    p_test.add_argument("key", nargs="?", help="Key name to test")
    p_test.add_argument("--profile", help="Profile name (defaults to global)")
    p_test.add_argument("--provider", default="auto", help="Override provider")
    p_test.add_argument("--url", default="", help="Custom URL template (use {KEY})")
    p_test.add_argument("--all", action="store_true", help="Test all keys in scope")

    p_scan = sub.add_parser("scan", help="Scan a directory for .env and .env.example files")
    p_scan.add_argument("folder", nargs="?", default="/home/linux/Projects")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        from .gui import run_gui

        return run_gui()

    store = EnvStore()
    if args.command == "status":
        return cli.cmd_status(store)
    if args.command == "list":
        return cli.cmd_list(store, profile=args.profile, show_values=args.show_values)
    if args.command == "set":
        return cli.cmd_set(
            store,
            args.key,
            args.value,
            profile=args.profile,
            provider=args.provider,
            description=args.description,
        )
    if args.command == "get":
        return cli.cmd_get(store, args.key, profile=args.profile)
    if args.command == "delete":
        return cli.cmd_delete(store, args.key, profile=args.profile)
    if args.command == "import":
        return cli.cmd_import(store, args.path, profile=args.profile, overwrite=not args.no_overwrite)
    if args.command == "import-text":
        return cli.cmd_import_text(
            store,
            profile=args.profile,
            overwrite=not args.no_overwrite,
            preserve_existing_on_blank=not args.allow_blank_overwrite,
            link_matching_globals=not args.no_link_globals,
        )
    if args.command == "create-profile":
        return cli.cmd_create_profile(
            store,
            args.name,
            folder=args.folder,
            link_mode=args.link_mode,
            include_all_globals=args.include_all_globals,
        )
    if args.command == "sync":
        return cli.cmd_sync(store, profile=args.profile, sync_all=args.all)
    if args.command == "export":
        return cli.cmd_export(store, profile=args.profile)
    if args.command == "run":
        return cli.cmd_run(store, args.cmd, profile=args.profile)
    if args.command == "test":
        return cli.cmd_test(
            store,
            key=args.key,
            profile=args.profile,
            provider=args.provider,
            custom_url=args.url,
            test_all=args.all,
        )
    if args.command == "scan":
        return cli.cmd_scan(args.folder)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
