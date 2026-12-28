"""CLI and GUI entry point for GitHub Uploader."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

from . import __version__
from .config import ConfigManager
from .git_engine import (
    EmailPrivacyError,
    RemoteRejectedError,
    UploadError,
    UploadRequest,
    build_preview_commands,
    execute_upload,
)
from .github_api import GitHubApiError, GitHubClient, parse_github_link
from .recommender import recommend_repo_setup
from .releases import sync_new_version_releases


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="github-uploader",
        description="Upload local projects and folders to GitHub via GUI or CLI.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run headless CLI upload instead of launching the desktop GUI.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print current auth mode, folders, saved repos, and system git diagnostics.",
    )
    parser.add_argument(
        "--list-repos",
        action="store_true",
        help="List GitHub repositories accessible to the saved API token.",
    )
    parser.add_argument(
        "--folder",
        action="append",
        default=[],
        help="Folder to upload (can be passed multiple times). Defaults to configured source folders.",
    )
    parser.add_argument("--repo", default="", help="Target GitHub repository URL or owner/repo.")
    parser.add_argument("--branch", default="", help="Target branch (default: configured branch / main).")
    parser.add_argument("--message", default="first commit", help="Git commit message.")
    parser.add_argument(
        "--pull-rebase",
        action="store_true",
        help="Fetch and rebase onto remote branch before pushing if it already exists.",
    )
    parser.add_argument(
        "--mirror-local",
        action="store_true",
        help="Match the remote branch to your local folder state (applies deletions while preserving commit history).",
    )
    parser.add_argument(
        "--include-deb",
        action="store_true",
        help="Include *.deb build packages instead of ignoring them.",
    )
    parser.add_argument(
        "--no-env-exclude",
        action="store_true",
        help="Do not automatically exclude .env files or generate ENV_SETUP.md.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print commands without modifying or pushing.")
    parser.add_argument(
        "--recommend",
        action="store_true",
        help="Analyze folders and print recommended GitHub repository settings.",
    )
    parser.add_argument(
        "--create-repo",
        action="store_true",
        help="Create the target repository on GitHub using recommendations before pushing.",
    )
    parser.add_argument(
        "--sync-releases",
        action="store_true",
        help="Create GitHub Releases and upload built dist/*.deb packages for any new versions.",
    )
    parser.add_argument(
        "--no-releases",
        action="store_true",
        help="Skip automatic GitHub Release uploads during --cli upload.",
    )
    return parser


def _print_status(cfg_mgr: ConfigManager) -> int:
    cfg = cfg_mgr.config
    token, source = cfg_mgr.resolve_token()
    backend = "libsecret keyring" if cfg_mgr.secrets.keyring_available else "local config (0600)"
    print(f"GitHub Uploader v{__version__}")
    print(f"Config Path   : {cfg_mgr.config_path}")
    print(
        f"Auth Mode     : {cfg.auth_mode} | Token: {'active' if token else 'none'} "
        f"(source={source}, fallback_backend={backend})"
    )
    if cfg.github_username:
        print(f"GitHub User   : @{cfg.github_username} (noreply: {cfg.github_noreply_email or 'unknown'})")
    print(f"Git Identity  : {cfg.git_user_name or '(unset)'} <{cfg.git_user_email or '(unset)'}>")
    print(f"Default Branch: {cfg.default_branch} | Exclude .env: {cfg.exclude_env_files} | Include .deb: {cfg.include_deb_files}")
    print(f"Source Folders ({len(cfg.source_folders)}):")
    for folder in cfg.source_folders:
        exists = "ok" if Path(folder).is_dir() else "missing"
        print(f"  - {folder} [{exists}]")
    print(f"Saved Repos ({len(cfg.saved_repos)}):")
    for repo in cfg.saved_repos:
        print(f"  - {repo.name or repo.url}: {repo.url}")
    ssh_keys = list((Path.home() / ".ssh").glob("*.pub")) if (Path.home() / ".ssh").is_dir() else []
    print(f"System Tools  : git={'yes' if shutil.which('git') else 'no'} | gh={'yes' if shutil.which('gh') else 'no'} | ssh_pub_keys={len(ssh_keys)}")
    return 0


def _run_cli(args: argparse.Namespace, cfg_mgr: ConfigManager | None = None) -> int:
    cfg_mgr = cfg_mgr or ConfigManager()
    cfg = cfg_mgr.config

    if args.status:
        return _print_status(cfg_mgr)

    token = cfg_mgr.get_token()
    if args.list_repos:
        if not token:
            print("Error: --list-repos requires a saved GitHub API token.", file=sys.stderr)
            return 1
        try:
            repos = GitHubClient(token=token).list_repositories(limit=200)
        except GitHubApiError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        for repo in repos:
            vis = "private" if repo.private else "public"
            print(f"- {repo.full_name} [{vis}] ({repo.default_branch}) {repo.clone_url}")
        print(f"Total: {len(repos)} repository(ies)")
        return 0

    folders = [Path(f) for f in args.folder] if args.folder else [Path(f) for f in cfg.source_folders]
    include_deb = bool(args.include_deb or cfg.include_deb_files)
    exclude_env = False if args.no_env_exclude else cfg.exclude_env_files

    rec = recommend_repo_setup(folders, include_deb_files=include_deb)
    if args.recommend:
        print(f"Recommended Repo Name : {rec.repo_name}")
        print(f"Recommended Visibility: {'Private' if rec.private else 'Public'}")
        print(f"Recommended Branch    : {rec.branch}")
        print(f"Recommended Preset    : {rec.gitignore_preset}")
        print(f"Description           : {rec.description}")
        print(f"Topics                : {', '.join(rec.topics)}")
        for line in rec.rationale:
            print(f"  - {line}")
        for warn in rec.warnings:
            print(f"  ! {warn}")
        return 0

    if args.sync_releases:
        target_url = args.repo or cfg.selected_repo_url
        if not token:
            print("Error: --sync-releases requires GITHUB_TOKEN or a saved API token.", file=sys.stderr)
            return 1
        try:
            parsed = parse_github_link(target_url)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        rel_summary = sync_new_version_releases(
            GitHubClient(token=token),
            parsed.owner,
            parsed.repo,
            folders,
            target_branch=args.branch or cfg.default_branch,
            dry_run=bool(args.dry_run),
            log=print,
        )
        return 0 if rel_summary.ok else 1

    target_url = args.repo or cfg.selected_repo_url
    if args.create_repo and not args.dry_run:
        if not token:
            print("Error: --create-repo requires a saved GitHub API token.", file=sys.stderr)
            return 1
        try:
            info = GitHubClient(token=token).create_repository(
                rec.repo_name,
                description=rec.description,
                private=rec.private,
                auto_init=False,
                topics=rec.topics,
            )
        except GitHubApiError as exc:
            print(f"Error creating repository: {exc}", file=sys.stderr)
            return 1
        target_url = info.clone_url
        print(f"Created repository: {info.html_url}")

    req = UploadRequest(
        selected_folders=folders,
        remote_url=target_url,
        repo_name=rec.repo_name,
        branch=args.branch or cfg.default_branch,
        commit_message=args.message,
        create_readme=cfg.auto_create_readme,
        readme_content=rec.readme_content,
        apply_gitignore=cfg.auto_apply_gitignore,
        gitignore_content=rec.gitignore_content,
        git_user_name=cfg.git_user_name,
        git_user_email=cfg.git_user_email,
        github_username=cfg.github_username,
        token="" if cfg.auth_mode == "system_git" else token,
        pull_if_remote_exists=bool(args.pull_rebase or args.mirror_local),
        sync_mode="mirror" if args.mirror_local else "preserve",
        dry_run=args.dry_run,
        exclude_env_files=exclude_env,
        generate_env_guide=exclude_env,
    )
    if args.dry_run:
        for cmd in build_preview_commands(req):
            print(cmd)
        return 0

    try:
        res = execute_upload(req, log=print)
    except EmailPrivacyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        if cfg.github_noreply_email:
            print(f"Tip: Set git user.email to {cfg.github_noreply_email} and amend unpushed commits.", file=sys.stderr)
        return 1
    except RemoteRejectedError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        print("Tip: Re-run with --mirror-local (applies deletions) or --pull-rebase (keeps remote-only files).", file=sys.stderr)
        return 1
    except UploadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(res.message)
    if res.success and token and cfg.auto_upload_releases and not args.no_releases:
        try:
            parsed = parse_github_link(target_url)
            rel_summary = sync_new_version_releases(
                GitHubClient(token=token),
                parsed.owner,
                parsed.repo,
                folders,
                target_branch=req.branch,
                log=print,
            )
            if not rel_summary.ok:
                print(f"Warning: {rel_summary.format_summary()}", file=sys.stderr)
        except ValueError:
            pass
    return 0 if res.success else 1


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if (
        args.cli
        or args.recommend
        or args.dry_run
        or args.status
        or args.list_repos
        or args.create_repo
        or args.sync_releases
    ):
        return _run_cli(args)

    from .ui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
