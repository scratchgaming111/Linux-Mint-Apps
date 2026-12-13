"""Admin password verification and in-memory session state for Script Runner."""

from __future__ import annotations

import os
import pwd
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

MAX_FAILED_ATTEMPTS = 3
LOCKOUT_SECONDS = 10.0

SubprocessRunner = Callable[..., subprocess.CompletedProcess]


@dataclass
class AuthResult:
    """Result of an admin password verification attempt."""

    ok: bool
    message: str
    is_admin: bool = False


def current_username() -> str:
    """Return the current effective Linux username."""
    return pwd.getpwuid(os.geteuid()).pw_name


def _default_runner(
    cmd: Sequence[str],
    *,
    input_text: str,
    timeout: float,
    env: dict[str, str],
) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(cmd),
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        check=False,
    )


def verify_admin_password(
    password: str,
    username: Optional[str] = None,
    runner: Optional[SubprocessRunner] = None,
) -> AuthResult:
    """Verify the user's password and sudo/admin privileges via `sudo -S -k -v`.

    The password is supplied only over a stdin pipe and never passed in command-line
    arguments, environment variables, or temporary files.
    """
    if not password:
        return AuthResult(False, "Admin password cannot be empty.")

    if "\n" in password or "\r" in password or "\x00" in password:
        return AuthResult(False, "Password contains unsupported control characters.")

    sudo_bin = shutil.which("sudo")
    if not sudo_bin:
        return AuthResult(False, "`sudo` was not found on this system.")

    user = username or current_username()
    exec_fn = runner or _default_runner

    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    # Prevent sudo from invoking any external GUI askpass helper during verification.
    env.pop("SUDO_ASKPASS", None)

    cmd = [sudo_bin, "-S", "-k", "-p", "", "-v"]
    try:
        proc = exec_fn(
            cmd,
            input_text=f"{password}\n",
            timeout=10.0,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return AuthResult(False, "Admin verification timed out.")
    except OSError as exc:
        return AuthResult(False, f"Failed to execute sudo: {exc}")

    if proc.returncode == 0:
        return AuthResult(True, f"Authenticated as admin ({user}).", is_admin=True)

    stderr_low = (proc.stderr or "").lower()
    if "not in the sudoers" in stderr_low or "may not run sudo" in stderr_low:
        return AuthResult(
            False,
            f"User '{user}' does not have admin (sudo) privileges.",
            is_admin=False,
        )
    if "incorrect password" in stderr_low or "sorry, try again" in stderr_low or "authentication failure" in stderr_low:
        return AuthResult(False, "Incorrect admin password. Please try again.")
    if "account" in stderr_low and ("locked" in stderr_low or "expired" in stderr_low):
        return AuthResult(False, "Account is locked or expired.")

    detail = (proc.stderr or "").strip()
    if detail:
        # Keep the error concise without echoing anything sensitive.
        first_line = detail.splitlines()[-1].strip()
        return AuthResult(False, f"Authentication failed: {first_line}")
    return AuthResult(False, "Authentication failed.")


def reset_sudo_timestamp() -> None:
    """Invalidate cached sudo credentials if sudo is available."""
    sudo_bin = shutil.which("sudo")
    if not sudo_bin:
        return
    try:
        subprocess.run(
            [sudo_bin, "-k"],
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


class AdminSession:
    """In-memory admin unlock session gate."""

    def __init__(
        self,
        username: Optional[str] = None,
        runner: Optional[SubprocessRunner] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.username = username or current_username()
        self._runner = runner
        self._clock = clock
        self._password: Optional[str] = None
        self.unlocked: bool = False
        self.failed_attempts: int = 0
        self.locked_until: float = 0.0

    def remaining_lockout_seconds(self) -> int:
        """Return remaining cooldown seconds if temporarily locked after failed attempts."""
        now = self._clock()
        if now >= self.locked_until:
            return 0
        return max(1, int(self.locked_until - now + 0.999))

    def unlock(self, password: str) -> AuthResult:
        """Verify password and unlock the session if valid."""
        wait_secs = self.remaining_lockout_seconds()
        if wait_secs > 0:
            return AuthResult(
                False,
                f"Too many failed attempts. Wait {wait_secs}s before trying again.",
            )

        res = verify_admin_password(password, username=self.username, runner=self._runner)
        if res.ok:
            self._password = password
            self.unlocked = True
            self.failed_attempts = 0
            self.locked_until = 0.0
            return res

        self.failed_attempts += 1
        if self.failed_attempts >= MAX_FAILED_ATTEMPTS:
            self.locked_until = self._clock() + LOCKOUT_SECONDS
            self.failed_attempts = 0
            return AuthResult(
                False,
                f"{res.message} Too many attempts — locked for {int(LOCKOUT_SECONDS)}s.",
                is_admin=res.is_admin,
            )
        remaining = MAX_FAILED_ATTEMPTS - self.failed_attempts
        return AuthResult(
            False,
            f"{res.message} ({remaining} attempt{'s' if remaining != 1 else ''} left)",
            is_admin=res.is_admin,
        )

    def lock(self, clear_sudo_cache: bool = True) -> None:
        """Lock the session and clear the in-memory admin secret."""
        self._password = None
        self.unlocked = False
        if clear_sudo_cache:
            reset_sudo_timestamp()

    def get_password(self) -> Optional[str]:
        """Return the in-memory admin password only when unlocked."""
        if not self.unlocked:
            return None
        return self._password
