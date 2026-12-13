"""Safe command planning, PTY streaming execution, and external terminal launcher."""

from __future__ import annotations

import errno
import os
import pty
import re
import select
import shlex
import shutil
import signal
import stat
import subprocess
import tempfile
import termios
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from .detector import DetectedItem, ScriptKind

SUDO_PROMPT_TOKEN = "[SR_AUTH_GATE_PROMPT]: "

_ANSI_ESCAPE_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[@-Z\\-_]"
)

TERMINAL_ORDER = (
    "gnome-terminal",
    "xfce4-terminal",
    "konsole",
    "tilix",
    "kitty",
    "alacritty",
    "mate-terminal",
    "x-terminal-emulator",
)


@dataclass
class ExecutionPlan:
    """Resolved execution plan for a detected package, script, or installer."""

    item: DetectedItem
    argv: List[str]
    cwd: Path
    use_sudo: bool
    needs_chmod: bool = False
    temp_file: Optional[Path] = None
    dry_run: bool = False
    description: str = ""

    def cleanup(self) -> None:
        """Remove any temporary normalized script file created for execution."""
        if self.temp_file is not None:
            try:
                self.temp_file.unlink(missing_ok=True)
            except OSError:
                pass
            self.temp_file = None


@dataclass
class ExecutionResult:
    """Outcome of executing an ExecutionPlan."""

    success: bool
    returncode: int
    message: str
    cancelled: bool = False


def strip_ansi(text: str) -> str:
    """Remove ANSI/VT escape codes and normalize carriage returns for log display."""
    cleaned = _ANSI_ESCAPE_RE.sub("", text)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    return cleaned


def _resolve_interpreter(name: Optional[str], fallback: str = "/bin/bash") -> str:
    if name:
        found = shutil.which(name)
        if found:
            return found
    return shutil.which(os.path.basename(fallback)) or fallback


def _create_lf_temp_copy(source: Path) -> Path:
    raw = source.read_bytes().replace(b"\r\n", b"\n")
    fd, tmp_name = tempfile.mkstemp(prefix="script-runner-", suffix=source.suffix or ".sh")
    try:
        os.write(fd, raw)
    finally:
        os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        mode = source.stat().st_mode
        os.chmod(tmp_path, stat.S_IMODE(mode) | 0o700)
    except OSError:
        pass
    return tmp_path


def ensure_executable(path: Path) -> bool:
    """Ensure the user executable bit is set on a local file when owned/writable."""
    try:
        current = path.stat().st_mode
        if current & stat.S_IXUSR:
            return True
        os.chmod(path, stat.S_IMODE(current) | stat.S_IXUSR | stat.S_IXGRP)
        return True
    except OSError:
        return False


def build_execution_plan(
    item: DetectedItem,
    *,
    run_as_admin: bool,
    extra_args: Sequence[str] = (),
    dry_run: bool = False,
) -> ExecutionPlan:
    """Build an ExecutionPlan for a .deb, .sh, .run, or other Linux script."""
    resolved = item.path.resolve()
    cwd = resolved.parent
    args = [a for a in extra_args if a != ""]

    if item.kind == ScriptKind.DEB:
        apt_get = shutil.which("apt-get") or "/usr/bin/apt-get"
        if dry_run:
            return ExecutionPlan(
                item=item,
                argv=[apt_get, "-s", "install", "--reinstall", str(resolved)],
                cwd=cwd,
                use_sudo=False,
                dry_run=True,
                description=f"Simulate APT install: {item.name}",
            )
        return ExecutionPlan(
            item=item,
            argv=[apt_get, "install", "-y", "--reinstall", str(resolved)],
            cwd=cwd,
            use_sudo=True,
            dry_run=False,
            description=f"Install .deb package: {item.name}",
        )

    if item.kind in (ScriptKind.APPIMAGE, ScriptKind.ELF) or (
        item.kind == ScriptKind.RUN and item.is_elf
    ):
        return ExecutionPlan(
            item=item,
            argv=[str(resolved), *args],
            cwd=cwd,
            use_sudo=run_as_admin,
            needs_chmod=not item.is_executable,
            description=f"Run binary: {item.name}",
        )

    if item.kind == ScriptKind.RUN:
        # Hybrid or shell-based .run installer (Makeself, InstallBuilder, etc.).
        if item.is_executable and not item.has_crlf:
            return ExecutionPlan(
                item=item,
                argv=[str(resolved), *args],
                cwd=cwd,
                use_sudo=run_as_admin,
                description=f"Run installer: {item.name}",
            )
        interp = _resolve_interpreter(item.interpreter, "/bin/sh")
        return ExecutionPlan(
            item=item,
            argv=[interp, str(resolved), *args],
            cwd=cwd,
            use_sudo=run_as_admin,
            needs_chmod=not item.is_executable,
            description=f"Run installer via {os.path.basename(interp)}: {item.name}",
        )

    # Text scripts (.sh, .py, .pl, .rb, .js, extensionless shebang scripts)
    target_path = resolved
    temp_copy: Optional[Path] = None
    if item.has_crlf and not item.is_binary:
        temp_copy = _create_lf_temp_copy(resolved)
        target_path = temp_copy

    interp = _resolve_interpreter(item.interpreter, "/bin/bash")
    return ExecutionPlan(
        item=item,
        argv=[interp, str(target_path), *args],
        cwd=cwd,
        use_sudo=run_as_admin,
        temp_file=temp_copy,
        description=f"Run via {os.path.basename(interp)}: {item.name}",
    )


def parse_extra_args(raw_args: str) -> tuple[List[str], Optional[str]]:
    """Parse a shell-like argument string safely using shlex."""
    stripped = raw_args.strip()
    if not stripped:
        return [], None
    try:
        return shlex.split(stripped), None
    except ValueError as exc:
        return [], f"Invalid arguments syntax: {exc}"


class PtyProcessRunner:
    """Runs an ExecutionPlan inside a PTY with live streaming and interactive input."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._master_fd: Optional[int] = None
        self._proc: Optional[subprocess.Popen] = None
        self._cancelled = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def send_input(self, text: str) -> bool:
        """Write user input into the running process PTY."""
        with self._lock:
            fd = self._master_fd
        if fd is None:
            return False
        try:
            os.write(fd, text.encode("utf-8", errors="replace"))
            return True
        except OSError:
            return False

    def cancel(self) -> None:
        """Terminate the active child process group."""
        with self._lock:
            self._cancelled = True
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except OSError:
                pass

    def run(
        self,
        plan: ExecutionPlan,
        *,
        admin_password: Optional[str],
        on_output: Callable[[str], None],
    ) -> ExecutionResult:
        """Execute `plan` synchronously (intended for worker thread) and stream output."""
        if plan.needs_chmod:
            ensure_executable(plan.item.path)

        cmd = list(plan.argv)
        if plan.use_sudo:
            sudo_bin = shutil.which("sudo")
            if not sudo_bin:
                plan.cleanup()
                return ExecutionResult(False, 127, "`sudo` binary not found.")
            cmd = [sudo_bin, "-k", "-p", SUDO_PROMPT_TOKEN, *cmd]

        env = os.environ.copy()
        env.setdefault("TERM", "xterm-256color")
        if plan.item.kind == ScriptKind.DEB and not plan.dry_run:
            env["DEBIAN_FRONTEND"] = "noninteractive"

        master_fd, slave_fd = pty.openpty()
        # Disable echo on slave before sudo prompt so password isn't echoed back.
        try:
            attrs = termios.tcgetattr(slave_fd)
            attrs[3] &= ~termios.ECHO
            termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
        except termios.error:
            pass

        def _preexec() -> None:
            os.setsid()
            # Attach controlling terminal so sudo reads from the PTY.
            try:
                import fcntl

                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
            except OSError:
                pass

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                cwd=str(plan.cwd),
                env=env,
                preexec_fn=_preexec,
                close_fds=True,
            )
        except OSError as exc:
            os.close(slave_fd)
            os.close(master_fd)
            plan.cleanup()
            return ExecutionResult(False, 1, f"Failed to start process: {exc}")

        os.close(slave_fd)

        with self._lock:
            self._master_fd = master_fd
            self._proc = proc
            self._cancelled = False

        password_sent = False
        pending_buf = ""

        try:
            while True:
                rlist, _, _ = select.select([master_fd], [], [], 0.1)
                if rlist:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError as exc:
                        if exc.errno == errno.EIO:
                            break
                        raise
                    if not chunk:
                        break

                    text = chunk.decode("utf-8", errors="replace")
                    pending_buf += text

                    if plan.use_sudo and not password_sent and SUDO_PROMPT_TOKEN in pending_buf:
                        pending_buf = pending_buf.replace(SUDO_PROMPT_TOKEN, "")
                        if admin_password is not None:
                            try:
                                os.write(master_fd, (admin_password + "\n").encode("utf-8"))
                            except OSError:
                                pass
                        password_sent = True
                        # Re-enable ECHO for interactive script prompts after sudo auth.
                        try:
                            attrs = termios.tcgetattr(master_fd)
                            attrs[3] |= termios.ECHO
                            termios.tcsetattr(master_fd, termios.TCSANOW, attrs)
                        except termios.error:
                            pass

                    # Avoid emitting a partial sudo prompt prefix before it's complete.
                    if (
                        plan.use_sudo
                        and not password_sent
                        and any(
                            SUDO_PROMPT_TOKEN.startswith(pending_buf[-k:])
                            for k in range(1, min(len(pending_buf), len(SUDO_PROMPT_TOKEN)) + 1)
                        )
                    ):
                        continue

                    if pending_buf:
                        on_output(strip_ansi(pending_buf))
                        pending_buf = ""
                elif proc.poll() is not None:
                    # Drain any remaining bytes once process exits.
                    while True:
                        r2, _, _ = select.select([master_fd], [], [], 0.02)
                        if not r2:
                            break
                        try:
                            chunk = os.read(master_fd, 4096)
                        except OSError:
                            break
                        if not chunk:
                            break
                        pending_buf += chunk.decode("utf-8", errors="replace")
                    break

            if pending_buf:
                cleaned = pending_buf.replace(SUDO_PROMPT_TOKEN, "")
                if cleaned:
                    on_output(strip_ansi(cleaned))

            rc = proc.wait()
        finally:
            with self._lock:
                self._master_fd = None
                self._proc = None
                cancelled = self._cancelled
            try:
                os.close(master_fd)
            except OSError:
                pass
            plan.cleanup()

        if cancelled:
            return ExecutionResult(False, rc, "Execution cancelled by user.", cancelled=True)
        if rc == 0:
            return ExecutionResult(True, 0, f"Completed successfully (exit code 0).")
        return ExecutionResult(False, rc, f"Process exited with code {rc}.")


def find_terminal_emulator() -> Optional[str]:
    """Find the first available desktop terminal emulator."""
    for term in TERMINAL_ORDER:
        found = shutil.which(term)
        if found:
            return found
    return None


def launch_in_terminal(plan: ExecutionPlan) -> ExecutionResult:
    """Launch an ExecutionPlan inside an external interactive desktop terminal."""
    term_bin = find_terminal_emulator()
    if not term_bin:
        plan.cleanup()
        return ExecutionResult(False, 1, "No supported terminal emulator found.")

    if plan.needs_chmod:
        ensure_executable(plan.item.path)

    cmd = list(plan.argv)
    if plan.use_sudo:
        sudo_bin = shutil.which("sudo") or "sudo"
        cmd = [sudo_bin, *cmd]

    shell_cmd = (
        f"cd {shlex.quote(str(plan.cwd))} && "
        f"{' '.join(shlex.quote(part) for part in cmd)}; "
        "rc=$?; "
        "printf '\\n[Finished with exit code %s. Press Enter to close]' \"$rc\"; "
        "read -r _"
    )

    term_name = os.path.basename(term_bin)
    if term_name == "gnome-terminal":
        term_argv = [term_bin, "--", "bash", "-c", shell_cmd]
    elif term_name == "xfce4-terminal":
        term_argv = [term_bin, "--command", f"bash -c {shlex.quote(shell_cmd)}"]
    elif term_name in ("konsole", "tilix", "kitty", "alacritty", "mate-terminal"):
        term_argv = [term_bin, "-e", "bash", "-c", shell_cmd]
    else:
        term_argv = [term_bin, "-e", "bash", "-c", shell_cmd]

    try:
        subprocess.Popen(term_argv, cwd=str(plan.cwd), start_new_session=True)
        return ExecutionResult(True, 0, f"Launched in {term_name}.")
    except OSError as exc:
        plan.cleanup()
        return ExecutionResult(False, 1, f"Failed to open {term_name}: {exc}")
