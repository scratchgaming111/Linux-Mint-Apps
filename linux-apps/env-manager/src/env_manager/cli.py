"""Headless CLI commands for Env Manager."""

from __future__ import annotations

import getpass
import os
from pathlib import Path
import subprocess
import sys

from . import __version__
from .env_io import mask_value, render_shell_exports, scan_env_files
from .store import EnvStore
from .testers import detect_provider, test_api_key


def cmd_status(store: EnvStore) -> int:
    print(f"Env Manager v{__version__}")
    print(f"Vault Dir     : {store.config_dir}")
    print(f"Generated Dir : {store.generated_dir}")
    print(f"Secret Backend: {store.storage_backend_label}")
    print(f"Global Keys   : {len(store.global_keys)}")
    print(f"Profiles      : {len(store.profiles)}")
    for name, prof in sorted(store.profiles.items()):
        link = prof.project_dir or "(unlinked)"
        print(
            f"  - {name} [{prof.link_mode}] -> {link} "
            f"(globals={len(prof.global_keys)}{' +all' if prof.include_all_globals else ''}, "
            f"overrides={len(prof.override_keys)})"
        )
    return 0


def cmd_list(store: EnvStore, *, profile: str | None = None, show_values: bool = False) -> int:
    try:
        values = store.resolve_env(profile)
    except KeyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    scope_label = f"profile '{profile}'" if profile else "global"
    if not values:
        print(f"No keys stored in {scope_label}.")
        return 0
    print(f"Keys in {scope_label} ({len(values)}):")
    for key, val in values.items():
        display = val if show_values else mask_value(val)
        prov = detect_provider(key)
        print(f"  {key} = {display}  [{prov}]")
    return 0


def cmd_set(
    store: EnvStore,
    key: str,
    value: str,
    *,
    profile: str | None = None,
    provider: str = "auto",
    description: str = "",
) -> int:
    if value == "-":
        value = getpass.getpass(f"Value for {key}: ") if sys.stdin.isatty() else sys.stdin.read().rstrip("\n")
    try:
        meta = store.set_key(key, value, profile=profile, provider=provider, description=description)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    scope = f"profile '{profile}'" if profile else "global"
    print(f"Saved {meta.name} in {scope} (backend={meta.stored_in}).")
    return 0


def cmd_get(store: EnvStore, key: str, *, profile: str | None = None) -> int:
    val = store.get_key(key, profile=profile)
    if not val:
        return 1
    print(val)
    return 0


def cmd_delete(store: EnvStore, key: str, *, profile: str | None = None) -> int:
    ok = store.delete_key(key, profile=profile)
    if not ok:
        print(f"Key '{key}' not found.", file=sys.stderr)
        return 1
    print(f"Deleted '{key}'.")
    return 0


def cmd_import(store: EnvStore, env_path: str, *, profile: str | None = None, overwrite: bool = True) -> int:
    path = Path(env_path).expanduser()
    if not path.is_file():
        print(f"ERROR: File not found: {path}", file=sys.stderr)
        return 1
    keys = store.import_env_file(path, profile=profile, overwrite=overwrite)
    scope = f"profile '{profile}'" if profile else "global"
    print(f"Imported {len(keys)} key(s) into {scope}: {', '.join(keys) or '(none)'}")
    return 0


def cmd_import_text(
    store: EnvStore,
    *,
    profile: str | None = None,
    overwrite: bool = True,
    preserve_existing_on_blank: bool = True,
    link_matching_globals: bool = True,
    raw_text: str | None = None,
) -> int:
    if raw_text is None:
        if sys.stdin.isatty():
            print("Paste .env text below, then press Ctrl-D to import:")
        raw_text = sys.stdin.read()
    summary = store.import_env_text(
        raw_text,
        profile=profile,
        overwrite=overwrite,
        preserve_existing_on_blank=preserve_existing_on_blank,
        link_matching_globals=link_matching_globals,
    )
    scope = f"profile '{profile}'" if profile else "global"
    print(
        f"Imported into {scope}: "
        f"{len(summary.added)} added, {len(summary.updated)} updated, "
        f"{len(summary.linked_globals)} linked from global, {len(summary.skipped)} kept/skipped"
        + (f", {summary.ignored_lines} ignored line(s)" if summary.ignored_lines else "")
        + "."
    )
    if summary.added:
        print(f"  Added   : {', '.join(summary.added)}")
    if summary.updated:
        print(f"  Updated : {', '.join(summary.updated)}")
    if summary.linked_globals:
        print(f"  Linked  : {', '.join(summary.linked_globals)}")
    if summary.skipped:
        print(f"  Skipped : {', '.join(summary.skipped)}")
    return 0


def cmd_create_profile(
    store: EnvStore,
    name: str,
    *,
    folder: str | None = None,
    link_mode: str = "symlink",
    include_all_globals: bool = False,
) -> int:
    prof = store.ensure_profile(
        name,
        project_dir=folder,
        link_mode=link_mode,
        include_all_globals=include_all_globals,
    )
    print(f"Saved profile '{prof.name}' (mode={prof.link_mode}, folder={prof.project_dir or 'unlinked'}).")
    return 0


def cmd_sync(store: EnvStore, *, profile: str | None = None, sync_all: bool = False) -> int:
    names = sorted(store.profiles) if sync_all else ([profile] if profile else [])
    if not names:
        print("Specify a profile name or --all.", file=sys.stderr)
        return 1
    for name in names:
        try:
            res = store.sync_profile(name)
        except Exception as exc:
            print(f"ERROR syncing '{name}': {exc}", file=sys.stderr)
            return 1
        extra = " (.gitignore updated)" if res.gitignore_updated else ""
        print(f"[OK] {res.message}{extra}")
    return 0


def cmd_export(store: EnvStore, *, profile: str | None = None) -> int:
    try:
        values = store.resolve_env(profile)
    except KeyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(render_shell_exports(values))
    return 0


def cmd_run(store: EnvStore, command: list[str], *, profile: str | None = None) -> int:
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("ERROR: Provide a command after --", file=sys.stderr)
        return 1
    try:
        values = store.resolve_env(profile)
    except KeyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    env = os.environ.copy()
    env.update(values)
    proc = subprocess.run(command, env=env, check=False)
    return proc.returncode


def cmd_test(
    store: EnvStore,
    *,
    key: str | None = None,
    profile: str | None = None,
    provider: str = "auto",
    custom_url: str = "",
    test_all: bool = False,
) -> int:
    try:
        values = store.resolve_env(profile)
    except KeyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if key and not test_all:
        val = values.get(key)
        if val is None:
            print(f"ERROR: Key '{key}' not found.", file=sys.stderr)
            return 1
        items = [(key, val)]
    else:
        items = list(values.items())

    if not items:
        print("No keys to test.")
        return 0

    all_ok = True
    for k, v in items:
        meta = (
            store.profiles[profile].override_keys.get(k)
            if profile and profile in store.profiles
            else None
        ) or store.global_keys.get(k)
        eff_provider = provider if provider != "auto" else (meta.provider if meta else "auto")
        res = test_api_key(k, v, provider=eff_provider, custom_url=custom_url)
        badge = "OK" if res.ok else "FAIL"
        timing = f" ({res.latency_ms}ms)" if res.latency_ms else ""
        print(f"[{badge}] {res.key_name} [{res.provider}]{timing}: {res.message}")
        if not res.ok:
            all_ok = False
    return 0 if all_ok else 1


def cmd_scan(root_dir: str) -> int:
    root = Path(root_dir).expanduser()
    items = scan_env_files(root)
    if not items:
        print(f"No .env or .env.example files found under {root}.")
        return 0
    for entry in items:
        kind = "template" if entry.is_template else "env"
        keys = ", ".join(entry.key_names) if entry.key_names else "(empty)"
        print(f"[{kind}] {entry.path} -> {keys}")
    return 0
