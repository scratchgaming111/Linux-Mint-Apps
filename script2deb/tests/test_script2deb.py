"""Unit and integration tests for Script2Deb."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from script2deb import __version__
from script2deb.builder import (
    BuildConfig,
    build_deb,
    default_build_config,
    detect_png_dimensions,
    preview_bundled_files,
    sanitize_single_line,
    validate_build_config,
)
from script2deb.cli import main as cli_main
from script2deb.config import UserConfig, load_config, save_config
from script2deb.inspector import (
    detect_elf_arch,
    detect_suggested_depends,
    inspect_script,
    sanitize_command_name,
    sanitize_package_name,
)
from script2deb.manager import (
    RunnerProcess,
    build_launch_command,
    bump_patch_version,
    read_package_manifest,
    run_installer_once,
)


def _make_elf_header(ei_class: int, ei_data: int, e_machine: int) -> bytes:
    endian = "<" if ei_data == 1 else ">"
    ident = bytes([0x7F, ord("E"), ord("L"), ord("F"), ei_class, ei_data, 1]) + bytes(9)
    return ident + struct.pack(f"{endian}HH", 2, e_machine)


def _make_png(width: int, height: int) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"


class Script2DebTests(unittest.TestCase):
    def test_version_is_1_1_0(self) -> None:
        self.assertEqual(__version__, "1.1.0")

    def test_name_sanitization(self) -> None:
        self.assertEqual(sanitize_package_name("My_Cool_Tool.sh"), "my-cool-tool")
        self.assertEqual(sanitize_package_name("NVIDIA-Linux-x86_64.run"), "nvidia-linux-x86-64")
        self.assertEqual(sanitize_command_name("backup_tool.py"), "backup_tool")

    def test_elf_arch_parsing(self) -> None:
        self.assertEqual(detect_elf_arch(_make_elf_header(2, 1, 62)), "amd64")
        self.assertEqual(detect_elf_arch(_make_elf_header(1, 1, 3)), "i386")
        self.assertEqual(detect_elf_arch(_make_elf_header(2, 1, 183)), "arm64")
        self.assertEqual(detect_elf_arch(_make_elf_header(1, 1, 40)), "armhf")
        self.assertEqual(detect_elf_arch(_make_elf_header(2, 1, 243)), "riscv64")

        with mock.patch("script2deb.inspector._detect_host_arch", return_value="amd64") as host_mock:
            self.assertEqual(detect_elf_arch(_make_elf_header(2, 1, 999)), "amd64")
            host_mock.assert_called_once()

    def test_inspect_elf_file_sets_detected_arch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_path = Path(tmp) / "armtool"
            bin_path.write_bytes(_make_elf_header(2, 1, 183) + b"\x00" * 64)
            analysis = inspect_script(bin_path)
            self.assertTrue(analysis.is_elf)
            self.assertEqual(analysis.recommended_arch, "arm64")
            self.assertEqual(analysis.suggested_depends, [])

    def test_suggested_depends_detection(self) -> None:
        script_text = (
            "#!/usr/bin/env bash\n"
            "# comment mentioning ffmpeg and sqlite3 should be ignored\n"
            "curl -s https://example.com | jq '.ok'\n"
            "notify-send 'Done'\n"
            "echo ok | wl-copy\n"
            "pkexec true\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "net_tool.sh"
            script.write_text(script_text, encoding="utf-8")
            analysis = inspect_script(script)
            self.assertEqual(analysis.recommended_depends, ["bash"])
            self.assertEqual(
                analysis.suggested_depends,
                ["curl", "jq", "libnotify-bin", "wl-clipboard", "pkexec"],
            )
            self.assertEqual(detect_suggested_depends("curl ok", existing_depends=["curl"]), [])

    def test_inspect_bash_crlf_missing_exec(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "hello_world.sh"
            script.write_bytes(b"#!/usr/bin/env bash\r\necho hello\r\n")
            analysis = inspect_script(script)

            self.assertEqual(analysis.detected_kind, "Bash Shell Script")
            self.assertTrue(analysis.has_crlf)
            self.assertFalse(analysis.is_executable)
            self.assertEqual(analysis.recommended_depends, ["bash"])
            self.assertEqual(analysis.recommended_mode, "package")
            self.assertEqual(analysis.recommended_arch, "all")

    def test_inspect_hybrid_run_installer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_file = Path(tmp) / "driver-setup.run"
            run_file.write_bytes(
                b"#!/bin/sh\n# Makeself 2.4.0\necho installing\nexit 0\n__ARCHIVE_BELOW__\n\x00\x01\x02\x03"
            )
            analysis = inspect_script(run_file)
            self.assertTrue(analysis.is_hybrid_installer)
            self.assertEqual(analysis.recommended_mode, "installer")
            self.assertTrue(analysis.recommended_run_in_dir)
            cfg = default_build_config(analysis, user_config=UserConfig())
            self.assertFalse(cfg.fix_crlf)

    def test_png_dimension_parsing_and_icon_staging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            icon = tmp_path / "app.png"
            icon.write_bytes(_make_png(48, 48))
            self.assertEqual(detect_png_dimensions(icon), (48, 48))

            script = tmp_path / "icon_app.sh"
            script.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            cfg = default_build_config(inspect_script(script), user_config=UserConfig())
            cfg.icon_path = icon
            res = build_deb(cfg, tmp_path / "out")

            contents = subprocess.run(
                ["dpkg-deb", "-c", str(res.deb_path)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertIn("/usr/share/icons/hicolor/48x48/apps/icon-app.png", contents)

            ctrl_dir = tmp_path / "ctrl"
            subprocess.run(["dpkg-deb", "-e", str(res.deb_path), str(ctrl_dir)], check=True)
            postinst = (ctrl_dir / "postinst").read_text(encoding="utf-8")
            postrm = (ctrl_dir / "postrm").read_text(encoding="utf-8")
            self.assertIn("gtk-update-icon-cache", postinst)
            self.assertIn("gtk-update-icon-cache", postrm)

    def test_systemd_user_unit_generation_and_full_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            script = tmp_path / "bg_sync.sh"
            script.write_text("#!/bin/bash\necho running\n", encoding="utf-8")
            cfg = default_build_config(inspect_script(script), user_config=UserConfig())
            cfg.install_systemd_user = True
            cfg.maintainer = "Tester <tester@example.com>"
            cfg.desktop_category = "System"
            res = build_deb(cfg, tmp_path / "out")

            extract_dir = tmp_path / "extracted"
            subprocess.run(["dpkg-deb", "-x", str(res.deb_path), str(extract_dir)], check=True)

            unit_file = extract_dir / "usr/lib/systemd/user/bg-sync.service"
            self.assertTrue(unit_file.is_file())
            unit_text = unit_file.read_text(encoding="utf-8")
            self.assertIn("ExecStart=/usr/bin/bg_sync", unit_text)
            self.assertIn("WantedBy=default.target", unit_text)

            manifest_dir = extract_dir / "usr/share/script2deb/manifests"
            manifest = read_package_manifest("bg-sync", manifest_dir=manifest_dir)
            self.assertIsNotNone(manifest)
            assert manifest is not None
            self.assertTrue(manifest["install_systemd_user"])
            self.assertEqual(manifest["maintainer"], "Tester <tester@example.com>")
            self.assertEqual(manifest["desktop_category"], "System")
            self.assertEqual(manifest["depends"], ["bash"])

    def test_manifest_backwards_compatibility_and_patch_bump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp)
            legacy_manifest = {
                "builder_version": "1.0.0",
                "package_name": "legacy-tool",
                "version": "1.0.0",
                "command_name": "legacy_tool",
                "app_name": "Legacy Tool",
                "detected_kind": "Bash Shell Script",
                "desktop_entry": True,
                "run_in_terminal": True,
                "autostart": False,
            }
            (mdir / "legacy-tool.json").write_text(json.dumps(legacy_manifest), encoding="utf-8")
            loaded = read_package_manifest("legacy-tool", manifest_dir=mdir)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["builder_version"], "1.0.0")
            self.assertEqual(bump_patch_version("1.0.0"), "1.0.1")
            self.assertEqual(bump_patch_version("2.3"), "2.3.1")
            self.assertEqual(bump_patch_version("1.2.9"), "1.2.10")

    def test_safe_bundling_excludes_and_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "myproj"
            proj.mkdir()
            main_script = proj / "tool.sh"
            main_script.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            (proj / "helper.txt").write_text("data", encoding="utf-8")
            (proj / "old.deb").write_bytes(b"deb")
            for ignored in (".git", "__pycache__", ".venv", "venv", "node_modules", "build", "dist"):
                d = proj / ignored
                d.mkdir()
                (d / "skip.txt").write_text("ignored", encoding="utf-8")

            preview = preview_bundled_files(main_script, bundle_parent_dir=True)
            rels = [e.rel_path for e in preview.entries]
            self.assertEqual(rels.count("tool.sh"), 1)
            self.assertIn("helper.txt", rels)
            self.assertNotIn("old.deb", rels)
            for ignored in (".git/skip.txt", "__pycache__/skip.txt", "venv/skip.txt", "node_modules/skip.txt"):
                self.assertNotIn(ignored, rels)
            self.assertEqual(preview.warnings, [])

            # Test >200 files warning and CLI --force-bundle gate
            many_dir = Path(tmp) / "huge"
            many_dir.mkdir()
            huge_script = many_dir / "main.sh"
            huge_script.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            for i in range(205):
                (many_dir / f"f_{i:03d}.txt").write_text("x", encoding="utf-8")
            huge_preview = preview_bundled_files(huge_script, bundle_parent_dir=True)
            self.assertIsNotNone(huge_preview.large_bundle_warning)

            out_dir = Path(tmp) / "out_huge"
            self.assertEqual(
                cli_main(["build", str(huge_script), "--bundle-dir", "--out", str(out_dir)]),
                1,
            )
            self.assertEqual(
                cli_main(["build", str(huge_script), "--bundle-dir", "--force-bundle", "--out", str(out_dir)]),
                0,
            )

            # Test unsafe directory warning (~/Downloads)
            fake_home = Path(tmp) / "fakehome"
            downloads = fake_home / "Downloads"
            downloads.mkdir(parents=True)
            dl_script = downloads / "dl.sh"
            dl_script.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            with mock.patch("pathlib.Path.home", return_value=fake_home):
                dl_preview = preview_bundled_files(dl_script, bundle_parent_dir=True)
            self.assertIsNotNone(dl_preview.unsafe_dir_warning)
            self.assertIn("~/Downloads", dl_preview.unsafe_dir_warning or "")

    def test_metadata_sanitization(self) -> None:
        self.assertEqual(sanitize_single_line("Hello\nInjected: yes\x00\r\n"), "Hello Injected: yes")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            script = tmp_path / "clean_app.sh"
            script.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            cfg = BuildConfig(
                source_path=script,
                package_name="clean-app",
                command_name="clean_app",
                version="1.0.0",
                maintainer="User\nInjected: bad",
                description="Line one\nDepends: evil",
                app_name="My App\r\nExec=bad",
                desktop_category="Utility\nTerminal=true",
            )
            res = build_deb(cfg, tmp_path / "out")

            ctrl_dir = tmp_path / "ctrl"
            subprocess.run(["dpkg-deb", "-e", str(res.deb_path), str(ctrl_dir)], check=True)
            ctrl_text = (ctrl_dir / "control").read_text(encoding="utf-8")
            self.assertIn("Maintainer: User Injected: bad\n", ctrl_text)
            self.assertNotIn("\nInjected:", ctrl_text)
            self.assertNotIn("\nDepends: evil", ctrl_text)

            extract_dir = tmp_path / "ext"
            subprocess.run(["dpkg-deb", "-x", str(res.deb_path), str(extract_dir)], check=True)
            desktop_text = (extract_dir / "usr/share/applications/clean-app.desktop").read_text(encoding="utf-8")
            self.assertIn("Name=My App Exec=bad\n", desktop_text)
            self.assertIn("Categories=Utility Terminal=true;\n", desktop_text)

            # Reject version with embedded newline
            bad_cfg = BuildConfig(source_path=script, package_name="clean-app", command_name="clean_app", version="1.0.0\nEvil: 1")
            with self.assertRaises(ValueError):
                validate_build_config(bad_cfg)

    def test_user_config_persistence_and_cli_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_file = tmp_path / "config.json"
            save_config(
                UserConfig(maintainer="Alice <alice@example.org>", default_output_dir=str(tmp_path), default_category="Projects"),
                config_path=cfg_file,
            )
            loaded = load_config(config_path=cfg_file)
            self.assertEqual(loaded.maintainer, "Alice <alice@example.org>")
            self.assertEqual(loaded.default_category, "Projects")

            script = tmp_path / "cli_sample.py"
            script.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")
            out_dir = tmp_path / "dist"
            self.assertEqual(
                cli_main([
                    "build",
                    str(script),
                    "--maintainer",
                    "Bob <bob@example.org>",
                    "--systemd-user",
                    "--out",
                    str(out_dir),
                ]),
                0,
            )
            deb_file = next(out_dir.glob("*.deb"))
            info = subprocess.run(["dpkg-deb", "-I", str(deb_file)], capture_output=True, text=True, check=True).stdout
            self.assertIn("Maintainer: Bob <bob@example.org>", info)
            contents = subprocess.run(["dpkg-deb", "-c", str(deb_file)], capture_output=True, text=True, check=True).stdout
            self.assertIn("/usr/lib/systemd/user/cli-sample.service", contents)

    def test_build_deb_from_sh_and_verify_contents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            script = tmp_path / "greet_tool.sh"
            script.write_bytes(b"#!/bin/bash\r\necho \"hi $1\"\r\n")
            out_dir = tmp_path / "out"

            analysis = inspect_script(script)
            cfg = default_build_config(analysis, user_config=UserConfig())
            cfg.autostart = True
            res = build_deb(cfg, out_dir)

            self.assertTrue(res.deb_path.is_file())

            info = subprocess.run(
                ["dpkg-deb", "-I", str(res.deb_path)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertIn("Package: greet-tool", info)
            self.assertIn("Depends: bash", info)

            contents = subprocess.run(
                ["dpkg-deb", "-c", str(res.deb_path)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertIn("/usr/bin/greet_tool", contents)
            self.assertIn("/opt/script2deb/greet-tool/greet_tool.sh", contents)
            self.assertIn("/usr/share/applications/greet-tool.desktop", contents)
            self.assertIn("/etc/xdg/autostart/greet-tool.desktop", contents)
            self.assertIn("/usr/share/script2deb/manifests/greet-tool.json", contents)

            extract_dir = tmp_path / "extracted"
            subprocess.run(["dpkg-deb", "-x", str(res.deb_path), str(extract_dir)], check=True)
            packaged_script = extract_dir / "opt/script2deb/greet-tool/greet_tool.sh"
            self.assertNotIn(b"\r\n", packaged_script.read_bytes())
            self.assertTrue(os.access(packaged_script, os.X_OK))

            manifest = json.loads(
                (extract_dir / "usr/share/script2deb/manifests/greet-tool.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["command_name"], "greet_tool")

    def test_reserved_command_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "bash"
            script.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            cfg = BuildConfig(
                source_path=script,
                package_name="safe-name",
                command_name="bash",
            )
            with self.assertRaises(ValueError):
                validate_build_config(cfg)

    def test_run_installer_once_interactive_and_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "prompt.sh"
            script.write_text("#!/bin/sh\nprintf 'Continue? [y/N]: '\nread ans\necho \"got:$ans\"\n", encoding="utf-8")
            lines: list[str] = []
            rp = RunnerProcess()

            def feeder() -> None:
                for _ in range(50):
                    if any("[y/N]" in ln for ln in lines):
                        rp.send_input("y")
                        return
                    time.sleep(0.02)

            t = threading.Thread(target=feeder, daemon=True)
            t.start()
            rc = run_installer_once(script, on_output=lines.append, use_pkexec=False, runner_process=rp)
            t.join(timeout=2)
            self.assertEqual(rc, 0)
            self.assertIn("got:y", "".join(lines))

            # Verify RunnerProcess.terminate stops a sleeping script
            sleeper = Path(tmp) / "sleep.sh"
            sleeper.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
            rp2 = RunnerProcess()
            stopper = threading.Timer(0.15, rp2.terminate)
            stopper.start()
            rc2 = run_installer_once(sleeper, on_output=lambda _s: None, use_pkexec=False, runner_process=rp2)
            stopper.join(timeout=2)
            self.assertNotEqual(rc2, 0)

    def test_build_launch_command_gui_and_terminal(self) -> None:
        with mock.patch("shutil.which") as which_mock:
            which_mock.side_effect = lambda name: "/usr/bin/mygui" if name == "mygui" else None
            self.assertEqual(build_launch_command("mygui", run_in_terminal=False), ["/usr/bin/mygui"])

            def which_gnome(name: str):
                if name == "mycli":
                    return "/usr/bin/mycli"
                if name == "gnome-terminal":
                    return "/usr/bin/gnome-terminal"
                return None

            which_mock.side_effect = which_gnome
            cmd = build_launch_command("mycli", run_in_terminal=True)
            self.assertEqual(cmd[:3], ["/usr/bin/gnome-terminal", "--", "sh"])

    def test_gui_activate_and_open_reuse_window(self) -> None:
        from gi.repository import Gio
        from script2deb import gui

        fake_win = mock.MagicMock()
        app = gui.Script2DebApp()
        self.assertTrue(bool(app.get_flags() & Gio.ApplicationFlags.HANDLES_OPEN))

        with mock.patch.object(gui, "Script2DebWindow", return_value=fake_win) as win_cls:
            app.do_activate()
        win_cls.assert_called_once_with(app, initial_file=None)
        fake_win.show_all.assert_called_once_with()
        fake_win.present.assert_called_once_with()

        # Simulate opening a second file while window is already active
        fake_file = mock.MagicMock()
        fake_file.get_path.return_value = "/tmp/second.sh"
        with mock.patch.object(type(app), "props", new_callable=mock.PropertyMock) as props_mock:
            props_mock.return_value.active_window = fake_win
            app.do_open([fake_file], 1, "")
        fake_win.load_script.assert_called_once_with("/tmp/second.sh")
        fake_win.stack.set_visible_child_name.assert_called_once_with("package")
        self.assertEqual(fake_win.present.call_count, 2)


if __name__ == "__main__":
    unittest.main()
