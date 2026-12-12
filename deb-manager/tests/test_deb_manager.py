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

            with mock.patch("deb_manager.__main__.remove_packages") as rem_mock:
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


if __name__ == "__main__":
    unittest.main()
