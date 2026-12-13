"""Unit tests for Script Runner auth, file detection, and execution engine."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from script_runner.auth import AdminSession, LOCKOUT_SECONDS, MAX_FAILED_ATTEMPTS, verify_admin_password
from script_runner.detector import ScriptKind, collect_dropped_items, inspect_file, parse_dropped_uris
from script_runner.runner import (
    PtyProcessRunner,
    build_execution_plan,
    parse_extra_args,
    strip_ansi,
)


def _fake_elf_header(e_machine: int = 62, ei_class: int = 2) -> bytes:
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = ei_class
    header[5] = 1  # little endian
    header[6] = 1
    struct.pack_into("<H", header, 18, e_machine)
    return bytes(header)


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class AuthTests(unittest.TestCase):
    def test_rejects_empty_and_control_passwords(self) -> None:
        self.assertFalse(verify_admin_password("").ok)
        self.assertFalse(verify_admin_password("bad\npass").ok)

    def test_verify_success_and_sudoers_errors(self) -> None:
        def ok_runner(cmd, *, input_text, timeout, env):
            self.assertEqual(input_text, "secret\n")
            self.assertIn("-S", cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        res = verify_admin_password("secret", username="linux", runner=ok_runner)
        self.assertTrue(res.ok)
        self.assertTrue(res.is_admin)

        def not_sudoer(cmd, *, input_text, timeout, env):
            return subprocess.CompletedProcess(
                cmd, 1, "", "linux is not in the sudoers file.  This incident will be reported."
            )

        res2 = verify_admin_password("secret", username="linux", runner=not_sudoer)
        self.assertFalse(res2.ok)
        self.assertIn("does not have admin", res2.message)

        def wrong_pw(cmd, *, input_text, timeout, env):
            return subprocess.CompletedProcess(cmd, 1, "", "Sorry, try again.")

        res3 = verify_admin_password("wrong", username="linux", runner=wrong_pw)
        self.assertFalse(res3.ok)
        self.assertIn("Incorrect admin password", res3.message)

    def test_session_lockout_and_lock_clears_secret(self) -> None:
        clock = FakeClock()

        def runner(cmd, *, input_text, timeout, env):
            if input_text == "correct\n":
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return subprocess.CompletedProcess(cmd, 1, "", "Sorry, try again.")

        session = AdminSession(username="linux", runner=runner, clock=clock)
        self.assertFalse(session.unlocked)
        self.assertIsNone(session.get_password())

        for _ in range(MAX_FAILED_ATTEMPTS):
            r = session.unlock("bad")
            self.assertFalse(r.ok)

        self.assertGreater(session.remaining_lockout_seconds(), 0)
        blocked = session.unlock("correct")
        self.assertFalse(blocked.ok)
        self.assertIn("Too many failed attempts", blocked.message)

        clock.advance(LOCKOUT_SECONDS + 1)
        unlocked = session.unlock("correct")
        self.assertTrue(unlocked.ok)
        self.assertTrue(session.unlocked)
        self.assertEqual(session.get_password(), "correct")

        session.lock(clear_sudo_cache=False)
        self.assertFalse(session.unlocked)
        self.assertIsNone(session.get_password())


class DetectorTests(unittest.TestCase):
    def test_parse_dropped_uris(self) -> None:
        payload = (
            "# comment\n"
            "file:///home/linux/Downloads/my%20app.deb\n"
            "file://localhost/tmp/install.run\n"
            "https://example.com/ignored.deb\n"
            "'/tmp/setup.sh'\n"
        )
        paths = parse_dropped_uris(payload)
        self.assertEqual(
            paths,
            [
                Path("/home/linux/Downloads/my app.deb"),
                Path("/tmp/install.run"),
                Path("/tmp/setup.sh"),
            ],
        )

    def test_detects_deb_sh_run_py_elf_and_folders(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # .deb (simulated ar archive header)
            deb_file = root / "sample.deb"
            deb_file.write_bytes(b"!<arch>\n")
            deb_item = inspect_file(deb_file)
            self.assertEqual(deb_item.kind, ScriptKind.DEB)
            self.assertTrue(deb_item.recommended_admin)

            # .sh with CRLF and admin hint
            sh_file = root / "setup.sh"
            sh_file.write_bytes(b"#!/usr/bin/env bash\r\nsystemctl restart foo\r\n")
            sh_item = inspect_file(sh_file)
            self.assertEqual(sh_item.kind, ScriptKind.SHELL)
            self.assertEqual(sh_item.interpreter, "bash")
            self.assertTrue(sh_item.has_crlf)
            self.assertTrue(sh_item.recommended_admin)

            # .run Makeself hybrid
            run_file = root / "installer.run"
            run_file.write_bytes(b"#!/bin/sh\n# Makeself 2.4\n__ARCHIVE_BELOW__\n\x00\x01\x02")
            run_item = inspect_file(run_file)
            self.assertEqual(run_item.kind, ScriptKind.RUN)
            self.assertEqual(run_item.interpreter, "sh")
            self.assertTrue(run_item.recommended_admin)

            # .run ELF binary
            elf_run = root / "driver.run"
            elf_run.write_bytes(_fake_elf_header(62))
            elf_run_item = inspect_file(elf_run)
            self.assertEqual(elf_run_item.kind, ScriptKind.RUN)
            self.assertTrue(elf_run_item.is_elf)
            self.assertEqual(elf_run_item.arch, "amd64")

            # .py script
            py_file = root / "tool.py"
            py_file.write_text("#!/usr/bin/env python3\nprint('hi')\n", encoding="utf-8")
            py_item = inspect_file(py_file)
            self.assertEqual(py_item.kind, ScriptKind.PYTHON)
            self.assertFalse(py_item.recommended_admin)

            # Extensionless shebang script
            extless = root / "mytool"
            extless.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            ext_item = inspect_file(extless)
            self.assertEqual(ext_item.kind, ScriptKind.SHELL)

            # Unsupported file
            txt = root / "notes.txt"
            txt.write_text("just notes\n", encoding="utf-8")
            txt_item = inspect_file(txt)
            self.assertEqual(txt_item.kind, ScriptKind.UNKNOWN)
            self.assertFalse(txt_item.is_supported)

            # Folder collection ignores .txt and collects supported items
            items, skipped = collect_dropped_items([root])
            names = {i.name for i in items}
            self.assertEqual(
                names,
                {"sample.deb", "setup.sh", "installer.run", "driver.run", "tool.py", "mytool"},
            )
            self.assertEqual(skipped, [])


class RunnerTests(unittest.TestCase):
    def test_strip_ansi_and_args_parsing(self) -> None:
        self.assertEqual(strip_ansi("\x1b[32mOK\x1b[0m\r\nDone"), "OK\nDone")
        args, err = parse_extra_args('--flag "hello world"')
        self.assertIsNone(err)
        self.assertEqual(args, ["--flag", "hello world"])
        _, bad_err = parse_extra_args('"unclosed')
        self.assertIsNotNone(bad_err)

    def test_build_execution_plan_and_pty_execution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # .deb plan (dry-run and install)
            deb_file = root / "app.deb"
            deb_file.write_bytes(b"!<arch>\n")
            deb_item = inspect_file(deb_file)

            sim_plan = build_execution_plan(deb_item, run_as_admin=True, dry_run=True)
            self.assertFalse(sim_plan.use_sudo)
            self.assertIn("-s", sim_plan.argv)

            inst_plan = build_execution_plan(deb_item, run_as_admin=False, dry_run=False)
            self.assertTrue(inst_plan.use_sudo)
            self.assertIn("install", inst_plan.argv)

            # CRLF .sh script executed via PtyProcessRunner
            sh_file = root / "hello.sh"
            sh_file.write_bytes(b"#!/bin/bash\r\necho \"ARG:$1\"\r\n")
            sh_item = inspect_file(sh_file)
            plan = build_execution_plan(sh_item, run_as_admin=False, extra_args=["mint"])
            self.assertIsNotNone(plan.temp_file)
            temp_path = plan.temp_file

            chunks: list[str] = []
            runner = PtyProcessRunner()
            res = runner.run(plan, admin_password=None, on_output=chunks.append)
            self.assertTrue(res.success, res.message)
            self.assertEqual(res.returncode, 0)
            self.assertIn("ARG:mint", "".join(chunks))
            self.assertFalse(temp_path.exists())

    def test_pty_interactive_stdin_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sh_file = Path(td) / "prompt.sh"
            sh_file.write_text(
                "#!/bin/bash\nprintf 'ASK:'\nread -r ans\necho \"GOT:$ans\"\n",
                encoding="utf-8",
            )
            item = inspect_file(sh_file)
            plan = build_execution_plan(item, run_as_admin=False)
            runner = PtyProcessRunner()
            chunks: list[str] = []
            sent = False

            def on_out(txt: str) -> None:
                nonlocal sent
                chunks.append(txt)
                if not sent and "ASK:" in "".join(chunks):
                    sent = runner.send_input("yes\n")

            res = runner.run(plan, admin_password=None, on_output=on_out)
            self.assertTrue(res.success, res.message)
            self.assertTrue(sent)
            self.assertIn("GOT:yes", "".join(chunks))


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gio, GLib, Gtk
            from script_runner.gui import ScriptRunnerWindow

            if not Gtk.init_check()[0]:
                raise unittest.SkipTest("GTK display not available")
            cls.Gio = Gio
            cls.GLib = GLib
            cls.Gtk = Gtk
            cls.ScriptRunnerWindow = ScriptRunnerWindow
            cls.app = Gtk.Application(
                application_id="org.linux.ScriptRunner.Tests",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )
            cls.app.register()
        except Exception as exc:
            raise unittest.SkipTest(f"GTK GUI tests unavailable: {exc}")

    def _pump_events(self, duration: float = 0.05) -> None:
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            while self.Gtk.events_pending():
                self.Gtk.main_iteration_do(False)
            time.sleep(0.005)

    def test_launches_in_standard_mode_and_runs_without_admin(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sh_file = Path(td) / "hello.sh"
            sh_file.write_text("#!/bin/bash\necho 'STD_OK'\n", encoding="utf-8")

            session = AdminSession(
                username="linux",
                runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
            )
            win = self.ScriptRunnerWindow(self.app, initial_paths=[sh_file], session=session)
            try:
                self.assertFalse(session.unlocked)
                self.assertTrue(win.mode_badge.get_text().startswith("Standard:"))
                self.assertEqual(win.admin_btn.get_label(), "Unlock Admin")
                self.assertEqual(len(win._rows), 1)

                row = win._rows[0]
                self.assertEqual(row.run_btn.get_label(), "Run")
                self.assertIsNotNone(row.run_admin_btn)
                self.assertEqual(row.run_admin_btn.get_label(), "Run as Admin")

                with mock.patch.object(win, "_prompt_admin_auth") as prompt_mock:
                    row.run_btn.clicked()
                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline:
                        self._pump_events(0.02)
                        if row.status_lbl.get_text() == "Success":
                            break
                    prompt_mock.assert_not_called()
                self.assertEqual(row.status_lbl.get_text(), "Success")
                buf = win.log_buffer
                text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
                self.assertIn("STD_OK", text)
            finally:
                win.destroy()

    def test_run_as_admin_button_requests_auth_and_uses_sudo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sh_file = Path(td) / "admin_task.sh"
            sh_file.write_text("#!/bin/bash\necho 'ADMIN_TASK'\n", encoding="utf-8")

            session = AdminSession(
                username="linux",
                runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
            )
            win = self.ScriptRunnerWindow(self.app, initial_paths=[sh_file], session=session)
            try:
                row = win._rows[0]

                # Cancelled auth aborts admin execution without running.
                with mock.patch.object(win, "_prompt_admin_auth", return_value=False) as prompt_mock:
                    with mock.patch.object(win.runner, "run") as run_mock:
                        row.run_admin_btn.clicked()
                        self._pump_events(0.05)
                    prompt_mock.assert_called_once()
                    run_mock.assert_not_called()

                # When unlocked via AdminSession, Run as Admin builds a sudo plan.
                res = session.unlock("secret")
                self.assertTrue(res.ok)
                win._update_auth_ui()
                self.assertTrue(win.mode_badge.get_text().startswith("Admin:"))
                self.assertEqual(win.admin_btn.get_label(), "Lock Admin")

                captured_plans = []

                def fake_run(plan, *, admin_password, on_output):
                    captured_plans.append((plan, admin_password))
                    on_output("MOCK_ADMIN_OUT\n")
                    from script_runner.runner import ExecutionResult

                    return ExecutionResult(True, 0, "Completed successfully (exit code 0).")

                with mock.patch.object(win.runner, "run", side_effect=fake_run):
                    row.run_admin_btn.clicked()
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        self._pump_events(0.02)
                        if row.status_lbl.get_text() == "Success":
                            break

                self.assertEqual(len(captured_plans), 1)
                plan, pw = captured_plans[0]
                self.assertTrue(plan.use_sudo)
                self.assertEqual(pw, "secret")
            finally:
                win.destroy()

    def test_deb_row_and_batch_buttons(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            deb_file = Path(td) / "pkg.deb"
            deb_file.write_bytes(b"!<arch>\n")
            sh_file = Path(td) / "tool.sh"
            sh_file.write_text("#!/bin/bash\necho hi\n", encoding="utf-8")

            session = AdminSession(
                username="linux",
                runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
            )
            win = self.ScriptRunnerWindow(self.app, initial_paths=[deb_file, sh_file], session=session)
            try:
                rows_by_name = {r.item.name: r for r in win._rows}
                deb_row = rows_by_name["pkg.deb"]
                sh_row = rows_by_name["tool.sh"]

                self.assertIsNotNone(deb_row.sim_btn)
                self.assertEqual(deb_row.run_btn.get_label(), "Install (Admin)")
                self.assertIsNone(deb_row.run_admin_btn)

                # Simulate .deb does NOT require admin.
                captured = []

                def fake_run(plan, *, admin_password, on_output):
                    captured.append((plan.item.name, plan.use_sudo, plan.dry_run))
                    from script_runner.runner import ExecutionResult

                    return ExecutionResult(True, 0, "OK")

                with mock.patch.object(win, "_prompt_admin_auth") as prompt_mock:
                    with mock.patch.object(win.runner, "run", side_effect=fake_run):
                        deb_row.sim_btn.clicked()
                        deadline = time.monotonic() + 2.0
                        while time.monotonic() < deadline:
                            self._pump_events(0.02)
                            if len(captured) == 1:
                                break
                    prompt_mock.assert_not_called()
                self.assertEqual(captured[0], ("pkg.deb", False, True))

                # Run Selected runs tool.sh as standard and pkg.deb as admin.
                captured.clear()
                session.unlock("secret")
                with mock.patch.object(win.runner, "run", side_effect=fake_run):
                    win.run_selected_btn.clicked()
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        self._pump_events(0.02)
                        if len(captured) == 2:
                            break
                self.assertEqual(
                    {(name, sudo) for name, sudo, _ in captured},
                    {("pkg.deb", True), ("tool.sh", False)},
                )

                # Run Selected as Admin marks both items use_sudo=True.
                captured.clear()
                with mock.patch.object(win.runner, "run", side_effect=fake_run):
                    win.run_selected_admin_btn.clicked()
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        self._pump_events(0.02)
                        if len(captured) == 2:
                            break
                self.assertEqual(
                    {(name, sudo) for name, sudo, _ in captured},
                    {("pkg.deb", True), ("tool.sh", True)},
                )
            finally:
                win.destroy()


if __name__ == "__main__":
    unittest.main()
