"""Unit tests for agy-autopilot."""

from __future__ import annotations

import ctypes
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import agy_autopilot as ap


def _gtk_available() -> bool:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gtk

        ok, _ = Gtk.init_check([])
        return bool(ok)
    except Exception:
        return False


def _pump_gtk_events() -> None:
    from gi.repository import Gtk

    while Gtk.events_pending():
        Gtk.main_iteration()


class CliDispatchAndPassthroughTests(unittest.TestCase):
    """Test CLI argument parsing, `--` passthrough, and GUI/CLI dispatch."""

    def test_version_and_help_flags(self) -> None:
        known_v, extra_v = ap.parse_cli_args(["--version"])
        self.assertTrue(known_v.version)
        self.assertEqual(extra_v, [])

        known_h, extra_h = ap.parse_cli_args(["-h"])
        self.assertTrue(known_h.help)
        self.assertEqual(extra_h, [])

    def test_double_dash_passthrough_preserves_help_and_version(self) -> None:
        known, extra = ap.parse_cli_args(["--cli", "--", "-h", "--version", "--gui"])
        self.assertTrue(known.cli)
        self.assertFalse(known.gui)
        self.assertFalse(known.help)
        self.assertFalse(known.version)
        self.assertEqual(extra, ["-h", "--version", "--gui"])

    def test_flags_before_and_after_double_dash_combined(self) -> None:
        known, extra = ap.parse_cli_args(["--model", "gemini-2.5-pro", "--", "--help"])
        self.assertFalse(known.help)
        self.assertEqual(extra, ["--model", "gemini-2.5-pro", "--help"])

    def test_cli_and_gui_mutually_exclusive(self) -> None:
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as ctx:
                ap.parse_cli_args(["--cli", "--gui"])
        self.assertEqual(ctx.exception.code, 2)

    def test_should_open_gui_matrix(self) -> None:
        disp_env = {"DISPLAY": ":0"}
        wayland_env = {"WAYLAND_DISPLAY": "wayland-0"}
        no_disp_env: dict[str, str] = {}

        # Explicit flags always win.
        self.assertTrue(ap.should_open_gui(True, False, [], True, no_disp_env))
        self.assertFalse(ap.should_open_gui(False, True, [], False, disp_env))

        # Non-TTY + display + no CLI-only flags -> GUI.
        self.assertTrue(ap.should_open_gui(False, False, ["--model", "x"], False, disp_env))
        self.assertTrue(ap.should_open_gui(False, False, [], False, wayland_env))

        # TTY without --gui -> CLI.
        self.assertFalse(ap.should_open_gui(False, False, [], True, disp_env))

        # Non-TTY without display -> CLI.
        self.assertFalse(ap.should_open_gui(False, False, [], False, no_disp_env))

        # Non-TTY + display + CLI-only print/session flags -> CLI.
        for cli_flag in (
            ["-p", "hi"],
            ["--print", "hi"],
            ["--prompt=hi"],
            ["-c"],
            ["--continue"],
            ["-r", "abc"],
            ["--resume", "abc"],
            ["--conversation=abc"],
        ):
            with self.subTest(cli_flag=cli_flag):
                self.assertFalse(
                    ap.should_open_gui(False, False, cli_flag, False, disp_env)
                )

    def test_main_forwards_extra_args_to_gui(self) -> None:
        with (
            mock.patch.object(ap, "run_gui", return_value=0) as mock_gui,
            mock.patch.object(ap, "run_cli", return_value=0) as mock_cli,
        ):
            rc = ap.main(["--gui", "--model", "fast", "--", "--version"])
        self.assertEqual(rc, 0)
        mock_gui.assert_called_once_with(["--model", "fast", "--version"])
        mock_cli.assert_not_called()

    def test_main_history_flag(self) -> None:
        with mock.patch.object(ap, "print_launch_history", return_value=0) as mock_hist:
            rc = ap.main(["--history"])
        self.assertEqual(rc, 0)
        mock_hist.assert_called_once_with()

    def test_password_only_flag_forwarded(self) -> None:
        known, extra = ap.parse_cli_args(["--cli", "--password-only", "--", "--version"])
        self.assertTrue(known.cli)
        self.assertTrue(known.password_only)
        self.assertEqual(extra, ["--version"])

        with (
            mock.patch.object(ap, "run_cli", return_value=0) as mock_cli,
            mock.patch.object(ap, "run_gui", return_value=0) as mock_gui,
        ):
            rc = ap.main(["--cli", "--password-only"])
        self.assertEqual(rc, 0)
        mock_cli.assert_called_once_with([], password_only=True)
        mock_gui.assert_not_called()

        with (
            mock.patch.object(ap, "run_cli", return_value=0) as mock_cli,
            mock.patch.object(ap, "run_gui", return_value=0) as mock_gui,
        ):
            rc = ap.main(["--gui", "--password-only"])
        self.assertEqual(rc, 0)
        mock_gui.assert_called_once_with([], password_only=True)
        mock_cli.assert_not_called()


class PamVerificationTests(unittest.TestCase):
    """Test PAM conversation edge cases and pam_acct_mgmt handling using mocks."""

    def _make_pam_mocks(self, conv_messages: list[tuple[int, bytes]], auth_rc: int = 0, acct_rc: int = 0, calloc_fail: bool = False):
        libpam = mock.MagicMock()
        libc = mock.MagicMock()

        allocated_blocks: list[ctypes.Array] = []
        strdup_calls: list[bytes] = []

        def fake_calloc(n, size):
            if calloc_fail:
                return 0
            buf = (ap.PamResponse * n)()
            allocated_blocks.append(buf)
            return ctypes.addressof(buf)

        def fake_strdup(raw_bytes):
            strdup_calls.append(raw_bytes)
            buf = ctypes.create_string_buffer(raw_bytes)
            allocated_blocks.append(buf)
            return ctypes.addressof(buf)

        libc.calloc.side_effect = fake_calloc
        libc.strdup.side_effect = fake_strdup
        libc.free.side_effect = lambda _ptr: None

        captured_conv_rcs: list[int] = []

        def fake_pam_start(_svc, _user, conv_ptr, pamh_ptr):
            pamh_ptr._obj.value = ctypes.c_void_p(0x1234).value
            conv_struct = conv_ptr._obj
            msg_structs = [ap.PamMessage(style, msg) for style, msg in conv_messages]
            msg_ptrs = (ctypes.POINTER(ap.PamMessage) * len(msg_structs))(
                *[ctypes.pointer(m) for m in msg_structs]
            )
            resp_out = ctypes.POINTER(ap.PamResponse)()
            rc = conv_struct.conv(
                len(msg_structs),
                msg_ptrs,
                ctypes.byref(resp_out),
                None,
            )
            captured_conv_rcs.append(rc)
            return ap.PAM_SUCCESS

        libpam.pam_start.side_effect = fake_pam_start
        libpam.pam_authenticate.side_effect = (
            lambda _h, _f: captured_conv_rcs[-1] if captured_conv_rcs and captured_conv_rcs[-1] != 0 else auth_rc
        )
        libpam.pam_acct_mgmt.return_value = acct_rc
        libpam.pam_end.return_value = ap.PAM_SUCCESS
        libpam.pam_strerror.side_effect = lambda _h, code: f"PAM error {code}".encode("utf-8")
        return libpam, libc, captured_conv_rcs, strdup_calls, allocated_blocks

    def test_empty_password_rejected(self) -> None:
        ok, msg = ap.verify_user_password("linux", "")
        self.assertFalse(ok)
        self.assertIn("empty", msg.lower())

    def test_calloc_failure_returns_pam_conv_err_19(self) -> None:
        libpam, libc, conv_rcs, _strdup_calls, _blocks = self._make_pam_mocks(
            [(ap.PAM_PROMPT_ECHO_OFF, b"Password: ")],
            calloc_fail=True,
        )
        with mock.patch.object(ap, "_load_pam_libs", return_value=(libpam, libc)):
            ok, msg = ap.verify_user_password("linux", "secret")
        self.assertFalse(ok)
        self.assertEqual(conv_rcs, [ap.PAM_CONV_ERR])
        self.assertEqual(ap.PAM_CONV_ERR, 19)
        self.assertIn("19", msg)

    def test_echo_off_and_acct_mgmt_called_on_success(self) -> None:
        libpam, libc, conv_rcs, strdup_calls, _blocks = self._make_pam_mocks(
            [(ap.PAM_PROMPT_ECHO_OFF, b"Password: ")],
            auth_rc=ap.PAM_SUCCESS,
            acct_rc=ap.PAM_SUCCESS,
        )
        with mock.patch.object(ap, "_load_pam_libs", return_value=(libpam, libc)):
            ok, msg = ap.verify_user_password("linux", "s3cr3t")
        self.assertTrue(ok)
        self.assertEqual(msg, "")
        self.assertEqual(conv_rcs, [ap.PAM_SUCCESS])
        self.assertEqual(strdup_calls, [b"s3cr3t"])
        libpam.pam_authenticate.assert_called_once()
        libpam.pam_acct_mgmt.assert_called_once()
        libpam.pam_end.assert_called_once()

    def test_acct_mgmt_failure_fails_auth(self) -> None:
        libpam, libc, _conv_rcs, _strdup_calls, _blocks = self._make_pam_mocks(
            [(ap.PAM_PROMPT_ECHO_OFF, b"Password: ")],
            auth_rc=ap.PAM_SUCCESS,
            acct_rc=7,
        )
        with mock.patch.object(ap, "_load_pam_libs", return_value=(libpam, libc)):
            ok, msg = ap.verify_user_password("linux", "s3cr3t")
        self.assertFalse(ok)
        self.assertIn("PAM error 7", msg)
        libpam.pam_acct_mgmt.assert_called_once()

    def test_echo_on_does_not_send_password_and_returns_conv_err(self) -> None:
        seen_status: list[str] = []
        libpam, libc, conv_rcs, strdup_calls, _blocks = self._make_pam_mocks(
            [(ap.PAM_PROMPT_ECHO_ON, b"One-time code: ")],
        )
        with mock.patch.object(ap, "_load_pam_libs", return_value=(libpam, libc)):
            ok, msg = ap.verify_user_password(
                "linux",
                "my-password",
                status_callback=seen_status.append,
            )
        self.assertFalse(ok)
        self.assertEqual(conv_rcs, [ap.PAM_CONV_ERR])
        self.assertEqual(strdup_calls, [])
        self.assertEqual(seen_status, ["One-time code:"])
        self.assertIn("One-time code:", msg)

    def test_text_info_and_error_msg_reported_via_callback(self) -> None:
        seen_status: list[str] = []
        libpam, libc, conv_rcs, _strdup_calls, _blocks = self._make_pam_mocks(
            [
                (ap.PAM_TEXT_INFO, b"Place your finger on the reader"),
                (ap.PAM_ERROR_MSG, b"Fingerprint did not match"),
                (ap.PAM_PROMPT_ECHO_OFF, b"Password: "),
            ],
            auth_rc=ap.PAM_SUCCESS,
            acct_rc=ap.PAM_SUCCESS,
        )
        with mock.patch.object(ap, "_load_pam_libs", return_value=(libpam, libc)):
            ok, _msg = ap.verify_user_password(
                "linux",
                "my-password",
                status_callback=seen_status.append,
            )
        self.assertTrue(ok)
        self.assertEqual(conv_rcs, [ap.PAM_SUCCESS])
        self.assertEqual(
            seen_status,
            ["Place your finger on the reader", "Fingerprint did not match"],
        )

    def test_password_only_prefers_face_id_login_app_service(self) -> None:
        libpam, libc, _conv_rcs, _strdup_calls, _blocks = self._make_pam_mocks(
            [(ap.PAM_PROMPT_ECHO_OFF, b"Password: ")],
            auth_rc=ap.PAM_SUCCESS,
            acct_rc=ap.PAM_SUCCESS,
        )
        with tempfile.TemporaryDirectory() as tmp:
            fake_svc = Path(tmp) / "face-id-login-app"
            fake_svc.write_text("#PAM\n", encoding="utf-8")
            with (
                mock.patch.object(ap, "PAM_APP_PASSWORD_SERVICE", fake_svc),
                mock.patch.object(ap, "_load_pam_libs", return_value=(libpam, libc)),
            ):
                ok, msg = ap.verify_user_password("linux", "secret", password_only=True)
        self.assertTrue(ok)
        self.assertEqual(msg, "")
        self.assertEqual(libpam.pam_start.call_args.args[0], b"face-id-login-app")


class FaceIdAuthTests(unittest.TestCase):
    """Test Face ID availability detection, helper execution, and CLI fallback."""

    def _setup_face_env(
        self,
        tmp: str,
        *,
        enabled: bool = True,
        login_service: bool = True,
        profiles: list[dict] | None = None,
    ) -> tuple[Path, Path]:
        helper = Path(tmp) / "pam-face-auth"
        helper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        helper.chmod(0o755)
        data_dir = Path(tmp) / "face-id-login"
        data_dir.mkdir()
        (data_dir / "config.json").write_text(
            json.dumps(
                {
                    "enabled": enabled,
                    "auth_timeout_sec": 3.0,
                    "services": {"login": login_service},
                }
            ),
            encoding="utf-8",
        )
        if profiles is None:
            profiles = [{"id": "p1", "enabled": True, "embeddings": [[0.1, 0.2]]}]
        (data_dir / "profiles.json").write_text(
            json.dumps({"version": 1, "profiles": profiles}),
            encoding="utf-8",
        )
        return helper, data_dir

    def test_is_face_id_available_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            helper, data_dir = self._setup_face_env(tmp)
            ok, reason = ap.is_face_id_available(
                "linux",
                {},
                helper_path=helper,
                data_dir=data_dir,
            )
            self.assertTrue(ok)
            self.assertEqual(reason, "")

            for ssh_env in (
                {"SSH_CONNECTION": "1.2.3.4 22 5.6.7.8 22"},
                {"SSH_TTY": "/dev/pts/1"},
                {"PAM_RHOST": "remote.host"},
            ):
                ok, _ = ap.is_face_id_available(
                    "linux",
                    ssh_env,
                    helper_path=helper,
                    data_dir=data_dir,
                )
                self.assertFalse(ok)

            ok, _ = ap.is_face_id_available(
                "linux",
                {},
                helper_path=Path(tmp) / "missing",
                data_dir=data_dir,
            )
            self.assertFalse(ok)

        with tempfile.TemporaryDirectory() as tmp:
            helper, data_dir = self._setup_face_env(tmp, enabled=False)
            self.assertFalse(
                ap.is_face_id_available("linux", {}, helper_path=helper, data_dir=data_dir)[0]
            )

        with tempfile.TemporaryDirectory() as tmp:
            helper, data_dir = self._setup_face_env(tmp, login_service=False)
            self.assertFalse(
                ap.is_face_id_available("linux", {}, helper_path=helper, data_dir=data_dir)[0]
            )

        with tempfile.TemporaryDirectory() as tmp:
            helper, data_dir = self._setup_face_env(
                tmp,
                profiles=[{"id": "p1", "enabled": False, "embeddings": [[0.1]]}],
            )
            self.assertFalse(
                ap.is_face_id_available("linux", {}, helper_path=helper, data_dir=data_dir)[0]
            )

    def test_verify_user_face_id_success_and_account_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            helper, data_dir = self._setup_face_env(tmp)
            fake_proc = mock.MagicMock()
            fake_proc.wait.return_value = 0
            with (
                mock.patch.object(ap.subprocess, "Popen", return_value=fake_proc) as mock_popen,
                mock.patch.object(ap, "verify_user_account", return_value=(True, "")) as mock_acct,
            ):
                ok, err = ap.verify_user_face_id(
                    "linux",
                    {"DISPLAY": ":0"},
                    helper_path=helper,
                    data_dir=data_dir,
                )
            self.assertTrue(ok)
            self.assertEqual(err, "")
            passed_env = mock_popen.call_args.kwargs["env"]
            self.assertEqual(passed_env["PAM_TYPE"], "auth")
            self.assertEqual(passed_env["PAM_USER"], "linux")
            self.assertEqual(passed_env["PAM_SERVICE"], "login")
            mock_acct.assert_called_once_with("linux")

            with (
                mock.patch.object(ap.subprocess, "Popen", return_value=fake_proc),
                mock.patch.object(ap, "verify_user_account", return_value=(False, "Account expired")),
            ):
                ok, err = ap.verify_user_face_id(
                    "linux",
                    {},
                    helper_path=helper,
                    data_dir=data_dir,
                )
            self.assertFalse(ok)
            self.assertIn("expired", err.lower())

    def test_verify_user_face_id_nomatch_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            helper, data_dir = self._setup_face_env(tmp)
            nomatch_proc = mock.MagicMock()
            nomatch_proc.wait.return_value = 1
            with mock.patch.object(ap.subprocess, "Popen", return_value=nomatch_proc):
                ok, err = ap.verify_user_face_id(
                    "linux",
                    {},
                    helper_path=helper,
                    data_dir=data_dir,
                )
            self.assertFalse(ok)
            self.assertIn("not detected", err.lower())

            slow_proc = mock.MagicMock()
            slow_proc.wait.side_effect = [
                subprocess.TimeoutExpired(cmd=str(helper), timeout=1.0),
                0,
            ]
            with mock.patch.object(ap.subprocess, "Popen", return_value=slow_proc):
                ok, err = ap.verify_user_face_id(
                    "linux",
                    {},
                    helper_path=helper,
                    data_dir=data_dir,
                    timeout=1.0,
                )
            self.assertFalse(ok)
            self.assertIn("timed out", err.lower())
            slow_proc.terminate.assert_called_once()

    def test_run_cli_face_id_default_success(self) -> None:
        out = io.StringIO()
        with (
            mock.patch.object(ap, "find_agy", return_value="/usr/local/bin/agy"),
            mock.patch.object(ap, "current_username", return_value="linux"),
            mock.patch.object(ap, "append_launch_history") as mock_hist,
            mock.patch.object(ap.os, "execvpe") as mock_exec,
            mock.patch.object(ap.getpass, "getpass") as mock_getpass,
            mock.patch("sys.stdout", out),
        ):
            rc = ap.run_cli(
                ["--model", "fast"],
                face_available_fn=lambda _u, _e: (True, ""),
                face_verify_fn=lambda _u, _e: (True, ""),
            )
        self.assertEqual(rc, 0)
        mock_getpass.assert_not_called()
        mock_exec.assert_called_once()
        mock_hist.assert_called_once()
        self.assertEqual(mock_hist.call_args.kwargs["auth_method"], "face-id")
        self.assertIn("Face ID verified", out.getvalue())

    def test_run_cli_face_id_fallback_to_password(self) -> None:
        out = io.StringIO()
        pw_verify = mock.MagicMock(return_value=(True, ""))
        with (
            mock.patch.object(ap, "find_agy", return_value="/usr/local/bin/agy"),
            mock.patch.object(ap, "current_username", return_value="linux"),
            mock.patch.object(ap, "append_launch_history") as mock_hist,
            mock.patch.object(ap.os, "execvpe") as mock_exec,
            mock.patch.object(ap.getpass, "getpass", return_value="s3cr3t") as mock_getpass,
            mock.patch("sys.stdout", out),
        ):
            rc = ap.run_cli(
                [],
                face_available_fn=lambda _u, _e: (True, ""),
                face_verify_fn=lambda _u, _e: (False, "Face not detected or did not match."),
                password_verify_fn=pw_verify,
            )
        self.assertEqual(rc, 0)
        mock_getpass.assert_called_once()
        pw_verify.assert_called_once()
        self.assertTrue(pw_verify.call_args.kwargs["password_only"])
        mock_exec.assert_called_once()
        self.assertEqual(mock_hist.call_args.kwargs["auth_method"], "password")
        self.assertIn("Falling back to password", out.getvalue())

    def test_run_cli_face_id_ctrl_c_falls_back_to_password(self) -> None:
        out = io.StringIO()

        def raise_interrupt(_u, _e):
            raise KeyboardInterrupt

        with (
            mock.patch.object(ap, "find_agy", return_value="/usr/local/bin/agy"),
            mock.patch.object(ap, "current_username", return_value="linux"),
            mock.patch.object(ap, "append_launch_history") as mock_hist,
            mock.patch.object(ap.os, "execvpe") as mock_exec,
            mock.patch.object(ap.getpass, "getpass", return_value="s3cr3t") as mock_getpass,
            mock.patch("sys.stdout", out),
        ):
            rc = ap.run_cli(
                [],
                face_available_fn=lambda _u, _e: (True, ""),
                face_verify_fn=raise_interrupt,
                password_verify_fn=lambda _u, _p, status_callback=None, password_only=False: (True, ""),
            )
        self.assertEqual(rc, 0)
        mock_getpass.assert_called_once()
        mock_exec.assert_called_once()
        self.assertEqual(mock_hist.call_args.kwargs["auth_method"], "password")
        self.assertIn("Face ID skipped", out.getvalue())

    def test_run_cli_password_only_skips_face_id(self) -> None:
        face_avail = mock.MagicMock(return_value=(True, ""))
        face_verify = mock.MagicMock(return_value=(True, ""))
        with (
            mock.patch.object(ap, "find_agy", return_value="/usr/local/bin/agy"),
            mock.patch.object(ap, "current_username", return_value="linux"),
            mock.patch.object(ap, "append_launch_history"),
            mock.patch.object(ap.os, "execvpe") as mock_exec,
            mock.patch.object(ap.getpass, "getpass", return_value="s3cr3t"),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            rc = ap.run_cli(
                [],
                password_only=True,
                face_available_fn=face_avail,
                face_verify_fn=face_verify,
                password_verify_fn=lambda _u, _p, status_callback=None, password_only=False: (True, ""),
            )
        self.assertEqual(rc, 0)
        face_avail.assert_not_called()
        face_verify.assert_not_called()
        mock_exec.assert_called_once()


class TerminalLauncherTests(unittest.TestCase):
    """Test terminal emulator command building and exit-code wrapper behavior."""

    def test_wrapper_command_runs_and_pauses_only_on_nonzero_exit(self) -> None:
        env = {"PATH": "/usr/bin:/bin"}
        wrapper_ok = ap.build_terminal_wrapper_command("/bin/true", [], env)
        res_ok = subprocess.run(wrapper_ok[2:], capture_output=True, text=True)
        self.assertEqual(res_ok.returncode, 0)
        self.assertEqual(res_ok.stdout, "")

        wrapper_fail = ap.build_terminal_wrapper_command("/bin/sh", ["-c", "exit 7"], env)
        res_fail = subprocess.run(wrapper_fail[2:], input="\n", capture_output=True, text=True)
        self.assertEqual(res_fail.returncode, 7)
        self.assertIn("[agy exited with code 7. Press Enter to close]", res_fail.stdout)

    def test_all_eight_terminals_supported(self) -> None:
        wrapper = ["env", "PATH=/bin", "sh", "-c", "echo hi"]
        workdir = "/tmp/ws"
        expected_terminals = (
            "gnome-terminal",
            "xfce4-terminal",
            "konsole",
            "tilix",
            "kitty",
            "alacritty",
            "mate-terminal",
            "x-terminal-emulator",
        )
        self.assertEqual(ap.TERMINAL_ORDER, expected_terminals)
        for term in expected_terminals:
            with self.subTest(term=term):
                argv, cwd_override = ap.build_terminal_command(term, f"/usr/bin/{term}", workdir, wrapper)
                self.assertEqual(argv[0], f"/usr/bin/{term}")
                if term == "x-terminal-emulator":
                    self.assertEqual(cwd_override, workdir)
                else:
                    self.assertIsNone(cwd_override)

    def test_launch_in_terminal_selects_available_and_raises_when_none(self) -> None:
        env = {"PATH": "/usr/bin:/bin"}
        with (
            mock.patch.object(ap.shutil, "which", side_effect=lambda name, path=None: "/usr/bin/kitty" if name == "kitty" else None),
            mock.patch.object(ap.subprocess, "Popen") as mock_popen,
        ):
            ap.launch_in_terminal("/usr/local/bin/agy", "/tmp/proj", ["--dangerously-skip-permissions"], env)
        mock_popen.assert_called_once()
        launched_argv = mock_popen.call_args.args[0]
        self.assertEqual(launched_argv[0], "/usr/bin/kitty")
        self.assertIn("/usr/local/bin/agy", launched_argv)

        with mock.patch.object(ap.shutil, "which", return_value=None):
            with self.assertRaises(RuntimeError):
                ap.launch_in_terminal("/usr/local/bin/agy", "/tmp/proj", [], env)


class StateAndAuditLogTests(unittest.TestCase):
    """Test workspace state persistence and non-secret launch audit log."""

    def test_recent_workspaces_bounded_to_8_and_deduplicated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            for i in range(10):
                ap.record_recent_workspace(f"/tmp/ws-{i}", state_path=state_file)
            ap.record_recent_workspace("/tmp/ws-3", state_path=state_file)
            state = ap.load_state(state_path=state_file)
            recent = state["recent_workspaces"]
            self.assertEqual(len(recent), 8)
            self.assertEqual(recent[0], "/tmp/ws-3")
            self.assertEqual(recent[1], "/tmp/ws-9")
            self.assertNotIn("/tmp/ws-0", recent)
            self.assertNotIn("/tmp/ws-1", recent)

    def test_corrupt_state_returns_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            state_file.write_text("{broken json", encoding="utf-8")
            self.assertEqual(ap.load_state(state_file), {"recent_workspaces": []})

    def test_sanitize_flags_redacts_prompts_and_secrets(self) -> None:
        raw = [
            "--dangerously-skip-permissions",
            "--model",
            "gemini-2.5-pro",
            "--effort",
            "high",
            "--prompt-interactive",
            "top secret prompt",
            "-p",
            "another secret",
            "--prompt=inline secret",
            "--settings={\"apiKey\":\"xyz\"}",
            "positional-secret",
        ]
        sanitized = ap.sanitize_flags_for_history(raw)
        joined = " ".join(sanitized)
        self.assertNotIn("top secret", joined)
        self.assertNotIn("another secret", joined)
        self.assertNotIn("inline secret", joined)
        self.assertNotIn("xyz", joined)
        self.assertNotIn("positional-secret", joined)
        self.assertIn("--model", sanitized)
        self.assertIn("gemini-2.5-pro", sanitized)
        self.assertIn("--effort", sanitized)
        self.assertIn("high", sanitized)

    def test_append_and_read_history_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist_file = Path(tmp) / "history.log"
            ap.append_launch_history(
                "linux",
                "/tmp/p1",
                "cli",
                ["--dangerously-skip-permissions", "-p", "secret1"],
                history_path=hist_file,
            )
            with hist_file.open("a", encoding="utf-8") as f:
                f.write("not-json\n")
            ap.append_launch_history(
                "linux",
                "/tmp/p2",
                "gui",
                ["--dangerously-skip-permissions", "--sandbox"],
                history_path=hist_file,
            )
            entries = ap.read_launch_history(limit=10, history_path=hist_file)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["workspace"], "/tmp/p2")
            self.assertEqual(entries[0]["mode"], "gui")
            self.assertEqual(entries[1]["workspace"], "/tmp/p1")
            self.assertNotIn("secret1", json.dumps(entries[1]))

            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                rc = ap.print_launch_history(limit=5, history_path=hist_file)
            self.assertEqual(rc, 0)
            self.assertIn("/tmp/p2", out.getvalue())

    def test_history_formats_auth_method_when_present(self) -> None:
        self.assertIn(
            "[cli/face-id]",
            ap.format_history_entry(
                {"timestamp": "2026-01-01T00:00:00", "mode": "cli", "auth_method": "face-id", "user": "linux", "workspace": "/tmp"}
            ),
        )
        self.assertIn(
            "[gui]",
            ap.format_history_entry(
                {"timestamp": "2026-01-01T00:00:00", "mode": "gui", "user": "linux", "workspace": "/tmp"}
            ),
        )


@unittest.skipUnless(_gtk_available(), "GTK 3 display not available")
class GtkGuiTests(unittest.TestCase):
    """Test GTK 3 AutopilotWindow widgets, options, and launch activation."""

    def test_gui_controls_session_options_and_launch_activation(self) -> None:
        from gi.repository import Gdk, Gtk

        with tempfile.TemporaryDirectory() as tmp:
            ws_dir = Path(tmp) / "workspace"
            ws_dir.mkdir()
            extra_dir = Path(tmp) / "shared"
            extra_dir.mkdir()
            state_file = Path(tmp) / "state.json"
            hist_file = Path(tmp) / "history.log"
            ap.record_recent_workspace(str(ws_dir), state_path=state_file)

            launched: list[tuple[str, str, list[str]]] = []
            quit_calls: list[bool] = []

            def fake_launch(agy_path, workdir, agy_args, _env):
                launched.append((agy_path, workdir, list(agy_args)))

            def fake_verify(_user, pw, status_callback=None):
                if status_callback:
                    status_callback("Touch fingerprint sensor")
                return (pw == "correct"), "Auth failed" if pw != "correct" else ""

            win = ap.create_autopilot_window(
                agy_path="/usr/local/bin/agy",
                env={"PATH": "/usr/bin:/bin"},
                user="linux",
                extra_args=["--project", "alpha"],
                on_quit=lambda: quit_calls.append(True),
                launch_fn=fake_launch,
                verify_fn=fake_verify,
                state_path=state_file,
                history_path=hist_file,
            )
            try:
                win.show_all()
                _pump_gtk_events()

                # Password visibility toggle.
                self.assertFalse(win.pw_entry.get_visibility())
                win._on_pw_icon_press(win.pw_entry, Gtk.EntryIconPosition.SECONDARY, None)
                self.assertTrue(win.pw_entry.get_visibility())
                win._on_pw_icon_press(win.pw_entry, Gtk.EntryIconPosition.SECONDARY, None)
                self.assertFalse(win.pw_entry.get_visibility())

                # Caps lock indicator helper.
                win._keymap = mock.MagicMock()
                win._keymap.get_caps_lock_state.return_value = True
                win._update_caps_lock_indicator()
                self.assertTrue(win.caps_lbl.get_visible())
                win._keymap.get_caps_lock_state.return_value = False
                win._update_caps_lock_indicator()
                self.assertFalse(win.caps_lbl.get_visible())
                win._keymap = None

                # Resume validation when conversation ID empty.
                win.session_mode_combo.set_active_id("resume")
                self.assertTrue(win.resume_entry.get_visible())
                win.pw_entry.set_text("correct")
                win.on_unlock_clicked(None)
                self.assertIn("Conversation ID", win.status_lbl.get_text())
                self.assertEqual(launched, [])

                # Configure all Session Options and multiline prompt.
                win.resume_entry.set_text("conv-42")
                win.model_combo.get_child().set_text("gemini-2.5-pro")
                win.effort_combo.set_active_id("high")
                win.mode_combo.set_active_id("plan")
                win.add_dir_entry.set_text(str(extra_dir))
                win.sandbox_check.set_active(True)
                win.prompt_view.get_buffer().set_text("Line 1\nLine 2")

                # Trigger launch via Ctrl+Enter in prompt_view.
                fake_event = mock.MagicMock()
                fake_event.state = Gdk.ModifierType.CONTROL_MASK
                fake_event.keyval = Gdk.KEY_Return
                handled = win._on_prompt_key_press(win.prompt_view, fake_event)
                self.assertTrue(handled)

                # Wait briefly for worker thread GLib.idle_add callbacks.
                for _ in range(50):
                    _pump_gtk_events()
                    if launched:
                        break
                    import time

                    time.sleep(0.01)

                self.assertEqual(len(launched), 1)
                agy_bin, chosen_dir, agy_args = launched[0]
                self.assertEqual(agy_bin, "/usr/local/bin/agy")
                self.assertEqual(chosen_dir, str(ws_dir))
                self.assertEqual(
                    agy_args,
                    [
                        "--dangerously-skip-permissions",
                        "--resume",
                        "conv-42",
                        "--model",
                        "gemini-2.5-pro",
                        "--effort",
                        "high",
                        "--mode",
                        "plan",
                        "--add-dir",
                        str(extra_dir),
                        "--sandbox",
                        "--prompt-interactive",
                        "Line 1\nLine 2",
                        "--project",
                        "alpha",
                    ],
                )
                self.assertTrue(quit_calls)

                # Verify audit log recorded non-secret entry and history dialog builds.
                entries = ap.read_launch_history(limit=5, history_path=hist_file)
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["mode"], "gui")
                self.assertNotIn("Line 1", json.dumps(entries[0]))

                hist_dialog = win.build_history_dialog()
                hist_dialog.destroy()
            finally:
                win.destroy()

    def test_gui_failed_auth_decrements_attempts_and_clears_password(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            hist_file = Path(tmp) / "history.log"
            win = ap.create_autopilot_window(
                agy_path="/usr/local/bin/agy",
                env={"PATH": "/usr/bin:/bin"},
                user="linux",
                on_quit=lambda: None,
                launch_fn=lambda *_args: None,
                verify_fn=lambda _u, _p, status_callback=None: (False, "Bad password"),
                state_path=state_file,
                history_path=hist_file,
            )
            try:
                win.show_all()
                _pump_gtk_events()
                win.session_mode_combo.set_active_id("continue")
                self.assertEqual(
                    win.collect_agy_args(),
                    ["--dangerously-skip-permissions", "--continue"],
                )
                win.pw_entry.set_text("wrong")
                win.on_unlock_clicked(None)
                for _ in range(50):
                    _pump_gtk_events()
                    if win.attempts_left < ap.MAX_ATTEMPTS:
                        break
                    import time

                    time.sleep(0.01)
                self.assertEqual(win.attempts_left, ap.MAX_ATTEMPTS - 1)
                self.assertEqual(win.pw_entry.get_text(), "")
                self.assertIn("Bad password", win.status_lbl.get_text())
            finally:
                win.destroy()

    def test_gui_auto_face_id_success_and_fallback(self) -> None:
        import time

        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            hist_file = Path(tmp) / "history.log"
            launched: list[tuple[str, str, list[str]]] = []
            quit_calls: list[bool] = []

            win_ok = ap.create_autopilot_window(
                agy_path="/usr/local/bin/agy",
                env={"PATH": "/usr/bin:/bin"},
                user="linux",
                on_quit=lambda: quit_calls.append(True),
                launch_fn=lambda a, w, args, _e: launched.append((a, w, list(args))),
                face_available_fn=lambda _u, _e: (True, ""),
                face_verify_fn=lambda _u, _e, status_callback=None: (True, ""),
                auto_face_id=True,
                state_path=state_file,
                history_path=hist_file,
            )
            try:
                win_ok.show_all()
                self.assertTrue(win_ok.face_btn.get_visible())
                for _ in range(50):
                    _pump_gtk_events()
                    if launched:
                        break
                    time.sleep(0.01)
                self.assertEqual(len(launched), 1)
                self.assertTrue(quit_calls)
                entries = ap.read_launch_history(limit=1, history_path=hist_file)
                self.assertEqual(entries[0]["auth_method"], "face-id")
            finally:
                win_ok.destroy()

            # Fallback keeps password attempts untouched.
            win_fail = ap.create_autopilot_window(
                agy_path="/usr/local/bin/agy",
                env={"PATH": "/usr/bin:/bin"},
                user="linux",
                on_quit=lambda: None,
                launch_fn=lambda *_args: None,
                face_available_fn=lambda _u, _e: (True, ""),
                face_verify_fn=lambda _u, _e, status_callback=None: (False, "No face"),
                auto_face_id=True,
                state_path=state_file,
                history_path=hist_file,
            )
            try:
                win_fail.show_all()
                for _ in range(50):
                    _pump_gtk_events()
                    if "Face ID not detected" in win_fail.status_lbl.get_text():
                        break
                    time.sleep(0.01)
                self.assertIn("Face ID not detected", win_fail.status_lbl.get_text())
                self.assertEqual(win_fail.attempts_left, ap.MAX_ATTEMPTS)
            finally:
                win_fail.destroy()

            # --password-only hides Face ID button.
            win_pw = ap.create_autopilot_window(
                agy_path="/usr/local/bin/agy",
                env={"PATH": "/usr/bin:/bin"},
                user="linux",
                on_quit=lambda: None,
                launch_fn=lambda *_args: None,
                face_available_fn=lambda _u, _e: (True, ""),
                password_only=True,
                auto_face_id=True,
                state_path=state_file,
                history_path=hist_file,
            )
            try:
                win_pw.show_all()
                _pump_gtk_events()
                self.assertFalse(win_pw.face_btn.get_visible())
            finally:
                win_pw.destroy()


if __name__ == "__main__":
    unittest.main()
