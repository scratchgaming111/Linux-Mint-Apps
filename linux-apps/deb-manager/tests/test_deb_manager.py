"""Unit and integration tests for Deb Manager."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from deb_manager.__main__ import main as cli_main  # noqa: E402
from deb_manager.config import (  # noqa: E402
    DEFAULT_PROJECTS_DIR,
    AppConfig,
    load_config,
    remove_watched_folder,
    save_config,
)
from deb_manager.gui import parse_dropped_uris  # noqa: E402
from deb_manager.installer import (  # noqa: E402
    cleanup_older_builds,
    download_deb_from_url,
    import_local_paths,
    install_deb_packages,
    refresh_tracked_urls,
    simulate_install_packages,
)
from deb_manager.scanner import (  # noqa: E402
    RELATION_INCOMPATIBLE_ARCH,
    RELATION_NOT_INSTALLED,
    RELATION_OLDER,
    RELATION_UP_TO_DATE,
    RELATION_UPDATE,
    compare_versions,
    query_installed_packages,
    scan_deb_packages,
)


def _build_test_deb(
    dest_dir: Path,
    package: str,
    version: str,
    arch: str = "all",
    summary: str = "Test package",
) -> Path:
    """Create a valid minimal .deb package using dpkg-deb."""
    stage = dest_dir / f"_stage_{package}_{version}"
    (stage / "DEBIAN").mkdir(parents=True, exist_ok=True)
    (stage / "DEBIAN" / "control").write_text(
        f"Package: {package}\n"
        f"Version: {version}\n"
        f"Section: utils\n"
        f"Priority: optional\n"
        f"Architecture: {arch}\n"
        f"Maintainer: test <test@local>\n"
        f"Description: {summary}\n",
        encoding="utf-8",
    )
    out = dest_dir / f"{package}_{version}_{arch}.deb"
    subprocess.run(
        ["dpkg-deb", "--build", "--root-owner-group", str(stage), str(out)],
        check=True,
        capture_output=True,
    )
    return out


class ConfigTests(unittest.TestCase):
    def test_defaults_and_persistence(self) -> None:
        cfg = AppConfig()
        self.assertEqual(cfg.watched_folders, [DEFAULT_PROJECTS_DIR])
        self.assertTrue(cfg.copy_dropped_to_inbox)

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg.watched_folders.append("/tmp/extra-debs")
            cfg.tracked_urls.append(
                {
                    "url": "https://example.com/a.deb",
                    "filename": "a.deb",
                    "package": "a",
                    "etag": '"abc"',
                    "last_modified": "Mon, 01 Jan 2026 00:00:00 GMT",
                    "last_checked": "2026-01-01T00:00:00+00:00",
                }
            )
            save_config(cfg, path=cfg_path)
            loaded = load_config(path=cfg_path)
            self.assertEqual(loaded.watched_folders, [DEFAULT_PROJECTS_DIR, "/tmp/extra-debs"])
            self.assertEqual(len(loaded.tracked_urls), 1)
            self.assertEqual(loaded.tracked_urls[0]["etag"], '"abc"')

    def test_remove_watched_folder_normalizes_paths(self) -> None:
        cfg = AppConfig(watched_folders=[DEFAULT_PROJECTS_DIR, "~/custom-debs/"])
        expanded = str(Path("~/custom-debs").expanduser())
        self.assertTrue(remove_watched_folder(cfg, expanded))
        self.assertEqual(cfg.watched_folders, [DEFAULT_PROJECTS_DIR])
        self.assertFalse(remove_watched_folder(cfg, "/nonexistent/folder"))

    def test_default_project_dir_and_legacy_migration(self) -> None:
        self.assertEqual(DEFAULT_PROJECTS_DIR, "/home/linux/Project")

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "watched_folders": [
                            "/home/linux/Projects",
                            "/home/linux/Project",
                            "/tmp/custom-debs",
                        ],
                        "inbox_dir": "/home/linux/Projects/_added_debs",
                    }
                ),
                encoding="utf-8",
            )
            loaded = load_config(path=cfg_path)
            self.assertEqual(loaded.watched_folders, ["/home/linux/Project", "/tmp/custom-debs"])
            self.assertEqual(loaded.inbox_dir, "/home/linux/Project/_added_debs")


class ScannerAndRecommendationTests(unittest.TestCase):
    def test_scan_deduplicates_versions_and_computes_recommendations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_a = root / "app-a" / "dist"
            proj_a.mkdir(parents=True)
            _build_test_deb(proj_a, "alpha-app", "1.0.0")
            _build_test_deb(proj_a, "alpha-app", "1.2.0")

            proj_b = root / "app-b"
            proj_b.mkdir(parents=True)
            _build_test_deb(proj_b, "beta-app", "2.0.0")

            proj_c = root / "app-c"
            proj_c.mkdir(parents=True)
            _build_test_deb(proj_c, "gamma-app", "1.0.0")

            proj_d = root / "app-d"
            proj_d.mkdir(parents=True)
            _build_test_deb(proj_d, "delta-app", "0.9.0")

            # Simulated staging tree that should be ignored
            staging = root / "ignored-app" / "build" / "pkg"
            staging.mkdir(parents=True)
            _build_test_deb(staging, "ignored-pkg", "1.0.0")

            cfg = AppConfig(watched_folders=[str(root)], show_older_versions=False)
            fake_installed = {
                "alpha-app": ("1.0.0", "ii"),
                "gamma-app": ("1.0.0", "ii"),
                "delta-app": ("1.5.0", "ii"),
            }
            with mock.patch("deb_manager.scanner.query_installed_packages", return_value=fake_installed):
                res = scan_deb_packages(cfg)

            names = [p.package for p in res.packages]
            self.assertNotIn("ignored-pkg", names)
            self.assertEqual(names, ["alpha-app", "beta-app", "gamma-app", "delta-app"])

            by_name = {p.package: p for p in res.packages}
            self.assertEqual(by_name["alpha-app"].version, "1.2.0")
            self.assertEqual(by_name["alpha-app"].relation, RELATION_UPDATE)
            self.assertTrue(by_name["alpha-app"].recommended)
            self.assertEqual(len(by_name["alpha-app"].older_paths), 1)

            self.assertEqual(by_name["beta-app"].relation, RELATION_NOT_INSTALLED)
            self.assertTrue(by_name["beta-app"].recommended)

            self.assertEqual(by_name["gamma-app"].relation, RELATION_UP_TO_DATE)
            self.assertFalse(by_name["gamma-app"].recommended)

            self.assertEqual(by_name["delta-app"].relation, RELATION_OLDER)
            self.assertFalse(by_name["delta-app"].recommended)

            self.assertEqual(res.updates_count, 1)
            self.assertEqual(res.new_count, 1)
            self.assertEqual(res.up_to_date_count, 1)
            self.assertEqual(res.older_count, 1)

    def test_incompatible_arch_and_ignored_dev_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_test_deb(root, "arm-only-app", "1.0.0", arch="arm64")
            _build_test_deb(root, "x86-app", "1.0.0", arch="amd64")

            for skip_dir in ("node_modules", "target", ".venv", "venv", "__pycache__"):
                d = root / skip_dir
                d.mkdir(parents=True)
                pkg_slug = skip_dir.strip("_.").replace("_", "-")
                _build_test_deb(d, f"skip-{pkg_slug}", "1.0.0")

            cfg = AppConfig(watched_folders=[str(root)])
            with mock.patch(
                "deb_manager.scanner.query_supported_architectures",
                return_value=("amd64", {"all", "amd64", "i386"}),
            ), mock.patch(
                "deb_manager.scanner.query_installed_packages",
                return_value={},
            ):
                res = scan_deb_packages(cfg)

            by_name = {p.package: p for p in res.packages}
            self.assertEqual(set(by_name.keys()), {"arm-only-app", "x86-app"})
            self.assertEqual(by_name["arm-only-app"].relation, RELATION_INCOMPATIBLE_ARCH)
            self.assertEqual(by_name["arm-only-app"].status_label(), "Incompatible Arch (arm64)")
            self.assertFalse(by_name["arm-only-app"].recommended)
            self.assertEqual(res.incompatible_count, 1)
            self.assertTrue(by_name["x86-app"].recommended)

    def test_multi_arch_installed_does_not_overwrite_host_arch(self) -> None:
        fake_stdout = (
            "libfoo\tamd64\t2.0.0\tii \n"
            "libfoo\ti386\t1.5.0\tii \n"
            "libbar\ti386\t1.0.0\tii \n"
        )
        fake_proc = subprocess.CompletedProcess(
            args=["dpkg-query"], returncode=0, stdout=fake_stdout, stderr=""
        )
        with mock.patch("subprocess.run", return_value=fake_proc):
            installed = query_installed_packages(host_arch="amd64")

        self.assertEqual(installed["libfoo:amd64"], ("2.0.0", "ii"))
        self.assertEqual(installed["libfoo:i386"], ("1.5.0", "ii"))
        self.assertEqual(installed["libfoo"], ("2.0.0", "ii"))
        self.assertEqual(installed["libbar:i386"], ("1.0.0", "ii"))
        self.assertNotIn("libbar", installed)

    def test_compare_versions_dpkg_fallback(self) -> None:
        with mock.patch("deb_manager.scanner._apt_pkg", None):
            self.assertTrue(compare_versions("1.2.0", "gt", "1.1.0"))
            self.assertTrue(compare_versions("1.0.0", "eq", "1.0.0"))
            self.assertFalse(compare_versions("1.0.0", "gt", "2.0.0"))

    def test_deb_output_mirror_prefers_canonical_dist_and_preserves_older_paths(self) -> None:
        import os
        import time

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist_dir = root / "linux-apps" / "sample-app" / "dist"
            out_dir = root / "deb-output"
            dist_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)

            canon_deb = _build_test_deb(dist_dir, "sample-app", "1.0.0")
            mirror_deb = _build_test_deb(out_dir, "sample-app", "1.0.0")
            # Simulate `cp -f` making the deb-output mirror newer than dist/
            now = time.time()
            os.utime(canon_deb, (now - 60, now - 60))
            os.utime(mirror_deb, (now, now))

            # Also verify a strictly newer version in deb-output still wins
            old_newer = _build_test_deb(dist_dir, "upgraded-app", "1.0.0")
            new_output = _build_test_deb(out_dir, "upgraded-app", "1.2.0")

            cfg = AppConfig(watched_folders=[str(root)], show_older_versions=False)
            with mock.patch("deb_manager.scanner.query_installed_packages", return_value={}):
                res = scan_deb_packages(cfg)

            by_name = {p.package: p for p in res.packages}
            self.assertEqual(by_name["sample-app"].path, canon_deb)
            self.assertEqual(by_name["sample-app"].older_paths, [])
            self.assertEqual(by_name["sample-app"].duplicate_paths, [mirror_deb])

            self.assertEqual(by_name["upgraded-app"].path, new_output)
            self.assertEqual(by_name["upgraded-app"].older_paths, [old_newer])
            self.assertEqual(by_name["upgraded-app"].duplicate_paths, [])


class InstallerAndDropTests(unittest.TestCase):
    def test_parse_dropped_uris(self) -> None:
        raw = (
            "file:///home/linux/Downloads/My%20App_1.0_all.deb\n"
            "https://example.com/releases/tool_2.0_amd64.deb\n"
            "# comment\n"
            "/tmp/local_folder\n"
        )
        paths, urls = parse_dropped_uris(raw)
        self.assertEqual(
            paths,
            [Path("/home/linux/Downloads/My App_1.0_all.deb"), Path("/tmp/local_folder")],
        )
        self.assertEqual(urls, ["https://example.com/releases/tool_2.0_amd64.deb"])

    def test_import_local_paths_copies_external_deb_to_inbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            watched = root / "Projects"
            watched.mkdir()
            inbox = watched / "_added_debs"
            ext_dir = root / "Downloads"
            ext_dir.mkdir()
            ext_deb = _build_test_deb(ext_dir, "dropped-app", "1.0.0")
            bad_file = ext_dir / "notes.txt"
            bad_file.write_text("not a deb", encoding="utf-8")

            extra_folder = root / "ExtraDebs"
            extra_folder.mkdir()

            cfg = AppConfig(
                watched_folders=[str(watched)],
                inbox_dir=str(inbox),
                copy_dropped_to_inbox=True,
            )
            with mock.patch("deb_manager.installer.save_config"):
                res = import_local_paths([ext_deb, bad_file, extra_folder], cfg)

            self.assertEqual(len(res.added_files), 1)
            self.assertTrue((inbox / ext_deb.name).is_file())
            self.assertEqual(res.added_folders, [extra_folder])
            self.assertEqual(len(res.skipped), 1)

    def test_download_deb_from_url_validates_and_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_deb = _build_test_deb(root, "remote-app", "3.1.0")
            deb_bytes = src_deb.read_bytes()
            inbox = root / "inbox"

            class FakeResponse:
                headers = {"Content-Length": str(len(deb_bytes))}

                def __init__(self) -> None:
                    self._offset = 0

                def geturl(self) -> str:
                    return "https://example.com/dl/remote-app_3.1.0_all.deb"

                def read(self, n: int = -1) -> bytes:
                    if self._offset >= len(deb_bytes):
                        return b""
                    chunk = deb_bytes[self._offset : self._offset + n]
                    self._offset += len(chunk)
                    return chunk

                def __enter__(self) -> "FakeResponse":
                    return self

                def __exit__(self, *_args: object) -> None:
                    return None

            cfg = AppConfig(watched_folders=[str(inbox)], inbox_dir=str(inbox))
            with mock.patch("urllib.request.urlopen", return_value=FakeResponse()), \
                 mock.patch("deb_manager.installer.save_config"):
                saved = download_deb_from_url(
                    "https://example.com/dl/remote-app_3.1.0_all.deb", cfg
                )

            self.assertTrue(saved.is_file())
            self.assertEqual(saved.name, "remote-app_3.1.0_all.deb")
            self.assertEqual(len(cfg.tracked_urls), 1)
            self.assertEqual(cfg.tracked_urls[0]["package"], "remote-app")

    def test_install_command_uses_single_apt_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d1 = _build_test_deb(root, "pkg1", "1.0.0")
            d2 = _build_test_deb(root, "pkg2", "1.0.0")

            with mock.patch("os.geteuid", return_value=1000), \
                 mock.patch("deb_manager.installer._run_streaming_command", return_value=0) as run_mock:
                res = install_deb_packages([d1, d2], use_pkexec=True)

            self.assertTrue(res.success)
            called_cmd = run_mock.call_args[0][0]
            self.assertEqual(called_cmd[:4], ["pkexec", "env", "DEBIAN_FRONTEND=noninteractive", "/usr/bin/apt-get"])
            self.assertNotIn("--allow-downgrades", called_cmd)
            self.assertIn(str(d1.resolve()), called_cmd)
            self.assertIn(str(d2.resolve()), called_cmd)

    def test_install_passes_allow_downgrades_only_when_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d1 = _build_test_deb(root, "pkg-old", "0.9.0")

            with mock.patch("os.geteuid", return_value=1000), \
                 mock.patch("deb_manager.installer._run_streaming_command", return_value=0) as run_mock:
                res = install_deb_packages([d1], use_pkexec=True, allow_downgrades=True)

            self.assertTrue(res.success)
            self.assertIn("--allow-downgrades", run_mock.call_args[0][0])

    def test_simulate_install_packages_runs_unprivileged_apt_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d1 = _build_test_deb(root, "sim-app", "1.0.0")
            fake_proc = subprocess.CompletedProcess(
                args=["/usr/bin/apt-get"],
                returncode=0,
                stdout="Inst sim-app (1.0.0 local-deb [all])\n0 upgraded, 1 newly installed.\n",
                stderr="",
            )
            with mock.patch("subprocess.run", return_value=fake_proc) as run_mock:
                res = simulate_install_packages([d1], allow_downgrades=False)

            self.assertTrue(res.success)
            self.assertIn("Inst sim-app", res.output)
            cmd = run_mock.call_args[0][0]
            self.assertEqual(cmd[:4], ["/usr/bin/apt-get", "-s", "install", "--reinstall"])
            self.assertNotIn("--allow-downgrades", cmd)

    def test_refresh_tracked_urls_handles_304_and_collects_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            inbox.mkdir()
            existing_deb = _build_test_deb(inbox, "cached-app", "1.0.0")
            cfg = AppConfig(
                watched_folders=[str(inbox)],
                inbox_dir=str(inbox),
                tracked_urls=[
                    {
                        "url": "https://example.com/cached-app.deb",
                        "filename": existing_deb.name,
                        "package": "cached-app",
                        "etag": '"v1"',
                        "last_modified": "Wed, 01 Jan 2026 00:00:00 GMT",
                        "last_checked": "",
                    },
                    {
                        "url": "https://example.com/broken.deb",
                        "filename": "broken.deb",
                        "package": "broken",
                    },
                ],
            )

            seen_headers = {}

            def fake_urlopen(req, timeout=60):
                if req.full_url == "https://example.com/cached-app.deb":
                    seen_headers.update(dict(req.header_items()))
                    raise urllib.error.HTTPError(
                        req.full_url, 304, "Not Modified", {}, None
                    )
                raise urllib.error.URLError("connection refused")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                 mock.patch("deb_manager.installer.save_config"):
                res = refresh_tracked_urls(cfg)

            self.assertEqual(seen_headers.get("If-none-match"), '"v1"')
            self.assertEqual(seen_headers.get("If-modified-since"), "Wed, 01 Jan 2026 00:00:00 GMT")
            self.assertEqual(res.downloaded, [])
            self.assertEqual(res.unchanged, ["https://example.com/cached-app.deb"])
            self.assertEqual(len(res.errors), 1)
            self.assertIn("broken.deb", res.errors[0])
            self.assertTrue(bool(cfg.tracked_urls[0]["last_checked"]))

    def test_github_release_url_resolves_matching_arch_asset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            src_deb = _build_test_deb(root, "gh-app", "2.0.0", arch="amd64")
            deb_bytes = src_deb.read_bytes()

            release_json = json.dumps(
                {
                    "assets": [
                        {
                            "name": "gh-app_2.0.0_arm64.deb",
                            "browser_download_url": "https://github.com/o/r/releases/download/v2/gh-app_2.0.0_arm64.deb",
                        },
                        {
                            "name": "gh-app_2.0.0_amd64.deb",
                            "browser_download_url": "https://github.com/o/r/releases/download/v2/gh-app_2.0.0_amd64.deb",
                        },
                    ]
                }
            ).encode("utf-8")

            class FakeBytesResp:
                def __init__(self, payload: bytes, final_url: str, headers: dict) -> None:
                    self._payload = payload
                    self._offset = 0
                    self._url = final_url
                    self.headers = headers

                def geturl(self) -> str:
                    return self._url

                def read(self, n: int = -1) -> bytes:
                    if n == -1:
                        rem = self._payload[self._offset :]
                        self._offset = len(self._payload)
                        return rem
                    chunk = self._payload[self._offset : self._offset + n]
                    self._offset += len(chunk)
                    return chunk

                def __enter__(self) -> "FakeBytesResp":
                    return self

                def __exit__(self, *_args: object) -> None:
                    return None

            def fake_urlopen(req, timeout=60):
                if "api.github.com/repos/o/r/releases/latest" in req.full_url:
                    return FakeBytesResp(release_json, req.full_url, {})
                return FakeBytesResp(
                    deb_bytes,
                    req.full_url,
                    {"Content-Length": str(len(deb_bytes)), "ETag": '"gh-v2"'},
                )

            cfg = AppConfig(watched_folders=[str(inbox)], inbox_dir=str(inbox))
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                 mock.patch("deb_manager.installer.query_supported_architectures", return_value=("amd64", {"all", "amd64"})), \
                 mock.patch("deb_manager.installer.save_config"):
                saved = download_deb_from_url("https://github.com/o/r/releases/latest", cfg)

            self.assertEqual(saved.name, "gh-app_2.0.0_amd64.deb")
            self.assertEqual(cfg.tracked_urls[0]["url"], "https://github.com/o/r/releases/latest")
            self.assertEqual(cfg.tracked_urls[0]["etag"], '"gh-v2"')

    def test_cleanup_older_builds_uses_gio_trash_and_fallback_unlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "old1.deb"
            f2 = root / "old2.deb"
            f1.write_bytes(b"a")
            f2.write_bytes(b"b")

            def fake_run(cmd, **_kwargs):
                if cmd[:2] == ["gio", "trash"] and cmd[2] == str(f1):
                    f1.unlink()
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                return subprocess.CompletedProcess(cmd, 1, "", "no trash")

            with mock.patch("subprocess.run", side_effect=fake_run):
                res = cleanup_older_builds([f1, f2])

            self.assertEqual(res.trashed, [f1])
            self.assertEqual(res.deleted, [f2])
            self.assertFalse(f1.exists())
            self.assertFalse(f2.exists())


class CliParityTests(unittest.TestCase):
    def test_scan_json_and_new_cli_subcommands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "proj"
            proj.mkdir()
            d_old = _build_test_deb(proj, "cli-app", "1.0.0")
            _build_test_deb(proj, "cli-app", "2.0.0")

            cfg = AppConfig(
                watched_folders=[str(proj), str(root / "extra")],
                tracked_urls=[
                    {
                        "url": "https://example.com/cli-app.deb",
                        "filename": "cli-app.deb",
                        "package": "cli-app",
                    }
                ],
            )
            (root / "extra").mkdir()

            with mock.patch("deb_manager.__main__.ensure_dirs"), \
                 mock.patch("deb_manager.__main__.load_config", return_value=cfg), \
                 mock.patch("deb_manager.__main__.save_config"), \
                 mock.patch("deb_manager.scanner.query_installed_packages", return_value={"cli-app": ("1.0.0", "ii")}):
                out = io.StringIO()
                with mock.patch("sys.stdout", out):
                    rc = cli_main(["scan", "--json"])
                self.assertEqual(rc, 0)
                parsed = json.loads(out.getvalue())
                self.assertEqual(parsed["summary"]["updates_count"], 1)
                self.assertEqual(parsed["packages"][0]["package"], "cli-app")

                out_urls = io.StringIO()
                with mock.patch("sys.stdout", out_urls):
                    self.assertEqual(cli_main(["list-urls"]), 0)
                self.assertIn("https://example.com/cli-app.deb", out_urls.getvalue())

                self.assertEqual(cli_main(["remove-url", "https://example.com/cli-app.deb"]), 0)
                self.assertEqual(cfg.tracked_urls, [])

                self.assertEqual(cli_main(["remove-folder", str(root / "extra")]), 0)
                self.assertEqual(cfg.watched_folders, [str(proj)])

                out_insp = io.StringIO()
                with mock.patch("sys.stdout", out_insp):
                    self.assertEqual(cli_main(["inspect", "cli-app"]), 0)
                self.assertIn("Package: cli-app", out_insp.getvalue())

                real_run = subprocess.run

                def fake_gio_run(cmd, **kwargs):
                    if cmd[:2] == ["gio", "trash"]:
                        return subprocess.CompletedProcess(cmd, 1, "", "no trash")
                    return real_run(cmd, **kwargs)

                with mock.patch("subprocess.run", side_effect=fake_gio_run):
                    self.assertEqual(cli_main(["cleanup-old", "--yes"]), 0)
                self.assertFalse(d_old.exists())

            with mock.patch("deb_manager.__main__.is_guard_configured", return_value=False), \
                 mock.patch("deb_manager.__main__.remove_packages") as rem_mock:
                rem_mock.return_value = mock.Mock(success=True)
                self.assertEqual(cli_main(["remove", "cli-app", "--sudo"]), 0)
                rem_mock.assert_called_once()
                self.assertFalse(rem_mock.call_args.kwargs["use_pkexec"])

    def test_cli_install_refuses_downgrade_without_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_test_deb(root, "down-app", "0.8.0")
            cfg = AppConfig(watched_folders=[str(root)])

            with mock.patch("deb_manager.__main__.ensure_dirs"), \
                 mock.patch("deb_manager.__main__.load_config", return_value=cfg), \
                 mock.patch("deb_manager.scanner.query_installed_packages", return_value={"down-app": ("1.0.0", "ii")}):
                err = io.StringIO()
                with mock.patch("sys.stderr", err):
                    rc = cli_main(["install", "down-app"])
                self.assertEqual(rc, 1)
                self.assertIn("--allow-downgrades", err.getvalue())


class GuiVisibilityTests(unittest.TestCase):
    def test_activate_shows_window_and_children(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gio, GLib, Gtk
        except (ImportError, ValueError) as exc:
            self.skipTest(f"GTK 3 unavailable: {exc}")

        ok, _ = Gtk.init_check(None)
        if not ok:
            self.skipTest("No graphical display available for GTK 3 test")

        from deb_manager.gui import DebManagerApp

        app = DebManagerApp()
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        state = {"win_visible": False, "child_visible": False, "notebook_visible": False}

        def check_and_quit() -> bool:
            win = app.props.active_window
            if win is not None:
                state["win_visible"] = win.get_visible()
                child = win.get_child()
                state["child_visible"] = bool(child and child.get_visible())
                state["notebook_visible"] = win.notebook.get_visible()
            app.quit()
            return False

        GLib.timeout_add(150, check_and_quit)
        app.run(None)

        self.assertTrue(state["win_visible"])
        self.assertTrue(state["child_visible"])
        self.assertTrue(state["notebook_visible"])

    def test_uninstall_excludes_uninstalled_and_select_all_skips_incompatible(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gio, GLib, Gtk
        except (ImportError, ValueError) as exc:
            self.skipTest(f"GTK 3 unavailable: {exc}")

        ok, _ = Gtk.init_check(None)
        if not ok:
            self.skipTest("No graphical display available for GTK 3 test")

        from deb_manager.gui import DebManagerApp
        from deb_manager.scanner import DebPackageInfo, ScanResult

        app = DebManagerApp()
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        results = {}

        def exercise_and_quit() -> bool:
            win = app.props.active_window
            if win is not None:
                p_removed = DebPackageInfo(
                    path=Path("/tmp/removed.deb"),
                    package="removed-app",
                    version="1.0.0",
                    relation=RELATION_NOT_INSTALLED,
                    recommended=True,
                )
                p_keep = DebPackageInfo(
                    path=Path("/tmp/keep.deb"),
                    package="keep-app",
                    version="1.0.0",
                    relation=RELATION_NOT_INSTALLED,
                    recommended=True,
                )
                p_bad = DebPackageInfo(
                    path=Path("/tmp/bad.deb"),
                    package="bad-arch-app",
                    version="1.0.0",
                    architecture="arm64",
                    relation=RELATION_INCOMPATIBLE_ARCH,
                    recommended=False,
                )
                fake_sr = ScanResult(
                    packages=[p_removed, p_keep, p_bad],
                    total_deb_files=3,
                    new_count=2,
                    incompatible_count=1,
                )
                win._on_scan_finished(fake_sr, True, {"removed-app"})
                results["after_uninstall"] = set(win.selected_paths)

                win._on_select_all_clicked(None)
                results["after_select_all"] = set(win.selected_paths)
                results["copy_label"] = win.copy_inbox_check.get_label()
                results["inbox_dir"] = win.config.inbox_dir
            app.quit()
            return False

        GLib.timeout_add(150, exercise_and_quit)
        with mock.patch("deb_manager.gui.scan_deb_packages", return_value=ScanResult()):
            app.run(None)

        self.assertEqual(results["after_uninstall"], {"/tmp/keep.deb"})
        self.assertEqual(results["after_select_all"], {"/tmp/removed.deb", "/tmp/keep.deb"})
        self.assertIn(results["inbox_dir"], results["copy_label"])


class DependenciesAndElevationTests(unittest.TestCase):
    def test_parse_deb_depends_and_scan_project_and_system_upgrades(self) -> None:
        from deb_manager.deps import (
            STATUS_MISSING,
            STATUS_UP_TO_DATE,
            STATUS_UPGRADABLE,
            parse_deb_depends,
            scan_dependencies,
        )

        groups = parse_deb_depends("python3 (>= 3.10), python3-opencv, pkexec | policykit-1, ${misc:Depends}")
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups[0], [("python3", ">= 3.10")])
        self.assertEqual(groups[2], [("pkexec", ""), ("policykit-1", "")])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_ctrl = root / "my-proj" / "packaging" / "DEBIAN" / "control"
            proj_ctrl.parent.mkdir(parents=True)
            proj_ctrl.write_text(
                "Package: my-proj\nVersion: 1.0\nDepends: python3 (>= 3.10), missing-pkg, pkexec | policykit-1\n",
                encoding="utf-8",
            )
            cfg = AppConfig(watched_folders=[str(root)])
            fake_apt = {
                "python3": (True, "3.12.3-0", "3.12.3-0", False),
                "missing-pkg": (False, "", "2.1.0", False),
                "policykit-1": (True, "124-2", "124-2", False),
                "libssl3t64": (True, "3.0.13-1", "3.0.13-2", True),
            }
            res = scan_dependencies(cfg, apt_status_override=fake_apt)
            by_name = {item.name: item for item in res.items}

            self.assertEqual(by_name["missing-pkg"].status, STATUS_MISSING)
            self.assertEqual(by_name["missing-pkg"].available_version, "2.1.0")
            self.assertEqual(by_name["missing-pkg"].projects, ["my-proj"])
            self.assertTrue(by_name["missing-pkg"].requires_admin)

            # Alternative pkexec|policykit-1 satisfied by installed policykit-1
            self.assertEqual(by_name["policykit-1"].status, STATUS_UP_TO_DATE)
            # System upgradable package detected
            self.assertEqual(by_name["libssl3t64"].status, STATUS_UPGRADABLE)
            self.assertEqual(by_name["libssl3t64"].source_scope, "System")
            self.assertTrue(by_name["libssl3t64"].requires_admin)

    def test_admin_password_pipe_and_upgrade_dependencies(self) -> None:
        import io
        from deb_manager.deps import DependencyItem, STATUS_UPGRADABLE
        from deb_manager.installer import upgrade_dependencies, verify_admin_password

        with mock.patch("deb_manager.installer.os.geteuid", return_value=1000):
            with mock.patch("deb_manager.installer.subprocess.run") as run_mock:
                run_mock.return_value = mock.Mock(returncode=0)
                ok, _msg = verify_admin_password("secret-pw")
                self.assertTrue(ok)
                self.assertEqual(run_mock.call_args.args[0], ["sudo", "-S", "-k", "-v", "-p", ""])
                self.assertEqual(run_mock.call_args.kwargs["input"], "secret-pw\n")

            fake_proc_local = mock.Mock()
            fake_proc_local.stdin = io.StringIO()
            fake_proc_local.stdout = io.StringIO("updated lodash\n")
            fake_proc_local.wait.return_value = 0

            fake_proc_apt = mock.Mock()
            fake_proc_apt.stdin = io.StringIO()
            fake_proc_apt.stdout = io.StringIO("Setting up libssl3t64...\n")
            fake_proc_apt.wait.return_value = 0

            with tempfile.TemporaryDirectory() as tmp:
                local_dep = DependencyItem(
                    key="npm:app:lodash",
                    name="lodash",
                    ecosystem="npm",
                    source_scope="Project",
                    project_dir=Path(tmp),
                    status=STATUS_UPGRADABLE,
                    requires_admin=False,
                )
                with mock.patch(
                    "deb_manager.installer.subprocess.Popen",
                    side_effect=[fake_proc_local, fake_proc_apt],
                ) as popen_mock:
                    res = upgrade_dependencies(
                        ["libssl3t64"],
                        local_items=[local_dep],
                        use_pkexec=False,
                        admin_password="my-pw",
                    )
                self.assertTrue(res.success)
                self.assertEqual(popen_mock.call_count, 2)
                local_cmd = popen_mock.call_args_list[0].args[0]
                apt_cmd = popen_mock.call_args_list[1].args[0]
                self.assertEqual(local_cmd, ["npm", "update", "lodash"])
                self.assertEqual(apt_cmd[:4], ["sudo", "-S", "-k", "-p"])
                self.assertIn("libssl3t64", apt_cmd)

    def test_dependencies_tab_present_in_gui(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gio, GLib, Gtk
        except (ImportError, ValueError) as exc:
            self.skipTest(f"GTK 3 unavailable: {exc}")

        ok, _ = Gtk.init_check(None)
        if not ok:
            self.skipTest("No graphical display available for GTK 3 test")

        from deb_manager.deps import DependencyScanResult
        from deb_manager.gui import DebManagerApp
        from deb_manager.scanner import ScanResult

        app = DebManagerApp()
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        observed = {}

        def check_and_quit() -> bool:
            win = app.props.active_window
            if win is not None:
                if win.is_busy or win._dep_scan_in_progress:
                    return True
                observed["num_pages"] = win.notebook.get_n_pages()
                observed["tab1_label"] = win.notebook.get_tab_label_text(
                    win.notebook.get_nth_page(1)
                )
                observed["auth_mode"] = win.dep_auth_combo.get_active_id()
                observed["log_idx"] = win.log_tab_index
                observed["has_all_in_one"] = hasattr(win, "all_in_one_btn")
                observed["all_in_one_sensitive_when_zero"] = win.all_in_one_btn.get_sensitive()
                observed["dep_all_sensitive_when_zero"] = win.dep_upgrade_all_btn.get_sensitive()
                observed["dep_preview_sensitive_when_zero"] = win.dep_preview_btn.get_sensitive()
                observed["removal_hidden"] = not win.removal_panel.get_visible()
                observed["dep_removal_hidden"] = not win.dep_removal_panel.get_visible()
            app.quit()
            return False

        GLib.timeout_add(150, check_and_quit)
        with mock.patch("deb_manager.gui.scan_deb_packages", return_value=ScanResult()), \
             mock.patch("deb_manager.gui.scan_dependencies", return_value=DependencyScanResult()):
            app.run(None)

        self.assertEqual(observed["num_pages"], 4)
        self.assertEqual(observed["tab1_label"], "Update Manager & Dependencies")
        self.assertEqual(observed["auth_mode"], "password_prompt")
        self.assertEqual(observed["log_idx"], 3)
        self.assertTrue(observed["has_all_in_one"])
        self.assertTrue(observed["all_in_one_sensitive_when_zero"])
        self.assertTrue(observed["dep_all_sensitive_when_zero"])
        self.assertTrue(observed["dep_preview_sensitive_when_zero"])
        self.assertTrue(observed["removal_hidden"])
        self.assertTrue(observed["dep_removal_hidden"])

    def test_update_manager_categories_and_all_in_one_upgrade(self) -> None:
        import io
        from deb_manager.deps import DependencyItem, STATUS_UPGRADABLE, scan_dependencies
        from deb_manager.installer import run_all_in_one_upgrade

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            deb_file = root / "app_1.0.0_all.deb"
            deb_file.write_bytes(b"fake")

            cfg = AppConfig(watched_folders=[str(root)])
            fake_apt = {
                "linux-image-6.8.0-generic": (True, "6.8.0-1", "6.8.0-2", True),
                "openssl": (True, "3.0.1", "3.0.2", True),
            }
            fake_fp = [
                DependencyItem(
                    key="flatpak:user:com.example.App:stable",
                    name="Example App",
                    ecosystem="flatpak",
                    source_scope="Flatpak",
                    status=STATUS_UPGRADABLE,
                    requires_admin=False,
                    category="flatpak",
                    flatpak_scope="user",
                    flatpak_ref="com.example.App",
                )
            ]
            scan_res = scan_dependencies(cfg, apt_status_override=fake_apt, flatpak_override=fake_fp)
            by_name = {i.name: i for i in scan_res.items}
            self.assertEqual(by_name["linux-image-6.8.0-generic"].category, "kernel")
            self.assertEqual(scan_res.kernel_count, 1)
            self.assertEqual(scan_res.flatpak_count, 1)

            calls = []

            def fake_popen(cmd, **_kw):
                calls.append(cmd)
                p = mock.Mock()
                p.stdin = io.StringIO()
                p.stdout = io.StringIO("ok\n")
                p.wait.return_value = 0
                return p

            with mock.patch("deb_manager.installer.os.geteuid", return_value=1000), \
                 mock.patch("deb_manager.installer.subprocess.Popen", side_effect=fake_popen):
                res = run_all_in_one_upgrade(
                    deb_paths=[deb_file],
                    apt_packages=["linux-image-6.8.0-generic"],
                    flatpak_items=fake_fp,
                    local_items=[],
                    run_autoremove=True,
                    use_pkexec=False,
                    admin_password="pw",
                )
            self.assertTrue(res.success)
            # 1: .deb install, 2: apt install, 3: user flatpak update, 4: autoremove
            self.assertEqual(len(calls), 4)
            self.assertIn("--reinstall", calls[0])
            self.assertIn("linux-image-6.8.0-generic", calls[1])
            self.assertEqual(calls[2], ["flatpak", "update", "-y", "--noninteractive", "--user", "com.example.App"])
            self.assertIn("autoremove", calls[3])


class DeleteGuardTests(unittest.TestCase):
    def test_generated_guard_password_hidden_txt_and_verification(self) -> None:
        from deb_manager.__main__ import main as cli_main
        from deb_manager.guard import (
            ensure_guard_initialized,
            initialize_guard,
            is_guard_configured,
            verify_guard_password,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            (fake_home / ".local" / "share").mkdir(parents=True)
            guard_file = tmp_path / "config" / "delete_guard.json"

            self.assertFalse(is_guard_configured(guard_file))
            hidden_txt = initialize_guard(guard_path=guard_file, base_home=fake_home)

            # Created in a randomized hidden directory ending in .txt
            self.assertTrue(hidden_txt.is_file())
            self.assertEqual(hidden_txt.suffix, ".txt")
            self.assertTrue(hidden_txt.parent.name.startswith("."))
            self.assertTrue(hidden_txt.parent.parent.name.startswith("."))

            # Guard JSON stores salted hash, never plaintext password or hidden file path
            guard_raw = guard_file.read_text(encoding="utf-8")
            pw = hidden_txt.read_text(encoding="utf-8").strip().splitlines()[-1].strip()
            self.assertGreaterEqual(len(pw), 20)
            self.assertNotIn(pw, guard_raw)
            self.assertNotIn(str(hidden_txt), guard_raw)

            self.assertTrue(is_guard_configured(guard_file))
            self.assertTrue(verify_guard_password(pw, guard_path=guard_file))
            self.assertFalse(verify_guard_password("wrong-password", guard_path=guard_file))

            # ensure_guard_initialized does not overwrite an existing guard
            self.assertFalse(ensure_guard_initialized(guard_path=guard_file, base_home=fake_home))

            # CLI remove blocks wrong guard password and accepts the hidden .txt password
            with mock.patch("deb_manager.__main__.is_guard_configured", return_value=True), \
                 mock.patch(
                     "deb_manager.__main__.verify_guard_password",
                     side_effect=lambda cand: verify_guard_password(cand, guard_path=guard_file),
                 ), \
                 mock.patch("deb_manager.__main__.remove_packages") as rem_mock:
                rem_mock.return_value = mock.Mock(success=True)
                self.assertEqual(
                    cli_main(["remove", "face-id-login", "--guard-password", "wrong"]),
                    1,
                )
                rem_mock.assert_not_called()

                self.assertEqual(
                    cli_main(["remove", "face-id-login", "--guard-password", pw]),
                    0,
                )
                rem_mock.assert_called_once()

                # Protected app (deb-manager) cannot be deleted even with password, only upgraded
                err_buf = io.StringIO()
                with mock.patch("sys.stderr", err_buf):
                    rc_prot = cli_main(["remove", "deb-manager", "--guard-password", pw])
                self.assertEqual(rc_prot, 1)
                self.assertIn("protected", err_buf.getvalue().lower())

        control_text = Path(__file__).resolve().parents[1].joinpath("packaging/DEBIAN/control").read_text(encoding="utf-8")
        self.assertIn("Protected: yes", control_text)

    def test_no_remove_blocks_apt_removals_during_install(self) -> None:
        from deb_manager.installer import simulate_install_packages

        with tempfile.TemporaryDirectory() as tmp:
            deb = _build_test_deb(Path(tmp), "safe-app", "1.0.0")
            fake_proc = subprocess.CompletedProcess(
                args=["/usr/bin/apt-get"],
                returncode=0,
                stdout="The following packages will be REMOVED:\n  face-id-login\n",
                stderr="",
            )
            with mock.patch("subprocess.run", return_value=fake_proc) as run_mock:
                res = simulate_install_packages([deb])
            self.assertFalse(res.success)
            self.assertIn("--no-remove", run_mock.call_args.args[0])
            self.assertIn("blocked", res.message.lower())


class SystemWideUpgradeTests(unittest.TestCase):
    def test_scan_snap_and_fwupd_updates(self) -> None:
        from deb_manager.deps import scan_dependencies, scan_fwupd_updates, scan_snap_updates

        snap_out = (
            "Name     Version   Rev   Size    Publisher   Notes\n"
            "firefox  134.0     5432  270MB   mozilla**   -\n"
        )
        fwupd_json = json.dumps(
            {
                "Devices": [
                    {
                        "Name": "System Firmware",
                        "DeviceId": "dev-1",
                        "Version": "1.0.0",
                        "Releases": [{"Version": "1.0.1"}],
                    }
                ]
            }
        )

        with mock.patch("deb_manager.deps.shutil.which", return_value="/usr/bin/snap"), \
             mock.patch(
                 "deb_manager.deps.subprocess.run",
                 return_value=subprocess.CompletedProcess(["snap"], 0, snap_out, ""),
             ):
            snaps = scan_snap_updates()
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0].name, "firefox")
        self.assertEqual(snaps[0].ecosystem, "snap")

        with mock.patch("deb_manager.deps.shutil.which", return_value="/usr/bin/fwupdmgr"), \
             mock.patch(
                 "deb_manager.deps.subprocess.run",
                 return_value=subprocess.CompletedProcess(["fwupdmgr"], 0, fwupd_json, ""),
             ):
            fws = scan_fwupd_updates()
        self.assertEqual(len(fws), 1)
        self.assertEqual(fws[0].name, "System Firmware")
        self.assertEqual(fws[0].available_version, "1.0.1")

        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(watched_folders=[tmp])
            res = scan_dependencies(
                cfg,
                apt_status_override={"curl": (True, "8.5.0-1", "8.5.0-2", True)},
                flatpak_override=[],
                snap_override=snaps,
                fwupd_override=fws,
            )
            self.assertEqual(res.snap_count, 1)
            self.assertEqual(res.fwupd_count, 1)
            self.assertEqual(res.upgradable_count, 3)

    def test_simulate_and_run_full_system_upgrade(self) -> None:
        from deb_manager.installer import (
            run_all_in_one_upgrade,
            simulate_system_upgrade,
            upgrade_system_apt,
        )

        sim_proc = subprocess.CompletedProcess(
            ["/usr/bin/apt-get", "-s", "upgrade", "--with-new-pkgs"],
            0,
            "1 upgraded, 0 newly installed, 0 to remove.\n",
            "",
        )
        with mock.patch("deb_manager.installer.subprocess.run", return_value=sim_proc) as run_mock:
            sim = simulate_system_upgrade(full_upgrade=False)
        self.assertTrue(sim.success)
        self.assertEqual(run_mock.call_args.args[0], ["/usr/bin/apt-get", "-s", "upgrade", "--with-new-pkgs"])

        calls = []

        def fake_popen(cmd, **_kw):
            calls.append(cmd)
            p = mock.Mock()
            p.stdin = io.StringIO()
            p.stdout = io.StringIO("ok\n")
            p.wait.return_value = 0
            return p

        with mock.patch("deb_manager.installer.os.geteuid", return_value=1000), \
             mock.patch("deb_manager.installer.subprocess.Popen", side_effect=fake_popen):
            upg_res = upgrade_system_apt(full_upgrade=True, use_pkexec=False, admin_password="pw")
        self.assertTrue(upg_res.success)
        self.assertIn("dist-upgrade", calls[0])

        calls.clear()
        with mock.patch("deb_manager.installer.os.geteuid", return_value=1000), \
             mock.patch("deb_manager.installer.subprocess.Popen", side_effect=fake_popen), \
             mock.patch("deb_manager.installer.shutil.which", return_value="/usr/bin/tool"), \
             mock.patch("deb_manager.installer._has_flatpak_apps", side_effect=[True, True]):
            all_res = run_all_in_one_upgrade(
                deb_paths=[],
                apt_packages=[],
                run_autoremove=True,
                use_pkexec=False,
                admin_password="pw",
                refresh_sources=True,
                upgrade_system_apt_all=True,
                full_upgrade=False,
                upgrade_all_flatpaks=True,
                upgrade_all_snaps=True,
                upgrade_firmware=True,
            )
        self.assertTrue(all_res.success)
        flat_cmds = [" ".join(c) for c in calls]
        self.assertTrue(any("/usr/bin/apt-get update" in c for c in flat_cmds))
        self.assertTrue(any("/usr/bin/apt-get upgrade -y --with-new-pkgs" in c for c in flat_cmds))
        self.assertTrue(any("flatpak update -y --noninteractive --user" in c for c in flat_cmds))
        self.assertTrue(any("flatpak update -y --noninteractive --system" in c for c in flat_cmds))
        self.assertTrue(any("snap refresh" in c for c in flat_cmds))
        self.assertTrue(any("fwupdmgr update -y" in c for c in flat_cmds))
        self.assertTrue(any("/usr/bin/apt-get autoremove -y" in c for c in flat_cmds))

    def test_cli_scan_system_refresh_and_upgrade(self) -> None:
        from deb_manager.deps import DependencyItem, DependencyScanResult, STATUS_UPGRADABLE
        from deb_manager.installer import ActionResult
        from deb_manager.scanner import ScanResult

        fake_dep_res = DependencyScanResult(
            items=[
                DependencyItem(
                    key="apt:curl",
                    name="curl",
                    ecosystem="apt-system",
                    source_scope="System",
                    projects=["System (APT)"],
                    installed_version="8.5.0-1",
                    available_version="8.5.0-2",
                    status=STATUS_UPGRADABLE,
                    requires_admin=True,
                    category="security",
                )
            ],
            upgradable_count=1,
            security_count=1,
            admin_needed_count=1,
        )

        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(watched_folders=[tmp])
            with mock.patch("deb_manager.__main__.ensure_dirs"), \
                 mock.patch("deb_manager.__main__.load_config", return_value=cfg), \
                 mock.patch("deb_manager.__main__.scan_deb_packages", return_value=ScanResult()), \
                 mock.patch("deb_manager.__main__.scan_dependencies", return_value=fake_dep_res):
                out = io.StringIO()
                with mock.patch("sys.stdout", out):
                    rc = cli_main(["scan", "--system", "--json"])
                self.assertEqual(rc, 0)
                parsed = json.loads(out.getvalue())
                self.assertEqual(parsed["system_summary"]["security_count"], 1)
                self.assertEqual(parsed["system_updates"][0]["name"], "curl")

                with mock.patch(
                    "deb_manager.__main__.refresh_apt_cache",
                    return_value=ActionResult(True, 0, "ok"),
                ) as ref_mock:
                    out_ref = io.StringIO()
                    with mock.patch("sys.stdout", out_ref):
                        rc_ref = cli_main(["refresh", "--sudo"])
                    self.assertEqual(rc_ref, 0)
                    self.assertFalse(ref_mock.call_args.kwargs["use_pkexec"])

                with mock.patch(
                    "deb_manager.__main__.simulate_system_upgrade",
                    return_value=ActionResult(True, 0, "ok", output="Inst curl\n"),
                ) as sim_mock:
                    out_dry = io.StringIO()
                    with mock.patch("sys.stdout", out_dry):
                        rc_dry = cli_main(["upgrade", "--dry-run"])
                    self.assertEqual(rc_dry, 0)
                    sim_mock.assert_called_once_with(full_upgrade=False)

                with mock.patch(
                    "deb_manager.__main__.run_all_in_one_upgrade",
                    return_value=ActionResult(True, 0, "done"),
                ) as upg_mock:
                    rc_upg = cli_main(
                        ["upgrade", "--yes", "--refresh", "--full-upgrade", "--firmware", "--autoremove", "--sudo"]
                    )
                    self.assertEqual(rc_upg, 0)
                    kw = upg_mock.call_args.kwargs
                    self.assertTrue(kw["refresh_sources"])
                    self.assertTrue(kw["upgrade_system_apt_all"])
                    self.assertTrue(kw["full_upgrade"])
                    self.assertTrue(kw["upgrade_firmware"])
                    self.assertTrue(kw["run_autoremove"])
                    self.assertFalse(kw["use_pkexec"])


if __name__ == "__main__":
    unittest.main()
