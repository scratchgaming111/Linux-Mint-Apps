"""Comprehensive unit and integration tests for GitHub Uploader."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from github_uploader.config import (
    ConfigManager,
    DEFAULT_PROJECTS_DIR,
    DEFAULT_PROVIDED_REPOS,
    SavedRepo,
    redact_secrets,
)
from github_uploader.git_engine import (
    RemoteRejectedError,
    UploadError,
    UploadRequest,
    _run_git,
    amend_unpushed_commits_author,
    build_preview_commands,
    execute_upload,
    sync_and_push_branch,
)
from github_uploader.github_api import (
    GitHubApiError,
    GitHubClient,
    ReleaseInfo,
    parse_github_link,
    sanitize_repo_name,
)
from github_uploader.releases import (
    discover_deb_releases,
    parse_deb_filename,
    sync_new_version_releases,
)
from github_uploader.recommender import (
    ENV_GUIDE_FILENAME,
    inspect_folder,
    is_env_secret_file,
    recommend_repo_setup,
)


class TestConfigManager(unittest.TestCase):
    def test_default_location_can_be_removed_and_restored_and_other_folders_added(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            other_dir = Path(tmp) / "other-apps"
            other_dir.mkdir()

            mgr = ConfigManager(config_path=cfg_path, allow_keyring=False)
            self.assertEqual(mgr.config.source_folders, [DEFAULT_PROJECTS_DIR])
            self.assertEqual(
                mgr.config.saved_repos[0].url,
                DEFAULT_PROVIDED_REPOS[0]["url"],
            )

            # Include another folder
            self.assertTrue(mgr.add_source_folder(str(other_dir)))
            self.assertIn(str(other_dir.resolve()), mgr.config.source_folders)

            # Remove default /home/linux/Projects location
            self.assertTrue(mgr.remove_source_folder(DEFAULT_PROJECTS_DIR))
            self.assertNotIn(DEFAULT_PROJECTS_DIR, mgr.config.source_folders)

            # Reload from disk and verify removal persists!
            mgr_reloaded = ConfigManager(config_path=cfg_path, allow_keyring=False)
            self.assertEqual(mgr_reloaded.config.source_folders, [str(other_dir.resolve())])

            # Restore default location
            self.assertTrue(mgr_reloaded.restore_default_folder())
            self.assertEqual(mgr_reloaded.config.source_folders[0], DEFAULT_PROJECTS_DIR)

    def test_token_fallback_saves_0600_and_redacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            mgr = ConfigManager(config_path=cfg_path, allow_keyring=False, allow_external_env=False)
            storage = mgr.set_token("ghp_superSecret123456789")
            self.assertEqual(storage, "config")
            self.assertEqual(mgr.get_token(), "ghp_superSecret123456789")
            mode = stat.S_IMODE(os.stat(cfg_path).st_mode)
            self.assertEqual(mode, 0o600)

            masked = redact_secrets("push using ghp_superSecret123456789 ok", "ghp_superSecret123456789")
            self.assertNotIn("ghp_superSecret123456789", masked)
            self.assertIn("***TOKEN***", masked)

            # Ensure refresh tokens (ghr_) are also redacted
            masked_ghr = redact_secrets("refresh=ghr_abcDef123456")
            self.assertNotIn("ghr_abcDef123456", masked_ghr)
            self.assertIn("***TOKEN***", masked_ghr)

    def test_saved_repos_add_and_remove(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ConfigManager(config_path=Path(tmp) / "config.json", allow_keyring=False, allow_external_env=False)
            mgr.add_saved_repo(SavedRepo(name="demo", owner="u", url="https://github.com/u/demo.git"))
            self.assertEqual(len(mgr.config.saved_repos), 2)
            self.assertTrue(mgr.remove_saved_repo("https://github.com/u/demo.git"))
            self.assertEqual(len(mgr.config.saved_repos), 1)

    def test_github_token_priority_env_then_env_manager_then_fallback(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            mgr = ConfigManager(config_path=cfg_path, allow_keyring=False, allow_external_env=True)
            mgr.set_token("ghp_localFallback123")

            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("GITHUB_TOKEN", None)
                with patch("github_uploader.config._lookup_env_manager_token", return_value=""):
                    tok, src = mgr.resolve_token()
                    self.assertEqual((tok, src), ("ghp_localFallback123", "config"))

                with patch("github_uploader.config._lookup_env_manager_token", return_value="ghp_fromEnvManager456"):
                    tok, src = mgr.resolve_token()
                    self.assertEqual((tok, src), ("ghp_fromEnvManager456", "env-manager:GITHUB_TOKEN"))

                with patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_fromProcessEnv789"}):
                    tok, src = mgr.resolve_token()
                    self.assertEqual((tok, src), ("ghp_fromProcessEnv789", "env:GITHUB_TOKEN"))


class TestGitHubApiAndLinks(unittest.TestCase):
    def test_parse_github_link_variants(self) -> None:
        expected_https = "https://github.com/scratchgaming111/Linux-Mint-Apps.git"
        for raw in (
            "https://github.com/scratchgaming111/Linux-Mint-Apps.git",
            "https://github.com/scratchgaming111/Linux-Mint-Apps",
            "git@github.com:scratchgaming111/Linux-Mint-Apps.git",
            "scratchgaming111/Linux-Mint-Apps",
        ):
            parsed = parse_github_link(raw)
            self.assertEqual(parsed.owner, "scratchgaming111")
            self.assertEqual(parsed.repo, "Linux-Mint-Apps")
            self.assertEqual(parsed.https_url, expected_https)

        with self.assertRaises(ValueError):
            parse_github_link("https://example.com/not/github")

    def test_sanitize_repo_name(self) -> None:
        self.assertEqual(sanitize_repo_name(" My Cool App! "), "My-Cool-App")

    def test_client_verify_create_and_device_flow_mocked(self) -> None:
        session = MagicMock()

        def make_resp(status: int, payload: object, headers: dict[str, str] | None = None) -> MagicMock:
            r = MagicMock()
            r.status_code = status
            r.json.return_value = payload
            r.headers = headers or {}
            r.reason = "Error"
            r.text = str(payload)
            return r

        session.request.side_effect = [
            make_resp(
                200,
                {
                    "id": 98765,
                    "login": "scratchgaming111",
                    "name": "Linux User",
                    "email": None,
                    "html_url": "https://github.com/scratchgaming111",
                },
                {"X-OAuth-Scopes": "repo, read:user"},
            ),
            make_resp(
                201,
                {
                    "name": "Linux-Mint-Apps",
                    "full_name": "scratchgaming111/Linux-Mint-Apps",
                    "clone_url": "https://github.com/scratchgaming111/Linux-Mint-Apps.git",
                    "ssh_url": "git@github.com:scratchgaming111/Linux-Mint-Apps.git",
                    "html_url": "https://github.com/scratchgaming111/Linux-Mint-Apps",
                    "private": False,
                    "default_branch": "main",
                    "description": "Apps",
                    "size": 0,
                    "owner": {"login": "scratchgaming111"},
                },
            ),
            make_resp(200, {"names": ["linux-mint"]}),
            make_resp(404, {"message": "Not Found"}),
        ]

        client = GitHubClient(token="ghp_test123", session=session)
        user = client.verify_token()
        self.assertEqual(user.login, "scratchgaming111")
        self.assertEqual(user.user_id, 98765)
        self.assertEqual(user.noreply_email, "98765+scratchgaming111@users.noreply.github.com")
        self.assertEqual(user.email, "98765+scratchgaming111@users.noreply.github.com")
        self.assertEqual(user.scopes, ["repo", "read:user"])

        created = client.create_repository("Linux-Mint-Apps", description="Apps", topics=["linux-mint"])
        self.assertEqual(created.full_name, "scratchgaming111/Linux-Mint-Apps")
        self.assertTrue(created.is_empty)

        self.assertIsNone(client.inspect_repository("scratchgaming111", "MissingRepo"))

        # Device flow
        session.post.side_effect = [
            make_resp(
                200,
                {
                    "device_code": "dev_123",
                    "user_code": "ABCD-1234",
                    "verification_uri": "https://github.com/login/device",
                    "expires_in": 900,
                    "interval": 5,
                },
            ),
            make_resp(200, {"access_token": "gho_oauth_token"}),
        ]
        challenge = client.request_device_code("client_123")
        self.assertEqual(challenge.user_code, "ABCD-1234")
        status, tok, _ = client.poll_device_token("client_123", challenge.device_code)
        self.assertEqual(status, "authorized")
        self.assertEqual(tok, "gho_oauth_token")

        # Empty token error
        with self.assertRaises(GitHubApiError):
            GitHubClient(token="").verify_token()

    def test_list_repositories_paginates(self) -> None:
        session = MagicMock()

        def repo_item(n: int) -> dict[str, object]:
            return {
                "name": f"repo-{n}",
                "full_name": f"u/repo-{n}",
                "clone_url": f"https://github.com/u/repo-{n}.git",
                "ssh_url": f"git@github.com:u/repo-{n}.git",
                "html_url": f"https://github.com/u/repo-{n}",
                "private": False,
                "default_branch": "main",
                "description": "",
                "size": 1,
                "owner": {"login": "u"},
            }

        p1 = MagicMock(status_code=200, headers={}, reason="OK")
        p1.json.return_value = [repo_item(i) for i in range(100)]
        p2 = MagicMock(status_code=200, headers={}, reason="OK")
        p2.json.return_value = [repo_item(100), repo_item(101)]
        session.request.side_effect = [p1, p2]

        repos = GitHubClient(token="ghp_abc", session=session).list_repositories(limit=150)
        self.assertEqual(len(repos), 102)
        self.assertEqual(session.request.call_count, 2)
        self.assertEqual(session.request.call_args_list[1].kwargs["params"]["page"], 2)

    def test_cli_status_and_save_settings_preserves_oauth(self) -> None:
        import io
        from contextlib import redirect_stdout
        from github_uploader.__main__ import _build_parser, _run_cli

        with tempfile.TemporaryDirectory() as tmp:
            mgr = ConfigManager(config_path=Path(tmp) / "config.json", allow_keyring=False)
            mgr.config.auth_mode = "oauth"
            mgr.config.github_username = "tester"
            mgr.save()
            args = _build_parser().parse_args(["--status"])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = _run_cli(args, cfg_mgr=mgr)
            self.assertEqual(rc, 0)
            self.assertIn("Auth Mode     : oauth", buf.getvalue())
            self.assertIn("@tester", buf.getvalue())


class TestRecommender(unittest.TestCase):
    def test_collection_vs_single_project_recommendations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            projects_dir = Path(tmp) / "Projects"
            app1 = projects_dir / "deb-manager"
            (app1 / "packaging" / "DEBIAN").mkdir(parents=True)
            (app1 / "packaging" / "DEBIAN" / "control").write_text(
                "Package: deb-manager\nDescription: Local deb installer\n", encoding="utf-8"
            )
            (app1 / "main.py").write_text("print('hi')\n", encoding="utf-8")

            app2 = projects_dir / "ventoy-manager"
            (app2 / "packaging" / "DEBIAN").mkdir(parents=True)
            (app2 / "packaging" / "DEBIAN" / "control").write_text(
                "Package: ventoy-manager\nDescription: USB Ventoy manager\n", encoding="utf-8"
            )
            (app2 / "app.py").write_text("print('hi')\n", encoding="utf-8")

            rec_col = recommend_repo_setup([projects_dir], include_deb_files=False)
            self.assertTrue(rec_col.is_collection)
            self.assertEqual(rec_col.repo_name, "Linux-Mint-Apps")
            self.assertFalse(rec_col.private)
            self.assertIn("*.deb", rec_col.gitignore_content)
            self.assertIn("deb-manager", rec_col.readme_content)

            rec_single = recommend_repo_setup([app1], include_deb_files=True)
            self.assertFalse(rec_single.is_collection)
            self.assertEqual(rec_single.repo_name, "deb-manager")
            self.assertNotIn("\n*.deb\n", rec_single.gitignore_content)

            # Badge links and Version lines in README.md should be skipped in favor of real text.
            badged = projects_dir / "badged-app"
            badged.mkdir()
            (badged / "README.md").write_text(
                "# Badged App\n\n[![License](https://img.shields.io/badge/x-y.svg)](https://example.com)\n\n"
                "Version: `1.0.0`\n\nActual project description here.\n",
                encoding="utf-8",
            )
            self.assertEqual(inspect_folder(badged).description, "Actual project description here.")

    def test_inspect_folder_prunes_ignored_directories_and_skips_broken_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            (root / "node_modules" / "pkg").mkdir(parents=True)
            (root / "node_modules" / "pkg" / "secret.env").write_text("x=1\n", encoding="utf-8")
            (root / "node_modules" / "pkg" / ".env").write_text("SECRET=1\n", encoding="utf-8")
            (root / "sub" / ".git" / "objects").mkdir(parents=True)
            (root / "sub" / ".git" / "objects" / "blob").write_text("data", encoding="utf-8")
            (root / "main.py").write_text("print(1)\n", encoding="utf-8")
            (root / "broken_link").symlink_to(root / "does_not_exist")

            summary = inspect_folder(root)
            self.assertEqual(summary.file_count, 1)
            self.assertEqual(summary.sensitive_files, [])
            self.assertEqual(summary.nested_git_dirs, [root / "sub" / ".git"])


class TestGitUploadEngine(unittest.TestCase):
    def test_preview_commands_match_expected_sequence(self) -> None:
        req = UploadRequest(
            selected_folders=[Path("/home/linux/Projects")],
            remote_url="https://github.com/scratchgaming111/Linux-Mint-Apps.git",
            repo_name="Linux-Mint-Apps",
            branch="main",
            commit_message="first commit",
        )
        cmds = build_preview_commands(req)
        self.assertEqual(
            cmds,
            [
                'echo "# Linux-Mint-Apps" >> README.md',
                "git init",
                "git add .",
                'git commit -m "first commit"',
                "git branch -M main",
                "git remote add origin https://github.com/scratchgaming111/Linux-Mint-Apps.git",
                "git push -u origin main",
            ],
        )

    def test_direct_and_multi_folder_staging_push_to_local_bare_remote(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare_direct = root / "remote-direct.git"
            subprocess.run(["git", "init", "--bare", str(bare_direct)], check=True, stdout=subprocess.DEVNULL)

            proj_dir = root / "SingleApp"
            proj_dir.mkdir()
            (proj_dir / "hello.py").write_text("print('hello')\n", encoding="utf-8")

            req_direct = UploadRequest(
                selected_folders=[proj_dir],
                remote_url=str(bare_direct),
                repo_name="SingleApp",
                branch="main",
                commit_message="first commit",
                mode="direct",
                git_user_name="Tester",
                git_user_email="tester@example.com",
                token="ghp_secretNotStoredInGitConfig",
            )
            res = execute_upload(req_direct)
            self.assertTrue(res.success)
            self.assertTrue(res.committed)
            self.assertTrue(res.pushed)
            self.assertFalse(res.used_staging)
            self.assertTrue((proj_dir / "README.md").is_file())

            # Ensure token was NEVER written to .git/config
            git_cfg = (proj_dir / ".git" / "config").read_text(encoding="utf-8")
            self.assertNotIn("ghp_secretNotStoredInGitConfig", git_cfg)

            # Verify commit exists on bare remote main branch
            log_out = subprocess.check_output(
                ["git", "--git-dir", str(bare_direct), "log", "main", "--oneline"],
                text=True,
            )
            self.assertIn("first commit", log_out)

            # Now test multi-folder Combined Staging Repo (including extra folder)
            bare_multi = root / "remote-multi.git"
            subprocess.run(["git", "init", "--bare", str(bare_multi)], check=True, stdout=subprocess.DEVNULL)
            extra_dir = root / "ExtraTools"
            extra_dir.mkdir()
            (extra_dir / "tool.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            # Put a nested .git inside proj_dir to verify staging strips nested .git!
            staging_root = root / "staging"

            req_multi = UploadRequest(
                selected_folders=[proj_dir, extra_dir],
                remote_url=str(bare_multi),
                repo_name="Linux-Mint-Apps",
                branch="main",
                commit_message="first commit",
                mode="auto",
                git_user_name="Tester",
                git_user_email="tester@example.com",
                staging_root=staging_root,
            )
            res_multi = execute_upload(req_multi)
            self.assertTrue(res_multi.success)
            self.assertTrue(res_multi.used_staging)
            self.assertTrue((res_multi.workspace_dir / "SingleApp" / "hello.py").is_file())
            self.assertTrue((res_multi.workspace_dir / "ExtraTools" / "tool.sh").is_file())
            self.assertFalse((res_multi.workspace_dir / "SingleApp" / ".git").exists())

    def test_amend_unpushed_commits_author_rewrites_private_email(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            repo_dir.mkdir()
            subprocess.run(["git", "-c", "init.defaultBranch=main", "init"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.name", "Samuel Fei"], cwd=repo_dir, check=True)
            subprocess.run(["git", "config", "user.email", "private@example.com"], cwd=repo_dir, check=True)
            (repo_dir / "a.txt").write_text("1\n", encoding="utf-8")
            subprocess.run(["git", "add", "a.txt"], cwd=repo_dir, check=True)
            subprocess.run(["git", "commit", "-m", "first commit"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL)

            amended = amend_unpushed_commits_author(
                repo_dir,
                name="Samuel Fei",
                email="12345+scratchgaming111@users.noreply.github.com",
                branch="main",
            )
            self.assertEqual(amended, 1)
            author_email = subprocess.check_output(
                ["git", "log", "-n", "1", "--format=%ae"],
                cwd=repo_dir,
                text=True,
            ).strip()
            self.assertEqual(author_email, "12345+scratchgaming111@users.noreply.github.com")

    def test_remote_rejected_and_sync_and_push_unrelated_histories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, stdout=subprocess.DEVNULL)

            # Seed remote with initial repo contents (including a remote-only LICENSE file)
            seed = root / "seed"
            seed.mkdir()
            (seed / "LICENSE").write_text("MIT\n", encoding="utf-8")
            (seed / "app.py").write_text("print('v1')\n", encoding="utf-8")
            (seed / "README.md").write_text("# Apps\n", encoding="utf-8")
            execute_upload(
                UploadRequest(
                    selected_folders=[seed],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="remote init",
                    mode="direct",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                )
            )

            # Fresh local folder (no .git) with modified app.py and new tool.py
            local = root / "local"
            local.mkdir()
            (local / "app.py").write_text("print('v2')\n", encoding="utf-8")
            (local / "tool.py").write_text("print('new tool')\n", encoding="utf-8")
            (local / "README.md").write_text("# Apps\n", encoding="utf-8")

            req = UploadRequest(
                selected_folders=[local],
                remote_url=str(bare),
                branch="main",
                commit_message="first commit",
                mode="direct",
                git_user_name="Tester",
                git_user_email="tester@example.com",
                pull_if_remote_exists=False,
            )
            with self.assertRaises(RemoteRejectedError) as ctx:
                execute_upload(req)
            self.assertEqual(ctx.exception.workspace_dir, local.resolve())
            self.assertEqual(ctx.exception.branch, "main")

            res = sync_and_push_branch(
                ctx.exception.workspace_dir,
                remote_url=ctx.exception.remote_url,
                branch=ctx.exception.branch,
                used_staging=ctx.exception.used_staging,
            )
            self.assertTrue(res.pushed)
            self.assertTrue((local / "LICENSE").is_file())
            self.assertEqual((local / "app.py").read_text(encoding="utf-8"), "print('v2')\n")
            self.assertTrue((local / "tool.py").is_file())

            # Verify remote now has both commits linearly
            log_out = subprocess.check_output(
                ["git", "--git-dir", str(bare), "log", "main", "--oneline"],
                text=True,
            )
            self.assertIn("remote init", log_out)
            self.assertIn("first commit", log_out)

    def test_pull_if_remote_exists_handles_unrelated_histories_and_aborts_shared_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, stdout=subprocess.DEVNULL)

            seed = root / "seed"
            seed.mkdir()
            (seed / "shared.txt").write_text("v1\n", encoding="utf-8")
            (seed / "remote_only.txt").write_text("keep me\n", encoding="utf-8")
            execute_upload(
                UploadRequest(
                    selected_folders=[seed],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="seed",
                    mode="direct",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                )
            )

            # Unrelated fresh local repo with pull_if_remote_exists=True
            fresh = root / "fresh"
            fresh.mkdir()
            (fresh / "shared.txt").write_text("v2\n", encoding="utf-8")
            res = execute_upload(
                UploadRequest(
                    selected_folders=[fresh],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="local update",
                    mode="direct",
                    create_readme=False,
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                    pull_if_remote_exists=True,
                )
            )
            self.assertTrue(res.pushed)
            self.assertTrue((fresh / "remote_only.txt").is_file())
            self.assertEqual((fresh / "shared.txt").read_text(encoding="utf-8"), "v2\n")

            # Now create a genuine shared-history conflict: update seed (pulling first) and fresh on same line
            execute_upload(
                UploadRequest(
                    selected_folders=[seed],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="seed edit",
                    mode="direct",
                    create_readme=False,
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                    pull_if_remote_exists=True,
                )
            )
            # Change shared.txt on seed and push
            (seed / "shared.txt").write_text("seed_conflict\n", encoding="utf-8")
            execute_upload(
                UploadRequest(
                    selected_folders=[seed],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="seed conflict",
                    mode="direct",
                    create_readme=False,
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                    pull_if_remote_exists=True,
                )
            )
            # Conflicting edit in fresh (which shares history with bare)
            (fresh / "shared.txt").write_text("fresh_conflict\n", encoding="utf-8")
            with self.assertRaises(UploadError):
                execute_upload(
                    UploadRequest(
                        selected_folders=[fresh],
                        remote_url=str(bare),
                        branch="main",
                        commit_message="fresh conflict",
                        mode="direct",
                        create_readme=False,
                        git_user_name="Tester",
                        git_user_email="tester@example.com",
                        pull_if_remote_exists=True,
                    )
                )
            # Rebase must have been cleanly aborted
            self.assertFalse((fresh / ".git" / "rebase-merge").exists())

    def test_sync_mirror_local_deletes_removed_folder_and_preserves_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, stdout=subprocess.DEVNULL)

            # Seed remote with agy-autopilot, an app, and a symlink
            seed = root / "seed"
            (seed / "linux-apps" / "agy-autopilot").mkdir(parents=True)
            (seed / "linux-apps" / "agy-autopilot" / "main.py").write_text("old\n", encoding="utf-8")
            (seed / "linux-apps" / "keep-app").mkdir(parents=True)
            (seed / "linux-apps" / "keep-app" / "app.py").write_text("v1\n", encoding="utf-8")
            os.symlink("app.py", seed / "linux-apps" / "keep-app" / "link.py")
            execute_upload(
                UploadRequest(
                    selected_folders=[seed],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="remote init",
                    mode="direct",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                )
            )

            # Fresh local folder (no .git) with agy-autopilot removed, symlink replaced by regular file, and local .env
            local = root / "local"
            (local / "linux-apps" / "keep-app").mkdir(parents=True)
            (local / "linux-apps" / "keep-app" / "app.py").write_text("v2\n", encoding="utf-8")
            (local / "linux-apps" / "keep-app" / "link.py").write_text("regular\n", encoding="utf-8")
            (local / ".env").write_text("SECRET=123\n", encoding="utf-8")

            req = UploadRequest(
                selected_folders=[local],
                remote_url=str(bare),
                branch="main",
                commit_message="remove agy-autopilot",
                mode="direct",
                git_user_name="Tester",
                git_user_email="tester@example.com",
                pull_if_remote_exists=False,
            )
            with self.assertRaises(RemoteRejectedError) as ctx:
                execute_upload(req)

            res = sync_and_push_branch(
                ctx.exception.workspace_dir,
                remote_url=ctx.exception.remote_url,
                branch=ctx.exception.branch,
                sync_mode="mirror",
                commit_message="remove agy-autopilot",
            )
            self.assertTrue(res.pushed)
            # Local .env stays intact on disk and excluded from git
            self.assertEqual((local / ".env").read_text(encoding="utf-8"), "SECRET=123\n")

            remote_files = subprocess.check_output(
                ["git", "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "main"],
                text=True,
            ).splitlines()
            self.assertNotIn("linux-apps/agy-autopilot/main.py", remote_files)
            self.assertIn("linux-apps/keep-app/app.py", remote_files)
            self.assertIn("linux-apps/keep-app/link.py", remote_files)
            self.assertNotIn(".env", remote_files)

            link_entry = subprocess.check_output(
                ["git", "--git-dir", str(bare), "ls-tree", "main", "linux-apps/keep-app/link.py"],
                text=True,
            )
            self.assertTrue(link_entry.startswith("100644 blob "), link_entry)

            log_out = subprocess.check_output(
                ["git", "--git-dir", str(bare), "log", "main", "--oneline"],
                text=True,
            )
            self.assertIn("remote init", log_out)
            self.assertIn("remove agy-autopilot", log_out)

    def test_sync_preserve_unrelated_roots_resolves_typechange_and_keeps_remote_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, stdout=subprocess.DEVNULL)

            seed = root / "seed"
            (seed / "icons").mkdir(parents=True)
            (seed / "icons" / "target.svg").write_text("<svg/>\n", encoding="utf-8")
            os.symlink("target.svg", seed / "icons" / "alias.svg")
            (seed / "remote_only.txt").write_text("keep\n", encoding="utf-8")
            (seed / "dir_or_file").mkdir()
            (seed / "dir_or_file" / "nested.txt").write_text("nested\n", encoding="utf-8")
            execute_upload(
                UploadRequest(
                    selected_folders=[seed],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="remote icons",
                    mode="direct",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                )
            )

            # Unrelated local folder replaces symlink with regular file and dir with file
            local = root / "local"
            (local / "icons").mkdir(parents=True)
            (local / "icons" / "target.svg").write_text("<svg id='v2'/>\n", encoding="utf-8")
            (local / "icons" / "alias.svg").write_text("", encoding="utf-8")
            (local / "dir_or_file").write_text("now a file\n", encoding="utf-8")
            (local / ".env").write_text("TOKEN=abc\n", encoding="utf-8")

            res = execute_upload(
                UploadRequest(
                    selected_folders=[local],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="local overlay",
                    mode="direct",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                    pull_if_remote_exists=True,
                    sync_mode="preserve",
                )
            )
            self.assertTrue(res.pushed)
            self.assertTrue((local / "remote_only.txt").is_file())
            self.assertFalse((local / "icons" / "alias.svg").is_symlink())
            self.assertTrue((local / "dir_or_file").is_file())
            self.assertEqual((local / "dir_or_file").read_text(encoding="utf-8"), "now a file\n")
            self.assertEqual((local / ".env").read_text(encoding="utf-8"), "TOKEN=abc\n")
            self.assertFalse((local / ".git" / "rebase-merge").exists())

            remote_files = subprocess.check_output(
                ["git", "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "main"],
                text=True,
            ).splitlines()
            self.assertIn("remote_only.txt", remote_files)
            self.assertIn("dir_or_file", remote_files)
            self.assertNotIn("dir_or_file/nested.txt", remote_files)
            self.assertNotIn(".env", remote_files)

    def test_staging_handles_symlinks_and_run_git_cancels_promptly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, stdout=subprocess.DEVNULL)

            f1 = root / "app1"
            f1.mkdir()
            (f1 / "main.py").write_text("print(1)\n", encoding="utf-8")
            (f1 / "dangling").symlink_to(root / "missing_target")

            f2 = root / "app2"
            f2.mkdir()
            (f2 / "util.py").write_text("print(2)\n", encoding="utf-8")

            res = execute_upload(
                UploadRequest(
                    selected_folders=[f1, f2],
                    remote_url=str(bare),
                    branch="main",
                    commit_message="with symlink",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                    staging_root=root / "staging",
                )
            )
            self.assertTrue(res.pushed)
            self.assertTrue((res.workspace_dir / "app1" / "dangling").is_symlink())

            # Test responsive cancellation even when subprocess emits no stdout
            cancel_event = threading.Event()
            threading.Timer(0.15, cancel_event.set).start()
            t0 = time.monotonic()
            with self.assertRaises(UploadError):
                _run_git(
                    ["-c", "alias.hang=!sleep 5", "hang"],
                    cwd=root,
                    env=os.environ.copy(),
                    token="",
                    log=lambda _m: None,
                    cancel_event=cancel_event,
                )
            self.assertLess(time.monotonic() - t0, 2.0)

    def test_env_exclusion_and_env_setup_guide_direct_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, stdout=subprocess.DEVNULL)

            proj = root / "watch-app"
            proj.mkdir()
            (proj / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (proj / ".gitignore").write_text("*.pyc\n", encoding="utf-8")
            (proj / ".env.example").write_text("# Example config\nAPI_KEY=\n", encoding="utf-8")
            env_content = (
                "# Watch App Config\n"
                "API_KEY=super_secret_value_123\n"
                'export DB_PASS="my_db_secret"\n'
                "# OLD_KEY=secret_comment\n"
            )
            (proj / ".env").write_text(env_content, encoding="utf-8")

            # Simulate .env accidentally tracked in git before running uploader
            subprocess.run(["git", "-c", "init.defaultBranch=main", "init"], cwd=proj, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=proj, check=True)
            subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=proj, check=True)
            subprocess.run(["git", "add", ".env", "app.py"], cwd=proj, check=True)
            subprocess.run(["git", "commit", "-m", "accidental env"], cwd=proj, check=True, stdout=subprocess.DEVNULL)

            res = execute_upload(
                UploadRequest(
                    selected_folders=[proj],
                    remote_url=str(bare),
                    repo_name="watch-app",
                    branch="main",
                    commit_message="exclude env",
                    mode="direct",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                )
            )
            self.assertTrue(res.pushed)

            # Local .env must stay intact on disk
            self.assertTrue((proj / ".env").is_file())
            self.assertEqual((proj / ".env").read_text(encoding="utf-8"), env_content)

            # Remote tree must exclude .env, keep .env.example, and include ENV_SETUP.md
            tree_files = subprocess.check_output(
                ["git", "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "main"],
                text=True,
            ).splitlines()
            self.assertNotIn(".env", tree_files)
            self.assertIn(".env.example", tree_files)
            self.assertIn(ENV_GUIDE_FILENAME, tree_files)
            self.assertIn(".gitignore", tree_files)

            gitignore_text = (proj / ".gitignore").read_text(encoding="utf-8")
            self.assertIn(".env", gitignore_text)

            guide = (proj / ENV_GUIDE_FILENAME).read_text(encoding="utf-8")
            self.assertIn("API_KEY=", guide)
            self.assertIn("DB_PASS=", guide)
            self.assertIn(".env.example", guide)
            self.assertIn("## What to Do", guide)
            self.assertNotIn("super_secret_value_123", guide)
            self.assertNotIn("my_db_secret", guide)
            self.assertNotIn("secret_comment", guide)

    def test_env_exclusion_and_guide_combined_staging_symlinks_and_custom_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, stdout=subprocess.DEVNULL)

            shared_env = root / "Project.env"
            shared_env.write_text("FINNHUB_API_KEY=real_finnhub_secret\n", encoding="utf-8")

            app1 = root / "app1"
            app1.mkdir()
            (app1 / "main.py").write_text("print(1)\n", encoding="utf-8")
            (app1 / ".env").symlink_to(shared_env)
            (app1 / ".env.local").write_text("LOCAL_FLAG=secret_flag\n", encoding="utf-8")

            app2 = root / "app2"
            app2.mkdir()
            (app2 / "deploy.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            (app2 / "Project.env").write_text("DEPLOY_TOKEN=ghp_superSecretToken999\n", encoding="utf-8")

            self.assertFalse(is_env_secret_file(".env.example"))
            self.assertTrue(is_env_secret_file(".env"))
            self.assertTrue(is_env_secret_file("Project.env"))

            staging_root = root / "staging"
            res = execute_upload(
                UploadRequest(
                    selected_folders=[app1, app2],
                    remote_url=str(bare),
                    repo_name="MyApps",
                    branch="main",
                    commit_message="staging upload",
                    apply_gitignore=False,  # .env must still be excluded & ignored!
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                    staging_root=staging_root,
                )
            )
            self.assertTrue(res.pushed)
            self.assertTrue(res.used_staging)

            # Staging dir must not contain any excluded env files
            self.assertFalse((res.workspace_dir / "app1" / ".env").exists())
            self.assertFalse((res.workspace_dir / "app1" / ".env").is_symlink())
            self.assertFalse((res.workspace_dir / "app1" / ".env.local").exists())
            self.assertFalse((res.workspace_dir / "app2" / "Project.env").exists())

            tree_files = subprocess.check_output(
                ["git", "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "main"],
                text=True,
            ).splitlines()
            self.assertNotIn("app1/.env", tree_files)
            self.assertNotIn("app1/.env.local", tree_files)
            self.assertNotIn("app2/Project.env", tree_files)
            self.assertIn(ENV_GUIDE_FILENAME, tree_files)
            self.assertIn(".gitignore", tree_files)

            guide = (res.workspace_dir / ENV_GUIDE_FILENAME).read_text(encoding="utf-8")
            self.assertIn("app1/.env", guide)
            self.assertIn("app1/.env.local", guide)
            self.assertIn("app2/Project.env", guide)
            self.assertIn("FINNHUB_API_KEY=", guide)
            self.assertIn("LOCAL_FLAG=", guide)
            self.assertIn("DEPLOY_TOKEN=", guide)
            self.assertNotIn("real_finnhub_secret", guide)
            self.assertNotIn("secret_flag", guide)
            self.assertNotIn("ghp_superSecretToken999", guide)

            # Custom user-authored ENV_SETUP.md must not be overwritten
            custom_dir = root / "custom"
            custom_dir.mkdir()
            (custom_dir / "app.py").write_text("print(1)\n", encoding="utf-8")
            (custom_dir / ".env").write_text("SECRET=123\n", encoding="utf-8")
            (custom_dir / ENV_GUIDE_FILENAME).write_text("# Custom Manual Guide\n", encoding="utf-8")
            bare2 = root / "remote2.git"
            subprocess.run(["git", "init", "--bare", str(bare2)], check=True, stdout=subprocess.DEVNULL)
            execute_upload(
                UploadRequest(
                    selected_folders=[custom_dir],
                    remote_url=str(bare2),
                    mode="direct",
                    git_user_name="Tester",
                    git_user_email="tester@example.com",
                )
            )
            self.assertEqual(
                (custom_dir / ENV_GUIDE_FILENAME).read_text(encoding="utf-8"),
                "# Custom Manual Guide\n",
            )


class TestGuiOffscreen(unittest.TestCase):
    def test_main_window_folder_add_remove_default_and_preview(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from github_uploader.ui import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_mgr = ConfigManager(config_path=tmp_path / "config.json", allow_keyring=False)
            extra = tmp_path / "extra_folder"
            extra.mkdir()
            (extra / "app.py").write_text("print(1)\n", encoding="utf-8")

            win = MainWindow(config_manager=cfg_mgr)
            self.assertEqual(win.source_list.count(), 1)
            self.assertIn(DEFAULT_PROJECTS_DIR, win.source_list.item(0).text())

            # Remove default location via UI action
            win.source_list.setCurrentRow(0)
            win._on_remove_selected_folder()
            self.assertEqual(win.source_list.count(), 0)
            self.assertTrue(win.restore_default_btn.isEnabled())

            # Add custom folder via drop handler
            win._on_folders_dropped([str(extra)])
            self.assertEqual(win.source_list.count(), 1)

            # Verify preview commands update with Linux-Mint-Apps default link
            preview_text = win.cmd_preview_edit.toPlainText()
            self.assertIn("git remote add origin https://github.com/scratchgaming111/Linux-Mint-Apps.git", preview_text)
            self.assertIn("git push -u origin main", preview_text)

            # Saving settings must preserve oauth auth_mode instead of overwriting with pat
            win.cfg.auth_mode = "oauth"
            win.use_system_git_chk.setChecked(False)
            win._on_save_settings()
            self.assertEqual(win.cfg.auth_mode, "oauth")
            win.close()
        app.processEvents()

    def test_close_window_while_background_thread_running_does_not_abort(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from github_uploader.ui import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_mgr = ConfigManager(config_path=tmp_path / "config.json", allow_keyring=False)
            cfg_mgr.config.source_folders = [str(tmp_path)]

            win = MainWindow(config_manager=cfg_mgr)
            win.show()

            def start_bg() -> None:
                win._run_background(lambda _log: time.sleep(0.35), lambda _res: None)

            QTimer.singleShot(20, start_bg)
            QTimer.singleShot(80, win.close)
            QTimer.singleShot(2000, app.quit)
            app.exec()
            self.assertEqual(win._threads, [])
        app.processEvents()


class TestReleaseSync(unittest.TestCase):
    def test_parse_discover_and_sync_releases_mocked(self) -> None:
        self.assertEqual(parse_deb_filename("deb-manager_1.5.0_all.deb"), ("deb-manager", "1.5.0", "all"))
        self.assertEqual(parse_deb_filename("spotdl-manager_1.3.0_amd64.deb"), ("spotdl-manager", "1.3.0", "amd64"))
        self.assertIsNone(parse_deb_filename("random.txt"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1_dist = root / "deb-manager" / "dist"
            p1_dist.mkdir(parents=True)
            deb1 = p1_dist / "deb-manager_1.5.0_all.deb"
            deb1.write_bytes(b"deb1")

            p2_dist = root / "env-manager" / "dist"
            p2_dist.mkdir(parents=True)
            deb2 = p2_dist / "env-manager_1.0.0_all.deb"
            deb2.write_bytes(b"deb2")

            discovered = discover_deb_releases([root])
            self.assertEqual([d.tag_name for d in discovered], ["deb-manager-v1.5.0", "env-manager-v1.0.0"])

            client = MagicMock(spec=GitHubClient)
            # deb-manager-v1.5.0 already published with asset; env-manager-v1.0.0 is new
            client.list_releases.return_value = [
                ReleaseInfo(
                    id=1,
                    tag_name="deb-manager-v1.5.0",
                    name="deb-manager v1.5.0",
                    html_url="https://github.com/u/r/releases/tag/deb-manager-v1.5.0",
                    upload_url="https://uploads.github.com/repos/u/r/releases/1/assets{?name,label}",
                    asset_names=["deb-manager_1.5.0_all.deb"],
                )
            ]
            client.create_release.return_value = ReleaseInfo(
                id=2,
                tag_name="env-manager-v1.0.0",
                name="env-manager v1.0.0",
                html_url="https://github.com/u/r/releases/tag/env-manager-v1.0.0",
                upload_url="https://uploads.github.com/repos/u/r/releases/2/assets{?name,label}",
                asset_names=[],
            )
            client.upload_release_asset.return_value = "env-manager_1.0.0_all.deb"

            dry = sync_new_version_releases(client, "u", "r", [root], dry_run=True)
            self.assertEqual(dry.skipped_tags, ["deb-manager-v1.5.0"])
            self.assertEqual(dry.created_releases, ["env-manager-v1.0.0"])
            client.create_release.assert_not_called()

            summary = sync_new_version_releases(client, "u", "r", [root], dry_run=False)
            self.assertTrue(summary.ok)
            self.assertEqual(summary.skipped_tags, ["deb-manager-v1.5.0"])
            self.assertEqual(summary.created_releases, ["env-manager-v1.0.0"])
            self.assertEqual(summary.uploaded_assets, ["env-manager_1.0.0_all.deb"])
            client.create_release.assert_called_once()
            client.upload_release_asset.assert_called_once()


if __name__ == "__main__":
    unittest.main()
