"""Git initialization, multi-folder staging sync, and secure push engine."""

from __future__ import annotations

import codecs
from dataclasses import dataclass, field
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import tempfile
import threading
from typing import Callable

from .config import default_staging_root, redact_secrets
from .github_api import parse_github_link
from .recommender import (
    ENV_GUIDE_FILENAME,
    ENV_GUIDE_MARKER,
    EnvFileEntry,
    build_env_guide_markdown,
    collect_env_entries,
    is_env_secret_file,
)

LogCallback = Callable[[str], None]


@dataclass
class UploadRequest:
    """All inputs needed to initialize, commit, and push folders to GitHub."""

    selected_folders: list[Path]
    remote_url: str
    repo_name: str = ""
    branch: str = "main"
    commit_message: str = "first commit"
    mode: str = "auto"  # "auto" | "direct" | "staging"
    create_readme: bool = True
    readme_content: str = ""
    apply_gitignore: bool = True
    gitignore_content: str = ""
    git_user_name: str = ""
    git_user_email: str = ""
    github_username: str = ""
    token: str = ""
    pull_if_remote_exists: bool = False
    sync_mode: str = "preserve"  # "preserve" | "mirror"
    dry_run: bool = False
    staging_root: Path | None = None
    exclude_env_files: bool = True
    generate_env_guide: bool = True


@dataclass
class UploadResult:
    """Outcome summary of an upload run."""

    success: bool
    workspace_dir: Path
    used_staging: bool
    committed: bool
    pushed: bool
    message: str
    commands_run: list[str] = field(default_factory=list)


class UploadError(RuntimeError):
    """Raised when git preparation or push fails."""


class EmailPrivacyError(UploadError):
    """Raised when GitHub rejects push due to GH007 private email restrictions."""

    def __init__(self, message: str, workspace_dir: Path, current_email: str = "") -> None:
        super().__init__(message)
        self.workspace_dir = workspace_dir
        self.current_email = current_email


class RemoteRejectedError(UploadError):
    """Raised when git push is rejected because the remote branch has commits not present locally."""

    def __init__(
        self,
        message: str,
        workspace_dir: Path,
        branch: str,
        remote_url: str,
        used_staging: bool = False,
    ) -> None:
        super().__init__(message)
        self.workspace_dir = workspace_dir
        self.branch = branch
        self.remote_url = remote_url
        self.used_staging = used_staging


def resolve_upload_strategy(request: UploadRequest) -> tuple[bool, Path]:
    """Return (use_staging, workspace_dir) for the upload request."""
    folders = [p.expanduser().resolve() for p in request.selected_folders]
    if not folders:
        raise UploadError("Select at least one folder to upload.")
    for folder in folders:
        if not folder.is_dir():
            raise UploadError(f"Selected folder does not exist: {folder}")

    if request.mode == "direct":
        if len(folders) > 1:
            raise UploadError("Direct in-place mode supports 1 folder; use Auto or Combined Staging for multiple folders.")
        return False, folders[0]

    use_staging = request.mode == "staging" or len(folders) > 1
    if not use_staging:
        return False, folders[0]

    root = request.staging_root or default_staging_root()
    try:
        parsed = parse_github_link(request.remote_url)
        slug = f"{parsed.owner}_{parsed.repo}"
    except ValueError:
        slug = request.repo_name or "staging_repo"
    return True, root / slug


def build_preview_commands(request: UploadRequest) -> list[str]:
    """Return human-readable git setup commands equivalent to the configured upload."""
    repo_title = request.repo_name.strip()
    if not repo_title:
        try:
            repo_title = parse_github_link(request.remote_url).repo
        except ValueError:
            repo_title = request.selected_folders[0].name if request.selected_folders else "Linux-Mint-Apps"

    branch = request.branch.strip() or "main"
    commit_msg = (request.commit_message.strip() or "first commit").replace('"', '\\"')
    remote_url = request.remote_url.strip() or "https://github.com/OWNER/REPO.git"

    cmds: list[str] = []
    if request.create_readme:
        cmds.append(f'echo "# {repo_title}" >> README.md')
    cmds.extend([
        "git init",
        "git add .",
        f'git commit -m "{commit_msg}"',
        f"git branch -M {branch}",
        f"git remote add origin {remote_url}",
        f"git push -u origin {branch}",
    ])
    return cmds


class _AskPassContext:
    """Context manager creating a temporary executable GIT_ASKPASS script."""

    def __init__(self, username: str, token: str) -> None:
        self.username = username or "x-access-token"
        self.token = token
        self._dir: tempfile.TemporaryDirectory[str] | None = None
        self.script_path: Path | None = None

    def __enter__(self) -> dict[str, str]:
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        if not self.token:
            return env

        self._dir = tempfile.TemporaryDirectory(prefix="ghu_askpass_")
        script = Path(self._dir.name) / "askpass.sh"
        script.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            '  *Username*|*username*) printf "%s\\n" "$GHU_USERNAME" ;;\n'
            '  *) printf "%s\\n" "$GHU_TOKEN" ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        os.chmod(script, 0o700)
        self.script_path = script
        env["GIT_ASKPASS"] = str(script)
        env["GHU_USERNAME"] = self.username
        env["GHU_TOKEN"] = self.token
        return env

    def __exit__(self, *_args: object) -> None:
        if self._dir is not None:
            self._dir.cleanup()


def _resolve_staging_targets(folders: list[Path]) -> list[tuple[Path, str]]:
    """Resolve collision-free subfolder names inside the combined staging directory."""
    target_names: list[tuple[Path, str]] = []
    used: set[str] = set()
    for folder in folders:
        name = folder.name
        if name in used:
            name = f"{folder.parent.name}_{folder.name}"
        used.add(name)
        target_names.append((folder, name))
    return target_names


def _sync_folders_into_staging(
    folders: list[Path],
    staging_dir: Path,
    *,
    include_gitignore_ignores: bool,
    exclude_env_files: bool = True,
    log: LogCallback,
) -> None:
    """Mirror selected source folders into staging_dir/<folder.name> without nested .git or .env."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    preserved = {".git", "README.md", ".gitignore", ENV_GUIDE_FILENAME}

    target_names = _resolve_staging_targets(folders)
    desired_names = {name for _, name in target_names}

    for existing in list(staging_dir.iterdir()):
        if existing.name in preserved:
            continue
        if existing.name not in desired_names:
            if existing.is_dir():
                shutil.rmtree(existing)
            else:
                existing.unlink()

    skip_dirs = {".git", "__pycache__", ".venv", "venv", ".pytest_cache", "node_modules"}
    if include_gitignore_ignores:
        skip_dirs.add("build")

    def _ignore_entries(directory: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        for name in names:
            if name in skip_dirs:
                ignored.add(name)
            elif exclude_env_files and is_env_secret_file(name):
                ignored.add(name)
                log(f"Excluded env file from staging: {Path(directory) / name}")
        return ignored

    for src_folder, target_name in target_names:
        dest_folder = staging_dir / target_name
        if dest_folder.exists():
            shutil.rmtree(dest_folder)
        log(f"Staging {src_folder} -> {dest_folder}")
        shutil.copytree(
            src_folder,
            dest_folder,
            symlinks=True,
            ignore=_ignore_entries,
        )


def _run_git(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    token: str,
    log: LogCallback,
    cancel_event: threading.Event | None = None,
    check: bool = True,
) -> tuple[int, str]:
    cmd = ["git", *args]
    log("$ " + redact_secrets(" ".join(cmd), token))
    with subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
    ) as proc:
        lines: list[str] = []
        assert proc.stdout is not None
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        pending = ""

        def _emit_chunk(text_chunk: str, *, flush: bool = False) -> None:
            nonlocal pending
            pending += text_chunk.replace("\r\n", "\n").replace("\r", "\n")
            while "\n" in pending:
                raw_line, pending = pending.split("\n", 1)
                cleaned = redact_secrets(raw_line, token)
                lines.append(cleaned)
                log(f"  {cleaned}")
            if flush and pending:
                cleaned = redact_secrets(pending, token)
                pending = ""
                lines.append(cleaned)
                log(f"  {cleaned}")

        sel = selectors.DefaultSelector()
        sel.register(proc.stdout, selectors.EVENT_READ)
        fd = proc.stdout.fileno()
        try:
            while True:
                if cancel_event and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    raise UploadError("Upload cancelled by user.")

                events = sel.select(timeout=0.1)
                if not events:
                    continue
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                _emit_chunk(decoder.decode(chunk))
        finally:
            sel.close()

        _emit_chunk(decoder.decode(b"", final=True), flush=True)
        rc = proc.wait()
    output = "\n".join(lines)
    if check and rc != 0:
        raise UploadError(f"git {' '.join(args)} failed (exit {rc}): {output}")
    return rc, output


def _ensure_git_identity(
    workspace: Path,
    request: UploadRequest,
    env: dict[str, str],
    log: LogCallback,
) -> str:
    rc_name, out_name = _run_git(
        ["config", "--local", "--get", "user.name"], cwd=workspace, env=env, token=request.token, log=lambda _m: None, check=False
    )
    rc_email, out_email = _run_git(
        ["config", "--local", "--get", "user.email"], cwd=workspace, env=env, token=request.token, log=lambda _m: None, check=False
    )
    desired_name = request.git_user_name.strip() or request.github_username.strip()
    if desired_name:
        if rc_name != 0 or out_name.strip() != desired_name:
            _run_git(["config", "user.name", desired_name], cwd=workspace, env=env, token=request.token, log=log)
    else:
        rc_gname, out_gname = _run_git(
            ["config", "--get", "user.name"], cwd=workspace, env=env, token=request.token, log=lambda _m: None, check=False
        )
        if rc_gname != 0 or not out_gname.strip():
            _run_git(["config", "user.name", "Linux User"], cwd=workspace, env=env, token=request.token, log=log)

    desired_email = request.git_user_email.strip()
    if desired_email:
        if rc_email != 0 or out_email.strip() != desired_email:
            _run_git(["config", "user.email", desired_email], cwd=workspace, env=env, token=request.token, log=log)
        return desired_email

    rc_gemail, out_gemail = _run_git(
        ["config", "--get", "user.email"], cwd=workspace, env=env, token=request.token, log=lambda _m: None, check=False
    )
    if rc_gemail != 0 or not out_gemail.strip():
        user = request.github_username.strip() or "linux"
        fallback = f"{user}@users.noreply.github.com"
        _run_git(["config", "user.email", fallback], cwd=workspace, env=env, token=request.token, log=log)
        return fallback
    return out_gemail.strip()


def amend_unpushed_commits_author(
    workspace: Path,
    *,
    name: str,
    email: str,
    branch: str = "main",
    log: LogCallback | None = None,
) -> int:
    """Update local git author and rewrite unpushed commits on the branch to use the new email."""
    emit = log or (lambda _m: None)
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    if name.strip():
        _run_git(["config", "user.name", name.strip()], cwd=workspace, env=env, token="", log=emit)
    _run_git(["config", "user.email", email.strip()], cwd=workspace, env=env, token="", log=emit)

    rc_up, _ = _run_git(
        ["rev-parse", "--verify", f"origin/{branch}"],
        cwd=workspace,
        env=env,
        token="",
        log=lambda _m: None,
        check=False,
    )
    rev_range = f"origin/{branch}..HEAD" if rc_up == 0 else "HEAD"
    rc_cnt, out_cnt = _run_git(
        ["rev-list", "--count", rev_range],
        cwd=workspace,
        env=env,
        token="",
        log=lambda _m: None,
        check=False,
    )
    count = int(out_cnt.strip()) if rc_cnt == 0 and out_cnt.strip().isdigit() else 0
    if count == 0:
        return 0
    if count == 1:
        _run_git(
            ["commit", "--amend", "--reset-author", "--no-edit"],
            cwd=workspace,
            env=env,
            token="",
            log=emit,
        )
        return 1

    if rc_up == 0:
        _run_git(
            ["rebase", f"origin/{branch}", "--exec", "git commit --amend --reset-author --no-edit"],
            cwd=workspace,
            env=env,
            token="",
            log=emit,
        )
    else:
        _run_git(
            ["rebase", "--root", "--exec", "git commit --amend --reset-author --no-edit"],
            cwd=workspace,
            env=env,
            token="",
            log=emit,
        )
    return count


def _is_non_fast_forward_rejection(push_out: str) -> bool:
    """Return True if git push failed because the remote branch contains unpulled commits."""
    lower = push_out.lower()
    if "[rejected]" not in lower:
        return False
    return any(
        marker in lower
        for marker in (
            "fetch first",
            "non-fast-forward",
            "tip of your current branch is behind",
            "remote contains work that you do not",
        )
    )


def _commit_message_for_head(
    workspace: Path,
    *,
    env: dict[str, str],
    token: str,
    fallback: str = "sync local changes",
) -> str:
    """Read the commit message of HEAD, or return fallback if unavailable."""
    rc, out = _run_git(
        ["log", "-1", "--format=%B", "HEAD"],
        cwd=workspace,
        env=env,
        token=token,
        log=lambda _m: None,
        check=False,
    )
    msg = out.strip() if rc == 0 else ""
    return msg or fallback


def _create_commit_on_parent(
    workspace: Path,
    *,
    tree_sha: str,
    parent_ref: str,
    message: str,
    env: dict[str, str],
    token: str,
    log: LogCallback,
    cancel_event: threading.Event | None = None,
) -> str:
    """Create a commit object with tree_sha and single parent_ref, returning its SHA."""
    proc = subprocess.run(
        ["git", "commit-tree", tree_sha, "-p", parent_ref, "-F", "-"],
        cwd=str(workspace),
        env=env,
        input=message.rstrip("\n") + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    if cancel_event and cancel_event.is_set():
        raise UploadError("Upload cancelled by user.")
    if proc.returncode != 0:
        err = redact_secrets((proc.stderr or proc.stdout or "").strip(), token)
        raise UploadError(f"git commit-tree failed (exit {proc.returncode}): {err}")
    commit_sha = proc.stdout.strip()
    log(f"Created commit {commit_sha[:9]} on top of {parent_ref}.")
    return commit_sha


def _build_overlay_tree(
    workspace: Path,
    *,
    base_ref: str,
    overlay_ref: str,
    env: dict[str, str],
    token: str,
) -> str:
    """Overlay overlay_ref entries onto base_ref, letting overlay win on type/dir/file conflicts."""

    def _ls_tree(ref: str) -> dict[bytes, tuple[bytes, bytes, bytes]]:
        proc = subprocess.run(
            ["git", "ls-tree", "-r", "-z", ref],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            err = redact_secrets(proc.stderr.decode("utf-8", errors="replace").strip(), token)
            raise UploadError(f"git ls-tree {ref} failed (exit {proc.returncode}): {err}")
        entries: dict[bytes, tuple[bytes, bytes, bytes]] = {}
        for rec in proc.stdout.split(b"\0"):
            if not rec or b"\t" not in rec:
                continue
            meta, path = rec.split(b"\t", 1)
            parts = meta.split(b" ")
            if len(parts) != 3:
                continue
            entries[path] = (parts[0], parts[1], parts[2])
        return entries

    base_entries = _ls_tree(base_ref)
    overlay_entries = _ls_tree(overlay_ref)

    overlay_paths = set(overlay_entries)
    overlay_parent_dirs: set[bytes] = set()
    for p in overlay_paths:
        idx = p.find(b"/")
        while idx != -1:
            overlay_parent_dirs.add(p[:idx])
            idx = p.find(b"/", idx + 1)

    merged: dict[bytes, tuple[bytes, bytes, bytes]] = {}
    for bpath, bval in base_entries.items():
        if bpath in overlay_paths or bpath in overlay_parent_dirs:
            continue
        # Drop remote children when overlay replaces a directory with a file/symlink/gitlink.
        blocked = False
        idx = bpath.find(b"/")
        while idx != -1:
            if bpath[:idx] in overlay_paths:
                blocked = True
                break
            idx = bpath.find(b"/", idx + 1)
        if not blocked:
            merged[bpath] = bval
    merged.update(overlay_entries)

    index_lines = b"".join(
        mode + b" " + sha + b"\t" + path + b"\0"
        for path, (mode, _otype, sha) in sorted(merged.items())
    )
    with tempfile.TemporaryDirectory(prefix="ghu_idx_") as tmpdir:
        idx_env = env.copy()
        idx_env["GIT_INDEX_FILE"] = str(Path(tmpdir) / "index")
        upd = subprocess.run(
            ["git", "update-index", "-z", "--index-info"],
            cwd=str(workspace),
            env=idx_env,
            input=index_lines,
            capture_output=True,
            check=False,
        )
        if upd.returncode != 0:
            err = redact_secrets(upd.stderr.decode("utf-8", errors="replace").strip(), token)
            raise UploadError(f"git update-index failed (exit {upd.returncode}): {err}")
        wt = subprocess.run(
            ["git", "write-tree"],
            cwd=str(workspace),
            env=idx_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if wt.returncode != 0:
            err = redact_secrets((wt.stderr or wt.stdout or "").strip(), token)
            raise UploadError(f"git write-tree failed (exit {wt.returncode}): {err}")
        return wt.stdout.strip()


def _sync_remote_branch_in_env(
    workspace: Path,
    *,
    branch: str,
    env: dict[str, str],
    token: str,
    log: LogCallback,
    sync_mode: str = "preserve",
    commit_message: str = "",
    cancel_event: threading.Event | None = None,
) -> bool:
    """Fetch origin/<branch> and sync local commits onto it using 'preserve' or 'mirror' mode."""
    rc_ls, out_ls = _run_git(
        ["ls-remote", "--heads", "origin", branch],
        cwd=workspace,
        env=env,
        token=token,
        log=log,
        cancel_event=cancel_event,
        check=False,
    )
    if rc_ls != 0 or not out_ls.strip():
        return False

    _run_git(
        ["fetch", "origin", branch],
        cwd=workspace,
        env=env,
        token=token,
        log=log,
        cancel_event=cancel_event,
    )

    remote_ref = f"origin/{branch}"
    rc_remote_ref, _ = _run_git(
        ["rev-parse", "--verify", remote_ref],
        cwd=workspace,
        env=env,
        token=token,
        log=lambda _m: None,
        check=False,
    )
    if rc_remote_ref != 0:
        return False

    rc_head, _ = _run_git(
        ["rev-parse", "--verify", "HEAD"],
        cwd=workspace,
        env=env,
        token=token,
        log=lambda _m: None,
        check=False,
    )
    if rc_head != 0:
        _run_git(
            ["checkout", "-B", branch, remote_ref],
            cwd=workspace,
            env=env,
            token=token,
            log=log,
            cancel_event=cancel_event,
        )
        return True

    rc_anc, _ = _run_git(
        ["merge-base", "--is-ancestor", remote_ref, "HEAD"],
        cwd=workspace,
        env=env,
        token=token,
        log=lambda _m: None,
        check=False,
    )
    if rc_anc == 0:
        log(f"Local {branch} already includes {remote_ref}.")
        return False

    if sync_mode == "mirror":
        rc_tree, tree_sha = _run_git(
            ["rev-parse", "HEAD^{tree}"],
            cwd=workspace,
            env=env,
            token=token,
            log=lambda _m: None,
            check=False,
        )
        if rc_tree != 0 or not tree_sha.strip():
            raise UploadError(f"Failed to read local HEAD tree: {tree_sha}")
        msg = commit_message.strip() or _commit_message_for_head(
            workspace, env=env, token=token, fallback="sync local folder"
        )
        log(
            f"Mirroring local folder state onto {remote_ref} "
            "(preserves remote commit history and applies local deletions)..."
        )
        new_commit = _create_commit_on_parent(
            workspace,
            tree_sha=tree_sha.strip(),
            parent_ref=remote_ref,
            message=msg,
            env=env,
            token=token,
            log=log,
            cancel_event=cancel_event,
        )
        _run_git(
            ["reset", "--soft", new_commit],
            cwd=workspace,
            env=env,
            token=token,
            log=log,
            cancel_event=cancel_event,
        )
        return True

    rc_base, _ = _run_git(
        ["merge-base", "HEAD", remote_ref],
        cwd=workspace,
        env=env,
        token=token,
        log=lambda _m: None,
        check=False,
    )
    if rc_base == 0:
        rebase_args = ["rebase", remote_ref]
    else:
        # Fresh local `git init` against an existing remote has no common ancestor;
        # `-X theirs` keeps local files on add/add collisions while preserving remote-only files.
        log(
            f"Local history and {remote_ref} have unrelated roots; "
            f"rebasing local commits onto {remote_ref}..."
        )
        rebase_args = ["rebase", "-X", "theirs", remote_ref]

    rc_reb, out_reb = _run_git(
        rebase_args,
        cwd=workspace,
        env=env,
        token=token,
        log=log,
        cancel_event=cancel_event,
        check=False,
    )
    if rc_reb != 0:
        _run_git(
            ["rebase", "--abort"],
            cwd=workspace,
            env=env,
            token=token,
            log=lambda _m: None,
            check=False,
        )
        if rc_base != 0:
            # Unrelated-history typechange (symlink vs file), dir/file, or gitlink conflicts
            # cannot be auto-resolved by `rebase -X theirs`. Overlay local tree onto remote.
            log(
                f"Rebase hit non-text conflict(s) (e.g. symlink/file typechange); "
                f"overlaying local files onto {remote_ref} while preserving remote-only files..."
            )
            overlay_tree = _build_overlay_tree(
                workspace,
                base_ref=remote_ref,
                overlay_ref="HEAD",
                env=env,
                token=token,
            )
            msg = commit_message.strip() or _commit_message_for_head(
                workspace, env=env, token=token, fallback="sync local folder"
            )
            new_commit = _create_commit_on_parent(
                workspace,
                tree_sha=overlay_tree,
                parent_ref=remote_ref,
                message=msg,
                env=env,
                token=token,
                log=log,
                cancel_event=cancel_event,
            )
            _run_git(
                ["checkout", "-B", branch, new_commit],
                cwd=workspace,
                env=env,
                token=token,
                log=log,
                cancel_event=cancel_event,
            )
            return True

        raise UploadError(
            f"Failed to rebase local commits onto {remote_ref} (rebase aborted): {out_reb}"
        )
    return True


def _push_with_error_handling(
    workspace: Path,
    *,
    branch: str,
    remote_url: str,
    used_staging: bool,
    active_email: str,
    env: dict[str, str],
    token: str,
    log: LogCallback,
    cancel_event: threading.Event | None = None,
) -> None:
    """Push branch to origin and translate known GitHub rejection modes into typed errors."""
    rc_push, push_out = _run_git(
        ["push", "-u", "origin", branch],
        cwd=workspace,
        env=env,
        token=token,
        log=log,
        cancel_event=cancel_event,
        check=False,
    )
    if rc_push == 0:
        return
    if "GH007" in push_out or "email privacy restrictions" in push_out.lower():
        raise EmailPrivacyError(
            "GitHub rejected the push (GH007) because the commit author email is private.",
            workspace_dir=workspace,
            current_email=active_email,
        )
    if _is_non_fast_forward_rejection(push_out):
        raise RemoteRejectedError(
            f"Remote branch '{branch}' contains commits not present locally (fetch first / non-fast-forward).",
            workspace_dir=workspace,
            branch=branch,
            remote_url=remote_url,
            used_staging=used_staging,
        )
    raise UploadError(f"git push -u origin {branch} failed (exit {rc_push}): {push_out}")


def sync_and_push_branch(
    workspace: Path,
    *,
    remote_url: str,
    branch: str = "main",
    github_username: str = "",
    token: str = "",
    used_staging: bool = False,
    sync_mode: str = "preserve",
    commit_message: str = "",
    log: LogCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> UploadResult:
    """Fetch remote branch, sync local commits onto it ('preserve' or 'mirror'), and push."""
    emit = log or (lambda _m: None)
    commands_run: list[str] = []
    with _AskPassContext(github_username, token) as env:
        rc_email, out_email = _run_git(
            ["config", "--get", "user.email"],
            cwd=workspace,
            env=env,
            token=token,
            log=lambda _m: None,
            check=False,
        )
        active_email = out_email.strip() if rc_email == 0 else ""

        if _sync_remote_branch_in_env(
            workspace,
            branch=branch,
            env=env,
            token=token,
            log=emit,
            sync_mode=sync_mode,
            commit_message=commit_message,
            cancel_event=cancel_event,
        ):
            if sync_mode == "mirror":
                commands_run.append(f"git commit-tree HEAD^{{tree}} -p origin/{branch}")
            else:
                commands_run.append(f"git pull --rebase origin {branch}")

        _push_with_error_handling(
            workspace,
            branch=branch,
            remote_url=remote_url,
            used_staging=used_staging,
            active_email=active_email,
            env=env,
            token=token,
            log=emit,
            cancel_event=cancel_event,
        )
        commands_run.append(f"git push -u origin {branch}")

    return UploadResult(
        success=True,
        workspace_dir=workspace,
        used_staging=used_staging,
        committed=False,
        pushed=True,
        message=f"Successfully synced with origin/{branch} and pushed to {remote_url} ({branch}).",
        commands_run=commands_run,
    )


def _ensure_env_gitignore_rules(
    workspace: Path,
    env_entries: list[EnvFileEntry],
    log: LogCallback,
) -> None:
    """Ensure workspace .gitignore contains patterns ignoring all discovered .env files."""
    if not env_entries:
        return

    needed_patterns: list[str] = []
    for entry in env_entries:
        name = entry.repo_rel_path.name
        if name == ".env":
            for pat in (".env",):
                if pat not in needed_patterns:
                    needed_patterns.append(pat)
        elif name.startswith(".env."):
            for pat in (".env.*", "!.env.example", "!.env.sample", "!.env.template"):
                if pat not in needed_patterns:
                    needed_patterns.append(pat)
        elif name.endswith(".env"):
            if "*.env" not in needed_patterns:
                needed_patterns.append("*.env")

    if not needed_patterns:
        return

    gitignore_path = workspace / ".gitignore"
    existing_text = gitignore_path.read_text(encoding="utf-8", errors="ignore") if gitignore_path.exists() else ""
    existing_rules = {
        line.strip()
        for line in existing_text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    if ".env.*" in existing_rules and any(entry.example_rel_path is not None for entry in env_entries):
        for pat in ("!.env.example", "!.env.sample", "!.env.template"):
            if pat not in needed_patterns:
                needed_patterns.append(pat)

    missing = [pat for pat in needed_patterns if pat not in existing_rules]
    if not missing:
        return

    addition = "\n".join(["# Excluded .env files (GitHub Uploader)", *missing]) + "\n"
    if existing_text:
        sep = "" if existing_text.endswith("\n") else "\n"
        new_text = f"{existing_text}{sep}\n{addition}"
        action = "Updated"
    else:
        new_text = addition
        action = "Created"
    gitignore_path.write_text(new_text, encoding="utf-8")
    log(f"{action} {gitignore_path} to ignore .env file(s): {', '.join(missing)}")


def _write_env_guide(
    workspace: Path,
    env_entries: list[EnvFileEntry],
    *,
    repo_title: str,
    used_staging: bool,
    log: LogCallback,
) -> None:
    """Create or update ENV_SETUP.md documenting excluded .env files without secret values."""
    guide_path = workspace / ENV_GUIDE_FILENAME
    if not env_entries:
        if used_staging and guide_path.is_file():
            try:
                if guide_path.read_text(encoding="utf-8", errors="ignore").startswith(ENV_GUIDE_MARKER):
                    guide_path.unlink()
            except OSError:
                pass
        return

    content = build_env_guide_markdown(env_entries, repo_name=repo_title)
    if guide_path.exists():
        try:
            existing = guide_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            existing = ""
        if not existing.startswith(ENV_GUIDE_MARKER):
            log(f"Preserving existing custom {guide_path}")
            return
        if existing == content:
            return
        guide_path.write_text(content, encoding="utf-8")
        log(f"Updated {guide_path} for {len(env_entries)} excluded .env file(s)")
        return

    guide_path.write_text(content, encoding="utf-8")
    log(f"Created {guide_path} for {len(env_entries)} excluded .env file(s)")


def _untrack_env_files_in_index(
    workspace: Path,
    env_entries: list[EnvFileEntry],
    *,
    env: dict[str, str],
    token: str,
    log: LogCallback,
    cancel_event: threading.Event | None = None,
) -> None:
    """Remove any tracked .env files from git index without deleting local files on disk."""
    if not env_entries:
        return
    rel_paths = [entry.repo_rel_path.as_posix() for entry in env_entries]
    rc_ls, tracked_out = _run_git(
        ["ls-files", "--", *rel_paths],
        cwd=workspace,
        env=env,
        token=token,
        log=lambda _m: None,
        cancel_event=cancel_event,
        check=False,
    )
    if rc_ls != 0 or not tracked_out.strip():
        return
    tracked = [line.strip() for line in tracked_out.splitlines() if line.strip()]
    if not tracked:
        return
    _run_git(
        ["rm", "--cached", "--ignore-unmatch", "--", *tracked],
        cwd=workspace,
        env=env,
        token=token,
        log=log,
        cancel_event=cancel_event,
    )
    log(f"Excluded tracked .env file(s) from upload (kept locally): {', '.join(tracked)}")


def execute_upload(
    request: UploadRequest,
    *,
    log: LogCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> UploadResult:
    """Initialize repository, prepare files, commit changes, configure remote, and push."""
    emit = log or (lambda _msg: None)
    if not request.remote_url.strip():
        raise UploadError("Target GitHub repository URL is required.")

    # Normalize remote URL if it's a GitHub URL/slug; keep local bare paths for testing!
    remote_url = request.remote_url.strip()
    if "github.com" in remote_url or ("/" in remote_url and not Path(remote_url).exists() and "://" not in remote_url and not remote_url.startswith("git@")):
        parsed = parse_github_link(remote_url)
        remote_url = parsed.ssh_url if remote_url.startswith("git@") else parsed.https_url
        repo_title = request.repo_name.strip() or parsed.repo
    else:
        repo_title = request.repo_name.strip() or Path(remote_url).stem

    use_staging, workspace = resolve_upload_strategy(request)
    branch = request.branch.strip() or "main"
    commit_msg = request.commit_message.strip() or "first commit"
    commands_run: list[str] = []
    resolved_folders = [p.expanduser().resolve() for p in request.selected_folders]

    env_entries: list[EnvFileEntry] = []
    if request.exclude_env_files:
        if use_staging:
            targets = _resolve_staging_targets(resolved_folders)
            env_entries = collect_env_entries(
                [f for f, _ in targets],
                target_names=[name for _, name in targets],
            )
        else:
            env_entries = collect_env_entries(resolved_folders)

    emit(f"Preparing upload ({'Combined Staging' if use_staging else 'Direct In-Place'}) in {workspace}")
    if request.dry_run:
        preview = build_preview_commands(request)
        for cmd in preview:
            emit(f"[DRY RUN] {cmd}")
        if request.exclude_env_files and env_entries:
            names = ", ".join(e.repo_rel_path.as_posix() for e in env_entries)
            emit(f"[DRY RUN] Will exclude/ignore .env file(s): {names}")
            if request.generate_env_guide:
                emit(f"[DRY RUN] Will generate {workspace / ENV_GUIDE_FILENAME}")
        return UploadResult(
            success=True,
            workspace_dir=workspace,
            used_staging=use_staging,
            committed=False,
            pushed=False,
            message="Dry run completed. No changes were committed or pushed.",
            commands_run=preview,
        )

    if use_staging:
        _sync_folders_into_staging(
            resolved_folders,
            workspace,
            include_gitignore_ignores=request.apply_gitignore,
            exclude_env_files=request.exclude_env_files,
            log=emit,
        )

    # Create or append README.md if requested and missing
    readme_path = workspace / "README.md"
    if request.create_readme and not readme_path.exists():
        content = request.readme_content.strip() or f"# {repo_title}"
        readme_path.write_text(content + "\n", encoding="utf-8")
        emit(f"Created {readme_path}")
        commands_run.append(f'echo "# {repo_title}" >> README.md')

    # Create .gitignore if requested and missing
    gitignore_path = workspace / ".gitignore"
    if request.apply_gitignore and request.gitignore_content.strip() and not gitignore_path.exists():
        gitignore_path.write_text(request.gitignore_content, encoding="utf-8")
        emit(f"Created {gitignore_path}")

    if request.exclude_env_files:
        _ensure_env_gitignore_rules(workspace, env_entries, emit)
        if request.generate_env_guide:
            _write_env_guide(
                workspace,
                env_entries,
                repo_title=repo_title,
                used_staging=use_staging,
                log=emit,
            )

    with _AskPassContext(request.github_username, request.token) as env:
        if not (workspace / ".git").exists():
            _run_git(
                ["-c", f"init.defaultBranch={branch}", "init"],
                cwd=workspace,
                env=env,
                token=request.token,
                log=emit,
                cancel_event=cancel_event,
            )
            commands_run.append("git init")

        active_email = _ensure_git_identity(workspace, request, env, emit)

        if request.exclude_env_files:
            _untrack_env_files_in_index(
                workspace,
                env_entries,
                env=env,
                token=request.token,
                log=emit,
                cancel_event=cancel_event,
            )

        # Stage all files while ensuring nested .git dirs don't sneak in as gitlinks
        _run_git(["add", "-A"], cwd=workspace, env=env, token=request.token, log=emit, cancel_event=cancel_event)
        commands_run.append("git add -A")

        if request.exclude_env_files:
            _untrack_env_files_in_index(
                workspace,
                env_entries,
                env=env,
                token=request.token,
                log=emit,
                cancel_event=cancel_event,
            )

        # Check if anything is staged or if repo has no commits yet
        rc_diff, _ = _run_git(
            ["diff", "--cached", "--quiet"],
            cwd=workspace,
            env=env,
            token=request.token,
            log=lambda _m: None,
            check=False,
        )
        committed = False
        if rc_diff != 0:
            _run_git(
                ["commit", "-m", commit_msg],
                cwd=workspace,
                env=env,
                token=request.token,
                log=emit,
                cancel_event=cancel_event,
            )
            commands_run.append(f'git commit -m "{commit_msg}"')
            committed = True
        else:
            emit("Working tree has no new staged changes to commit.")

        _run_git(
            ["branch", "-M", branch],
            cwd=workspace,
            env=env,
            token=request.token,
            log=emit,
            cancel_event=cancel_event,
        )
        commands_run.append(f"git branch -M {branch}")

        # Configure origin without ever embedding tokens in remote URL
        rc_remote, existing_origin = _run_git(
            ["remote", "get-url", "origin"],
            cwd=workspace,
            env=env,
            token=request.token,
            log=lambda _m: None,
            check=False,
        )
        if rc_remote == 0:
            if existing_origin.strip() != remote_url:
                _run_git(
                    ["remote", "set-url", "origin", remote_url],
                    cwd=workspace,
                    env=env,
                    token=request.token,
                    log=emit,
                    cancel_event=cancel_event,
                )
                commands_run.append(f"git remote set-url origin {remote_url}")
        else:
            _run_git(
                ["remote", "add", "origin", remote_url],
                cwd=workspace,
                env=env,
                token=request.token,
                log=emit,
                cancel_event=cancel_event,
            )
            commands_run.append(f"git remote add origin {remote_url}")

        if request.pull_if_remote_exists:
            if _sync_remote_branch_in_env(
                workspace,
                branch=branch,
                env=env,
                token=request.token,
                log=emit,
                sync_mode=request.sync_mode,
                commit_message=commit_msg,
                cancel_event=cancel_event,
            ):
                if request.sync_mode == "mirror":
                    commands_run.append(f"git commit-tree HEAD^{{tree}} -p origin/{branch}")
                else:
                    commands_run.append(f"git pull --rebase origin {branch}")

        _push_with_error_handling(
            workspace,
            branch=branch,
            remote_url=remote_url,
            used_staging=use_staging,
            active_email=active_email,
            env=env,
            token=request.token,
            log=emit,
            cancel_event=cancel_event,
        )
        commands_run.append(f"git push -u origin {branch}")

    return UploadResult(
        success=True,
        workspace_dir=workspace,
        used_staging=use_staging,
        committed=committed,
        pushed=True,
        message=f"Successfully pushed to {remote_url} ({branch}).",
        commands_run=commands_run,
    )
