"""System password verification (password-only PAM) and PAM system status helpers."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import AppConfig

PAM_CONFIG_PATH = Path("/usr/share/pam-configs/face-id-login")
PAM_APP_SERVICE_PATH = Path("/etc/pam.d/face-id-login-app")
PAM_COMMON_AUTH_PATH = Path("/etc/pam.d/common-auth")
PAM_HELPER_PATH = Path("/usr/lib/face-id-login/pam-face-auth")
POLKIT_DROPIN_PATH = Path(
    "/usr/lib/systemd/system/polkit-agent-helper@.service.d/50-face-id-login.conf"
)

# Services where Face ID MUST NEVER run (including our own app's password gate)
BLOCKED_PAM_SERVICES = frozenset(
    {
        "face-id-login-app",
        "chfn",
        "chsh",
        "passwd",
        "ssh",
        "sshd",
    }
)

SERVICE_CATEGORY_MAP = {
    "lightdm": "login",
    "lightdm-greeter": "login",
    "gdm-password": "login",
    "sddm": "login",
    "login": "login",
    "cinnamon": "screensaver",
    "cinnamon-screensaver": "screensaver",
    "gnome-screensaver": "screensaver",
    "xscreensaver": "screensaver",
    "mate-screensaver": "screensaver",
    "light-locker": "screensaver",
    "sudo": "sudo",
    "sudo-i": "sudo",
    "su": "sudo",
    "su-l": "sudo",
    "polkit-1": "polkit",
}


@dataclass(frozen=True)
class PamSystemStatus:
    """Describes whether Face ID PAM integration is installed and active."""

    pam_config_installed: bool
    common_auth_active: bool
    app_password_service_installed: bool
    helper_installed: bool
    polkit_dropin_installed: bool = False

    @property
    def fully_active(self) -> bool:
        return (
            self.pam_config_installed
            and self.common_auth_active
            and self.helper_installed
        )


def is_pam_service_allowed(pam_service: str, config: AppConfig) -> bool:
    """Return True if Face ID authentication is allowed for the given PAM service."""
    service = (pam_service or "").strip().lower()
    if not service or service in BLOCKED_PAM_SERVICES:
        return False
    if not config.enabled:
        return False
    category = SERVICE_CATEGORY_MAP.get(service)
    if category is None:
        return False
    return bool(config.services.get(category, False))


def verify_user_password(username: str, password: str) -> tuple[bool, str]:
    """Verify the user's Linux account password via password-only PAM (never Face ID)."""
    if not password:
        return False, "Please enter your password."
    try:
        import PAM  # provided by python3-pam
    except ImportError:
        return False, "Missing python3-pam package."

    # Prefer dedicated password-only PAM service installed by the .deb;
    # fallback to chfn (explicitly blocked in pam-face-auth) if running uninstalled from source.
    pam_service = "face-id-login-app" if PAM_APP_SERVICE_PATH.exists() else "chfn"

    def _conv(_auth, query_list, _user_data):
        responses = []
        for _query, qtype in query_list:
            if qtype in (PAM.PAM_PROMPT_ECHO_OFF, PAM.PAM_PROMPT_ECHO_ON):
                responses.append((password, 0))
            else:
                responses.append(("", 0))
        return responses

    try:
        auth = PAM.pam()
        auth.start(pam_service)
        auth.set_item(PAM.PAM_USER, username)
        auth.set_item(PAM.PAM_CONV, _conv)
        auth.authenticate()
        return True, "Authenticated"
    except PAM.error as exc:
        msg = exc.args[0] if exc.args else "Authentication failed"
        return False, f"Incorrect password ({msg})."
    except Exception as exc:
        return False, f"Password verification error: {exc}"


def get_pam_system_status() -> PamSystemStatus:
    """Inspect system PAM files to report whether Face ID login is active."""
    common_active = False
    if PAM_COMMON_AUTH_PATH.exists():
        try:
            text = PAM_COMMON_AUTH_PATH.read_text(encoding="utf-8", errors="ignore")
            common_active = "pam-face-auth" in text
        except OSError:
            common_active = False
    return PamSystemStatus(
        pam_config_installed=PAM_CONFIG_PATH.exists(),
        common_auth_active=common_active,
        app_password_service_installed=PAM_APP_SERVICE_PATH.exists(),
        helper_installed=PAM_HELPER_PATH.exists() and os.access(PAM_HELPER_PATH, os.X_OK),
        polkit_dropin_installed=POLKIT_DROPIN_PATH.exists(),
    )


def _run_pam_auth_update(args: list[str]) -> tuple[bool, str]:
    cmd = ["pam-auth-update", *args]
    if os.geteuid() != 0:
        cmd = ["pkexec", *cmd]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode == 0:
            return True, ""
        err = (proc.stderr or proc.stdout or "").strip()
        return False, err or f"pam-auth-update exited with {proc.returncode}"
    except Exception as exc:
        return False, str(exc)


def enable_system_pam() -> tuple[bool, str]:
    """Run pam-auth-update (via pkexec if non-root) to ensure Face ID PAM profile is active."""
    if not PAM_CONFIG_PATH.exists():
        return False, "System PAM profile not found. Install the .deb package first."
    ok, err = _run_pam_auth_update(["--package", "--enable", "face-id-login"])
    if ok:
        return True, "System Face ID PAM authentication enabled."
    return False, err


def disable_system_pam() -> tuple[bool, str]:
    """Disable the Face ID PAM profile in /etc/pam.d/common-auth."""
    ok, err = _run_pam_auth_update(["--package", "--remove", "face-id-login"])
    if ok:
        return True, "System Face ID PAM authentication disabled."
    return False, err
