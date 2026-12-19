"""CLI and GUI entry point for GitHub Uploader."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from . import __version__
from .config import ConfigManager
from .git_engine import UploadRequest, build_preview_commands, execute_upload
from .github_api import GitHubClient
from .recommender import recommend_repo_setup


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
        "--folder",
        action="append",
        default=[],
        help="Folder to upload (can be passed multiple times). Defaults to configured source folders.",
    )
    parser.add_argument("--repo", default="", help="Target GitHub repository URL or owner/repo.")
    parser.add_argument("--branch", default="", help="Target branch (default: main).")
    parser.add_argument("--message", default="first commit", help="Git commit message.")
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
    return parser


def _run_cli(args: argparse.Namespace) -> int:
    cfg_mgr = ConfigManager()
    cfg = cfg_mgr.config
    folders = [Path(f) for f in args.folder] if args.folder else [Path(f) for f in cfg.source_folders]

    rec = recommend_repo_setup(folders, include_deb_files=cfg.include_deb_files)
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

    token = cfg_mgr.get_token()
    target_url = args.repo or cfg.selected_repo_url
    if args.create_repo:
        if not token:
            print("Error: --create-repo requires a saved GitHub API token.", file=sys.stderr)
            return 1
        info = GitHubClient(token=token).create_repository(
            rec.repo_name,
            description=rec.description,
            private=rec.private,
            auto_init=False,
            topics=rec.topics,
        )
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
        token=token,
        dry_run=args.dry_run,
        exclude_env_files=cfg.exclude_env_files,
        generate_env_guide=cfg.exclude_env_files,
    )
    if args.dry_run:
        for cmd in build_preview_commands(req):
            print(cmd)
        return 0

    res = execute_upload(req, log=print)
    print(res.message)
    return 0 if res.success else 1


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.cli or args.recommend or args.dry_run:
        return _run_cli(args)

    from .ui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
