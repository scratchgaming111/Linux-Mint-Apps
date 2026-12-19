#!/usr/bin/env python3
"""Password-gated launcher for Antigravity CLI (`agy --dangerously-skip-permissions`)."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
import ctypes
import ctypes.util
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import pwd
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading

APP_NAME = "Antigravity Autopilot"
APP_VERSION = "1.2.0"
VERSION = APP_VERSION
MAX_ATTEMPTS = 3
MAX_RECENT_WORKSPACES = 8
DEFAULT_HISTORY_LIMIT = 20

FACE_AUTH_HELPER = Path("/usr/lib/face-id-login/pam-face-auth")
FACE_ID_CONFIG_DIR_REL = ".local/share/face-id-login"
PAM_APP_PASSWORD_SERVICE = Path("/etc/pam.d/face-id-login-app")
DEFAULT_FACE_AUTH_TIMEOUT_SEC = 4.0
FACE_AUTH_TIMEOUT_BUFFER_SEC = 6.0

PAM_SUCCESS = 0
PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2
PAM_ERROR_MSG = 3
PAM_TEXT_INFO = 4
PAM_CONV_ERR = 19

CLI_ONLY_FLAGS = frozenset({
    "-p",
    "--print",
    "--prompt",
    "-c",
    "--continue",
    "-r",
    "--resume",
    "--conversation",
})

SENSITIVE_VALUE_FLAGS = frozenset({
    "-p",
    "--print",
    "--prompt",
    "-i",
    "--prompt-interactive",
    "--settings",
    "--json-schema",
})

SAFE_VALUE_FLAGS = frozenset({
    "--add-dir",
    "--agent",
    "--conversation",
    "--effort",
    "--input-format",
    "--log-file",
    "--mode",
    "--model",
    "--output-format",
    "--print-timeout",
    "--project",
    "-r",
    "--resume",
})

EFFORT_OPTIONS = ("Default", "none", "low", "medium", "high", "xhigh", "max")
AGENT_MODE_OPTIONS = ("Default", "accept-edits", "auto", "plan")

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

_TERMINAL_WRAPPER_SCRIPT = (
    '"$@"\n'
    "rc=$?\n"
    'if [ "$rc" -ne 0 ]; then\n'
    "  printf '\\n[agy exited with code %s. Press Enter to close]' \"$rc\"\n"
    "  read -r _\n"
    "fi\n"
    'exit "$rc"'
)


class PamHandle(ctypes.Structure):
    """Opaque PAM handle structure."""


class PamMessage(ctypes.Structure):
    """PAM conversation message struct."""

    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]


class PamResponse(ctypes.Structure):
    """PAM conversation response struct."""

    _fields_ = [("resp", ctypes.c_char_p), ("resp_retcode", ctypes.c_int)]


CONV_FUNC = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.POINTER(PamMessage)),
    ctypes.POINTER(ctypes.POINTER(PamResponse)),
    ctypes.c_void_p,
)


class PamConv(ctypes.Structure):
    """PAM conversation struct."""

    _fields_ = [("conv", CONV_FUNC), ("appdata_ptr", ctypes.c_void_p)]


def _load_pam_libs():
    """Load libpam and libc shared libraries via ctypes."""
    pam_name = ctypes.util.find_library("pam") or "libpam.so.0"
    c_name = ctypes.util.find_library("c") or "libc.so.6"
    libpam = ctypes.CDLL(pam_name)
    libc = ctypes.CDLL(c_name)
    libc.calloc.restype = ctypes.c_void_p
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    libc.free.restype = None
    libc.free.argtypes = [ctypes.c_void_p]
    libpam.pam_start.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.POINTER(PamConv),
        ctypes.POINTER(ctypes.POINTER(PamHandle)),
    ]
    libpam.pam_start.restype = ctypes.c_int
    libpam.pam_authenticate.argtypes = [ctypes.POINTER(PamHandle), ctypes.c_int]
    libpam.pam_authenticate.restype = ctypes.c_int
    libpam.pam_acct_mgmt.argtypes = [ctypes.POINTER(PamHandle), ctypes.c_int]
    libpam.pam_acct_mgmt.restype = ctypes.c_int
    libpam.pam_end.argtypes = [ctypes.POINTER(PamHandle), ctypes.c_int]
    libpam.pam_end.restype = ctypes.c_int
    libpam.pam_strerror.argtypes = [ctypes.POINTER(PamHandle), ctypes.c_int]
    libpam.pam_strerror.restype = ctypes.c_char_p
    return libpam, libc


def _free_pam_responses(libc, resp_array, allocated_ptrs: list[int], base_addr: int) -> None:
    """Release partially allocated PAM response memory before returning PAM_CONV_ERR."""
    free_fn = getattr(libc, "free", None)
    if free_fn is None:
        return
    for ptr in allocated_ptrs:
        if ptr:
            free_fn(ptr)
    if base_addr:
        free_fn(base_addr)
    if resp_array is not None:
        resp_array[0] = ctypes.POINTER(PamResponse)()


def _notify_status(callback: Callable[[str], None] | None, text: str) -> None:
    """Safely deliver a PAM informational/error message to an optional callback."""
    if callback is None or not text:
        return
    try:
        callback(text)
    except Exception:
        pass


def _get_face_id_data_dir(username: str, data_dir: Path | None = None) -> Path:
    """Return the user's face-id-login data directory."""
    if data_dir is not None:
        return Path(data_dir)
    try:
        home = Path(pwd.getpwnam(username).pw_dir)
    except KeyError:
        home = Path(os.path.expanduser("~"))
    return home / FACE_ID_CONFIG_DIR_REL


def _load_face_id_config(data_dir: Path) -> dict:
    """Load face-id-login config.json, returning an empty dict if missing or invalid."""
    cfg_path = data_dir / "config.json"
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _get_face_id_timeout_sec(username: str, data_dir: Path | None = None) -> float:
    """Compute subprocess timeout for pam-face-auth based on user config."""
    cfg = _load_face_id_config(_get_face_id_data_dir(username, data_dir))
    raw_timeout = cfg.get("auth_timeout_sec", DEFAULT_FACE_AUTH_TIMEOUT_SEC)
    try:
        auth_timeout = float(raw_timeout)
    except (TypeError, ValueError):
        auth_timeout = DEFAULT_FACE_AUTH_TIMEOUT_SEC
    auth_timeout = max(min(auth_timeout, 15.0), 1.0)
    return auth_timeout + FACE_AUTH_TIMEOUT_BUFFER_SEC


def is_face_id_available(
    username: str,
    env: Mapping[str, str] | None = None,
    *,
    helper_path: Path | None = None,
    data_dir: Path | None = None,
) -> tuple[bool, str]:
    """Return (available, reason) without opening the camera."""
    environ = env if env is not None else os.environ
    if environ.get("PAM_RHOST") or environ.get("SSH_CONNECTION") or environ.get("SSH_TTY"):
        return False, "Remote SSH session detected."

    helper = Path(helper_path) if helper_path is not None else FACE_AUTH_HELPER
    if not helper.is_file() or not os.access(helper, os.X_OK):
        return False, "Face ID helper not installed."

    user_data_dir = _get_face_id_data_dir(username, data_dir)
    if not user_data_dir.is_dir():
        return False, "Face ID is not configured."

    cfg = _load_face_id_config(user_data_dir)
    if cfg.get("enabled") is False:
        return False, "Face ID is disabled."
    services = cfg.get("services")
    if isinstance(services, dict) and services.get("login") is False:
        return False, "Face ID login service is disabled."

    profiles_path = user_data_dir / "profiles.json"
    try:
        raw_profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False, "No Face ID profile found."
    profiles = raw_profiles.get("profiles", []) if isinstance(raw_profiles, dict) else []
    has_enabled = any(
        isinstance(item, dict) and item.get("enabled", True) and item.get("embeddings")
        for item in profiles
    )
    if not has_enabled:
        return False, "No enabled Face ID profile found."

    return True, ""


def _pam_password_services(password_only: bool) -> tuple[bytes, ...]:
    """Return ordered PAM service names, preferring password-only services when requested."""
    if not password_only:
        return (b"login", b"common-auth")
    if PAM_APP_PASSWORD_SERVICE.exists():
        return (b"face-id-login-app", b"chfn")
    return (b"chfn", b"login", b"common-auth")


def verify_user_account(username: str) -> tuple[bool, str]:
    """Verify Linux account validity via PAM pam_acct_mgmt without re-prompting auth."""
    try:
        libpam, _libc = _load_pam_libs()
    except OSError as exc:
        return False, f"Failed to load PAM library: {exc}"

    def _deny_conv(_n_messages, _messages, _p_response, _app_data):
        return PAM_CONV_ERR

    conv = PamConv(CONV_FUNC(_deny_conv), None)
    pamh = ctypes.POINTER(PamHandle)()
    encoded_user = username.encode("utf-8")

    start_rc = -1
    for service in _pam_password_services(password_only=True):
        start_rc = libpam.pam_start(service, encoded_user, ctypes.byref(conv), ctypes.byref(pamh))
        if start_rc == PAM_SUCCESS:
            break
        if pamh:
            libpam.pam_end(pamh, start_rc)
            pamh = ctypes.POINTER(PamHandle)()

    if start_rc != PAM_SUCCESS:
        return False, "Could not initialize PAM account session."

    acct_rc = libpam.pam_acct_mgmt(pamh, 0)
    err_msg = ""
    if acct_rc != PAM_SUCCESS:
        raw_err = libpam.pam_strerror(pamh, acct_rc)
        err_msg = raw_err.decode("utf-8", errors="replace") if raw_err else "Account check failed."

    libpam.pam_end(pamh, acct_rc)
    return acct_rc == PAM_SUCCESS, err_msg


def verify_user_face_id(
    username: str,
    env: Mapping[str, str] | None = None,
    *,
    helper_path: Path | None = None,
    data_dir: Path | None = None,
    timeout: float | None = None,
    status_callback: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Authenticate the local user via face-id-login's pam-face-auth helper."""
    environ = env if env is not None else os.environ
    available, reason = is_face_id_available(
        username,
        environ,
        helper_path=helper_path,
        data_dir=data_dir,
    )
    if not available:
        return False, reason

    helper = Path(helper_path) if helper_path is not None else FACE_AUTH_HELPER
    effective_timeout = (
        float(timeout)
        if timeout is not None
        else _get_face_id_timeout_sec(username, data_dir=data_dir)
    )
    face_env = dict(environ)
    face_env["PAM_TYPE"] = "auth"
    face_env["PAM_USER"] = username
    face_env["PAM_SERVICE"] = "login"

    _notify_status(status_callback, f"Scanning Face ID for {username}...")

    proc: subprocess.Popen | None = None
    try:
        proc = subprocess.Popen(
            [str(helper)],
            env=face_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        rc = proc.wait(timeout=effective_timeout)
    except subprocess.TimeoutExpired:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)
        return False, "Face ID timed out."
    except KeyboardInterrupt:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)
        raise
    except OSError as exc:
        return False, f"Face ID error: {exc}"

    if rc != 0:
        return False, "Face not detected or did not match."

    acct_ok, acct_err = verify_user_account(username)
    if not acct_ok:
        return False, acct_err
    return True, ""


def verify_user_password(
    username: str,
    password: str,
    status_callback: Callable[[str], None] | None = None,
    *,
    password_only: bool = False,
) -> tuple[bool, str]:
    """Verify the user's Linux account password and account validity via PAM."""
    if not password:
        return False, "Password cannot be empty."

    try:
        libpam, libc = _load_pam_libs()
    except OSError as exc:
        return False, f"Failed to load PAM library: {exc}"

    encoded_pw = password.encode("utf-8")
    encoded_user = username.encode("utf-8")
    pam_messages: list[str] = []

    def _conv(n_messages, messages, p_response, _app_data):
        if n_messages <= 0:
            return PAM_CONV_ERR
        addr = libc.calloc(n_messages, ctypes.sizeof(PamResponse))
        if not addr:
            return PAM_CONV_ERR
        p_response[0] = ctypes.cast(addr, ctypes.POINTER(PamResponse))
        allocated_ptrs: list[int] = []

        for i in range(n_messages):
            msg_struct = messages[i].contents
            style = msg_struct.msg_style
            raw_msg = msg_struct.msg
            text = raw_msg.decode("utf-8", errors="replace").strip() if raw_msg else ""

            if style == PAM_PROMPT_ECHO_OFF:
                pw_ptr = libc.strdup(encoded_pw)
                if not pw_ptr:
                    _free_pam_responses(libc, p_response, allocated_ptrs, addr)
                    return PAM_CONV_ERR
                allocated_ptrs.append(pw_ptr)
                p_response[0][i].resp = pw_ptr
                p_response[0][i].resp_retcode = 0
            elif style == PAM_PROMPT_ECHO_ON:
                # Never transmit passwords to an echo-on prompt.
                if text:
                    pam_messages.append(text)
                    _notify_status(status_callback, text)
                _free_pam_responses(libc, p_response, allocated_ptrs, addr)
                return PAM_CONV_ERR
            elif style in (PAM_TEXT_INFO, PAM_ERROR_MSG):
                if text:
                    pam_messages.append(text)
                    _notify_status(status_callback, text)
                p_response[0][i].resp = None
                p_response[0][i].resp_retcode = 0
            else:
                p_response[0][i].resp = None
                p_response[0][i].resp_retcode = 0
        return PAM_SUCCESS

    conv = PamConv(CONV_FUNC(_conv), None)
    pamh = ctypes.POINTER(PamHandle)()

    start_rc = -1
    for service in _pam_password_services(password_only=password_only):
        start_rc = libpam.pam_start(service, encoded_user, ctypes.byref(conv), ctypes.byref(pamh))
        if start_rc == PAM_SUCCESS:
            break
        if pamh:
            libpam.pam_end(pamh, start_rc)
            pamh = ctypes.POINTER(PamHandle)()

    if start_rc != PAM_SUCCESS:
        return False, "Could not initialize PAM authentication session."

    auth_rc = libpam.pam_authenticate(pamh, 0)
    final_rc = auth_rc
    if auth_rc == PAM_SUCCESS:
        final_rc = libpam.pam_acct_mgmt(pamh, 0)

    err_msg = ""
    if final_rc != PAM_SUCCESS:
        raw_err = libpam.pam_strerror(pamh, final_rc)
        base_err = raw_err.decode("utf-8", errors="replace") if raw_err else "Authentication failed."
        if pam_messages:
            err_msg = f"{base_err} ({'; '.join(pam_messages)})"
        else:
            err_msg = base_err

    libpam.pam_end(pamh, final_rc)
    return final_rc == PAM_SUCCESS, err_msg


def current_username() -> str:
    """Return the effective local username."""
    return pwd.getpwuid(os.geteuid()).pw_name


def build_env() -> dict[str, str]:
    """Return environment with ~/.local/bin included in PATH."""
    env = os.environ.copy()
    local_bin = os.path.expanduser("~/.local/bin")
    path_parts = env.get("PATH", "").split(":") if env.get("PATH") else []
    if local_bin not in path_parts:
        env["PATH"] = f"{local_bin}:{env.get('PATH', '/usr/local/bin:/usr/bin:/bin')}"
    return env


def find_agy(env: Mapping[str, str]) -> str | None:
    """Locate the agy CLI executable."""
    found = shutil.which("agy", path=env.get("PATH"))
    if found:
        return found
    for candidate in (
        os.path.expanduser("~/.local/bin/agy"),
        "/usr/local/bin/agy",
        "/usr/bin/agy",
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def default_workdir() -> str:
    """Choose default workspace directory (~/Projects if present, else ~)."""
    projects = os.path.expanduser("~/Projects")
    if os.path.isdir(projects):
        return projects
    return os.path.expanduser("~")


def get_state_path() -> Path:
    """Return path to the persisted GUI state JSON file."""
    return Path(os.path.expanduser("~/.config/agy-autopilot/state.json"))


def get_history_path() -> Path:
    """Return path to the JSONL launch audit log file."""
    return Path(os.path.expanduser("~/.local/state/agy-autopilot/history.log"))


def _deduplicate_paths(paths: Sequence[str], limit: int) -> list[str]:
    """Normalize, deduplicate, and bound a sequence of workspace paths."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in paths:
        if not isinstance(raw, str) or not raw.strip():
            continue
        norm = os.path.abspath(os.path.expanduser(raw.strip()))
        if norm in seen:
            continue
        seen.add(norm)
        result.append(norm)
        if len(result) >= limit:
            break
    return result


def load_state(state_path: Path | None = None) -> dict:
    """Load persisted state JSON, returning defaults if missing or invalid."""
    path = state_path or get_state_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"recent_workspaces": []}
    if not isinstance(data, dict):
        return {"recent_workspaces": []}
    recent = data.get("recent_workspaces", [])
    if not isinstance(recent, list):
        recent = []
    return {**data, "recent_workspaces": _deduplicate_paths(recent, MAX_RECENT_WORKSPACES)}


def save_state(state: dict, state_path: Path | None = None) -> None:
    """Persist state JSON atomically to disk."""
    path = state_path or get_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def record_recent_workspace(workdir: str, state_path: Path | None = None) -> list[str]:
    """Prepend a workspace to recent history (max 8) and save state."""
    path = state_path or get_state_path()
    state = load_state(path)
    updated = _deduplicate_paths([workdir, *state.get("recent_workspaces", [])], MAX_RECENT_WORKSPACES)
    state["recent_workspaces"] = updated
    save_state(state, path)
    return updated


def get_workspace_presets(state_path: Path | None = None) -> list[str]:
    """Return existing recent workspaces followed by standard directory presets."""
    state = load_state(state_path)
    candidates = [
        *state.get("recent_workspaces", []),
        default_workdir(),
        os.path.expanduser("~/Projects"),
        os.path.expanduser("~"),
    ]
    existing = [p for p in _deduplicate_paths(candidates, MAX_RECENT_WORKSPACES + 3) if os.path.isdir(p)]
    return existing[:MAX_RECENT_WORKSPACES] if existing else [default_workdir()]


def _shorten_home(path: str) -> str:
    """Display path with ~ prefix when inside the user's home directory."""
    home = os.path.expanduser("~")
    if path == home:
        return "~"
    if path.startswith(home + os.sep):
        return "~" + path[len(home):]
    return path


def sanitize_flags_for_history(args: Sequence[str]) -> list[str]:
    """Return CLI flags with prompt text, positional prompts, and secrets redacted."""
    sanitized: list[str] = []
    redact_next = False
    keep_next_value = False

    for arg in args:
        if redact_next:
            sanitized.append("[redacted]")
            redact_next = False
            continue
        if keep_next_value:
            sanitized.append(arg)
            keep_next_value = False
            continue

        if "=" in arg and arg.startswith("-"):
            flag, _val = arg.split("=", 1)
            if flag in SENSITIVE_VALUE_FLAGS:
                sanitized.append(f"{flag}=[redacted]")
            else:
                sanitized.append(arg)
            continue

        if arg in SENSITIVE_VALUE_FLAGS:
            sanitized.append(arg)
            redact_next = True
        elif arg in SAFE_VALUE_FLAGS:
            sanitized.append(arg)
            keep_next_value = True
        elif arg.startswith("-"):
            sanitized.append(arg)
        else:
            # Positional arguments may contain prompt text or secret inputs.
            sanitized.append("[redacted]")

    return sanitized


def append_launch_history(
    user: str,
    workdir: str,
    mode: str,
    args: Sequence[str],
    history_path: Path | None = None,
    auth_method: str | None = None,
) -> dict:
    """Append a non-secret JSONL launch record to the audit history log."""
    path = history_path or get_history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "user": user,
        "workspace": os.path.abspath(os.path.expanduser(workdir)),
        "mode": mode,
        "flags": sanitize_flags_for_history(args),
    }
    if auth_method:
        record["auth_method"] = auth_method
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)
    return record


def read_launch_history(
    limit: int = DEFAULT_HISTORY_LIMIT,
    history_path: Path | None = None,
) -> list[dict]:
    """Read up to `limit` recent launch audit records (newest first)."""
    path = history_path or get_history_path()
    if not path.is_file():
        return []
    records: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            records.append(item)
    records.reverse()
    return records[:limit] if limit > 0 else records


def format_history_entry(entry: Mapping[str, object]) -> str:
    """Format a launch history entry as a concise human-readable line."""
    ts = str(entry.get("timestamp", "unknown"))
    mode = str(entry.get("mode", "?"))
    auth_method = entry.get("auth_method")
    mode_label = f"{mode}/{auth_method}" if auth_method else mode
    user = str(entry.get("user", "?"))
    workspace = str(entry.get("workspace", "?"))
    flags = entry.get("flags") or []
    flags_str = " ".join(str(f) for f in flags) if isinstance(flags, list) else str(flags)
    return f"{ts}  [{mode_label}]  {user}  {workspace}  {flags_str}".rstrip()


def print_launch_history(
    limit: int = DEFAULT_HISTORY_LIMIT,
    history_path: Path | None = None,
) -> int:
    """Print recent autopilot launch audit records to stdout."""
    entries = read_launch_history(limit=limit, history_path=history_path)
    if not entries:
        print("No autopilot launches recorded yet.")
        return 0
    for entry in entries:
        print(format_history_entry(entry))
    return 0


def split_passthrough_args(argv: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split argv at the first `--` separator into autopilot args and raw agy args."""
    items = list(argv)
    if "--" not in items:
        return items, []
    idx = items.index("--")
    return items[:idx], items[idx + 1:]


def parse_cli_args(argv: Sequence[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    """Parse autopilot flags while preserving unknown flags and `--` passthrough args."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    autopilot_argv, passthrough_argv = split_passthrough_args(raw_argv)

    parser = argparse.ArgumentParser(
        prog="agy-autopilot",
        description="Password-gated launcher for `agy --dangerously-skip-permissions`.",
        add_help=False,
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--gui", action="store_true", help="Open the GTK 3 password dialog")
    mode_group.add_argument("--cli", action="store_true", help="Force terminal CLI authentication")
    parser.add_argument(
        "--password-only",
        action="store_true",
        help="Skip Face ID and prompt directly for Linux password",
    )
    parser.add_argument("--history", action="store_true", help="Show recent autopilot launch history")
    parser.add_argument("--version", action="store_true", help="Show version and exit")
    parser.add_argument("-h", "--help", action="store_true", help="Show help and exit")

    known, remaining = parser.parse_known_args(autopilot_argv)
    extra_args = [*remaining, *passthrough_argv]
    return known, extra_args


def has_cli_only_flag(extra_args: Sequence[str]) -> bool:
    """Return True if any forwarded arg requests non-GUI CLI/print/session behavior."""
    for arg in extra_args:
        flag = arg.split("=", 1)[0]
        if flag in CLI_ONLY_FLAGS:
            return True
    return False


def should_open_gui(
    force_gui: bool,
    force_cli: bool,
    extra_args: Sequence[str],
    is_tty: bool,
    env: Mapping[str, str],
) -> bool:
    """Decide whether to open the GTK 3 GUI or stay in CLI mode."""
    if force_cli:
        return False
    if force_gui:
        return True
    has_display = bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
    return (not is_tty) and has_display and (not has_cli_only_flag(extra_args))


def build_agy_args(
    *,
    session_mode: str = "new",
    resume_id: str = "",
    model: str = "",
    effort: str = "Default",
    agent_mode: str = "Default",
    add_dir: str = "",
    sandbox: bool = False,
    initial_prompt: str = "",
    extra_args: Sequence[str] = (),
) -> list[str]:
    """Build the argument list passed to `agy`."""
    args = ["--dangerously-skip-permissions"]
    if session_mode == "continue":
        args.append("--continue")
    elif session_mode == "resume" and resume_id.strip():
        args.extend(["--resume", resume_id.strip()])

    if model.strip():
        args.extend(["--model", model.strip()])
    if effort and effort != "Default":
        args.extend(["--effort", effort])
    if agent_mode and agent_mode != "Default":
        args.extend(["--mode", agent_mode])
    if add_dir.strip():
        args.extend(["--add-dir", os.path.expanduser(add_dir.strip())])
    if sandbox:
        args.append("--sandbox")
    if initial_prompt.strip():
        args.extend(["--prompt-interactive", initial_prompt.strip()])
    args.extend(extra_args)
    return args


def build_terminal_wrapper_command(
    agy_path: str,
    agy_args: Sequence[str],
    env: Mapping[str, str],
) -> list[str]:
    """Build an `sh -c` wrapper command that pauses on non-zero `agy` exit."""
    return [
        "env",
        f"PATH={env['PATH']}",
        "sh",
        "-c",
        _TERMINAL_WRAPPER_SCRIPT,
        "agy-autopilot",
        agy_path,
        *agy_args,
    ]


def build_terminal_command(
    terminal_name: str,
    exe_path: str,
    workdir: str,
    wrapper_cmd: Sequence[str],
) -> tuple[list[str], str | None]:
    """Construct terminal emulator argv and optional cwd override uniformly."""
    cmd_list = list(wrapper_cmd)
    quoted_cmd = " ".join(shlex.quote(arg) for arg in cmd_list)

    specs: dict[str, tuple[list[str], str | None]] = {
        "gnome-terminal": (
            [exe_path, f"--title={APP_NAME}", f"--working-directory={workdir}", "--", *cmd_list],
            None,
        ),
        "xfce4-terminal": (
            [exe_path, f"--title={APP_NAME}", f"--working-directory={workdir}", "-x", *cmd_list],
            None,
        ),
        "konsole": (
            [exe_path, "--workdir", workdir, "-p", f"tabtitle={APP_NAME}", "-e", *cmd_list],
            None,
        ),
        "tilix": (
            [exe_path, f"--working-directory={workdir}", "-e", quoted_cmd],
            None,
        ),
        "kitty": (
            [exe_path, "--title", APP_NAME, "--directory", workdir, *cmd_list],
            None,
        ),
        "alacritty": (
            [exe_path, "--title", APP_NAME, "--working-directory", workdir, "-e", *cmd_list],
            None,
        ),
        "mate-terminal": (
            [exe_path, f"--title={APP_NAME}", f"--working-directory={workdir}", "-x", *cmd_list],
            None,
        ),
        "x-terminal-emulator": (
            [exe_path, "-e", *cmd_list],
            workdir,
        ),
    }
    if terminal_name not in specs:
        raise ValueError(f"Unsupported terminal emulator: {terminal_name}")
    return specs[terminal_name]


def launch_in_terminal(
    agy_path: str,
    workdir: str,
    agy_args: Sequence[str],
    env: dict[str, str],
) -> None:
    """Open a supported terminal emulator running wrapped `agy`."""
    wrapper_cmd = build_terminal_wrapper_command(agy_path, agy_args, env)
    for term_name in TERMINAL_ORDER:
        exe_path = shutil.which(term_name, path=env.get("PATH"))
        if not exe_path:
            continue
        argv, cwd_override = build_terminal_command(term_name, exe_path, workdir, wrapper_cmd)
        kwargs: dict = {"env": env, "start_new_session": True}
        if cwd_override is not None:
            kwargs["cwd"] = cwd_override
        subprocess.Popen(argv, **kwargs)
        return

    raise RuntimeError(
        "No supported terminal emulator found "
        f"(tried {', '.join(TERMINAL_ORDER)})."
    )


def run_cli(
    extra_args: list[str],
    *,
    password_only: bool = False,
    face_available_fn: Callable[..., tuple[bool, str]] = is_face_id_available,
    face_verify_fn: Callable[..., tuple[bool, str]] = verify_user_face_id,
    password_verify_fn: Callable[..., tuple[bool, str]] = verify_user_password,
) -> int:
    """Authenticate in terminal (Face ID by default, password fallback) and exec `agy`."""
    env = build_env()
    agy_path = find_agy(env)
    if not agy_path:
        print("Error: 'agy' executable not found in PATH or ~/.local/bin/agy.", file=sys.stderr)
        return 1

    user = current_username()
    cwd = os.getcwd()
    print(f"{APP_NAME} v{APP_VERSION}")
    print(f"User:      {user}")
    print(f"Workspace: {cwd}")
    print("Mode:      agy --dangerously-skip-permissions (all tool permissions auto-approved)")
    print()

    agy_args = ["--dangerously-skip-permissions", *extra_args]
    cmd = [agy_path, *agy_args]

    if not password_only:
        face_ok_avail, _reason = face_available_fn(user, env)
        if face_ok_avail:
            print(f"[agy-autopilot] Trying Face ID for {user} (Ctrl+C to use password)...")
            try:
                face_ok, face_err = face_verify_fn(user, env)
            except KeyboardInterrupt:
                print("\n[agy-autopilot] Face ID skipped. Falling back to password.")
            else:
                if face_ok:
                    print(f"[agy-autopilot] Face ID verified for {user}.")
                    append_launch_history(user, cwd, "cli", agy_args, auth_method="face-id")
                    os.execvpe(agy_path, cmd, env)
                    return 0
                detail = f" ({face_err})" if face_err else ""
                print(f"[agy-autopilot] Face ID not detected{detail}. Falling back to password.")

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            password = getpass.getpass(f"[agy-autopilot] Enter password for {user}: ")
        except (KeyboardInterrupt, EOFError):
            print("\nCancelled.", file=sys.stderr)
            return 130

        ok, err = password_verify_fn(
            user,
            password,
            status_callback=lambda msg: print(f"[PAM] {msg}"),
            password_only=True,
        )
        password = ""
        if ok:
            append_launch_history(user, cwd, "cli", agy_args, auth_method="password")
            os.execvpe(agy_path, cmd, env)
            return 0

        remaining = MAX_ATTEMPTS - attempt
        if remaining > 0:
            print(f"Authentication failed ({err}). {remaining} attempt(s) remaining.", file=sys.stderr)
        else:
            print("Authentication failed. Maximum attempts exceeded.", file=sys.stderr)

    return 1


def _default_password_only_verify(
    username: str,
    password: str,
    status_callback: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Verify password without re-running Face ID PAM module."""
    return verify_user_password(
        username,
        password,
        status_callback=status_callback,
        password_only=True,
    )


def create_autopilot_window(
    *,
    agy_path: str | None,
    env: dict[str, str],
    user: str,
    extra_args: Sequence[str] = (),
    on_quit: Callable[[], None] | None = None,
    launch_fn: Callable[[str, str, Sequence[str], dict[str, str]], None] = launch_in_terminal,
    verify_fn: Callable[..., tuple[bool, str]] = _default_password_only_verify,
    face_verify_fn: Callable[..., tuple[bool, str]] = verify_user_face_id,
    face_available_fn: Callable[..., tuple[bool, str]] = is_face_id_available,
    password_only: bool = False,
    auto_face_id: bool = False,
    state_path: Path | None = None,
    history_path: Path | None = None,
):
    """Instantiate and return the GTK 3 AutopilotWindow without starting Gtk.main()."""
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    def _quit() -> None:
        if on_quit is not None:
            on_quit()
        elif Gtk.main_level() > 0:
            Gtk.main_quit()

    class AutopilotWindow(Gtk.Window):
        """GTK 3 Face ID / password-gated launcher dialog for Antigravity Autopilot."""

        def __init__(self) -> None:
            super().__init__(title=APP_NAME)
            self.set_default_size(520, -1)
            self.set_resizable(True)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_border_width(18)
            self.set_icon_name("agy-autopilot")

            self.attempts_left = MAX_ATTEMPTS
            self.extra_args = list(extra_args)
            self._syncing_workspace = False
            self._keymap = Gdk.Keymap.get_default()
            self._keymap_handler_id: int | None = None
            self._pw_visible = False
            self._closed = False
            self._face_available = (
                False if password_only else bool(face_available_fn(user, env)[0])
            )

            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            self.add(vbox)

            self._build_header(vbox)
            self._build_warning_bar(vbox)
            self._build_main_form(vbox)
            self._build_session_options(vbox)
            self._build_status_and_actions(vbox)

            self.connect("destroy", self._on_destroy)
            if self._keymap is not None:
                self._keymap_handler_id = self._keymap.connect(
                    "state-changed", lambda _km: self._update_caps_lock_indicator()
                )
            self._update_caps_lock_indicator()
            self._refresh_last_launch_label()

            if not agy_path:
                self._set_error("Executable 'agy' was not found in PATH or ~/.local/bin/agy.")
                self.unlock_btn.set_sensitive(False)
                self.pw_entry.set_sensitive(False)
                self.face_btn.set_sensitive(False)
            else:
                self.pw_entry.grab_focus()
                if auto_face_id and self._face_available:
                    GLib.idle_add(self._auto_start_face_id)

        def _build_header(self, vbox: Gtk.Box) -> None:
            header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            icon = Gtk.Image.new_from_icon_name("agy-autopilot", Gtk.IconSize.DIALOG)
            header_box.pack_start(icon, False, False, 0)

            title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            title_lbl = Gtk.Label()
            title_lbl.set_markup(f"<b><big>{APP_NAME}</big></b>  <small>v{APP_VERSION}</small>")
            title_lbl.set_xalign(0)
            subtitle_lbl = Gtk.Label(
                label="Authenticate to run agy with --dangerously-skip-permissions"
            )
            subtitle_lbl.set_xalign(0)
            subtitle_lbl.get_style_context().add_class("dim-label")
            title_box.pack_start(title_lbl, False, False, 0)
            title_box.pack_start(subtitle_lbl, False, False, 0)
            header_box.pack_start(title_box, True, True, 0)
            vbox.pack_start(header_box, False, False, 0)

        def _build_warning_bar(self, vbox: Gtk.Box) -> None:
            warn_box = Gtk.InfoBar()
            warn_box.set_message_type(Gtk.MessageType.WARNING)
            warn_lbl = Gtk.Label(
                label="All file edits, creations, and commands will run without manual review."
            )
            warn_lbl.set_line_wrap(True)
            warn_lbl.set_xalign(0)
            warn_box.get_content_area().add(warn_lbl)
            vbox.pack_start(warn_box, False, False, 0)

        def _build_main_form(self, vbox: Gtk.Box) -> None:
            grid = Gtk.Grid(column_spacing=12, row_spacing=10)
            vbox.pack_start(grid, True, True, 0)

            lbl_user = Gtk.Label(label="Account:")
            lbl_user.set_xalign(1)
            val_user = Gtk.Label()
            val_user.set_markup(f"<b>{GLib.markup_escape_text(user)}</b>")
            val_user.set_xalign(0)
            grid.attach(lbl_user, 0, 0, 1, 1)
            grid.attach(val_user, 1, 0, 1, 1)

            lbl_dir = Gtk.Label(label="Workspace:")
            lbl_dir.set_xalign(1)
            lbl_dir.set_valign(Gtk.Align.START)
            ws_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            self.workspace_combo = Gtk.ComboBoxText()
            self.workspace_combo.set_hexpand(True)
            self.dir_chooser = Gtk.FileChooserButton(
                title="Select Workspace Folder",
                action=Gtk.FileChooserAction.SELECT_FOLDER,
            )
            self.dir_chooser.set_hexpand(True)
            self._populate_workspaces()
            self.workspace_combo.connect("changed", self._on_workspace_combo_changed)
            self.dir_chooser.connect("file-set", self._on_dir_chooser_set)
            ws_box.pack_start(self.workspace_combo, False, False, 0)
            ws_box.pack_start(self.dir_chooser, False, False, 0)
            grid.attach(lbl_dir, 0, 1, 1, 1)
            grid.attach(ws_box, 1, 1, 1, 1)

            lbl_prompt = Gtk.Label(label="Task (optional):")
            lbl_prompt.set_xalign(1)
            lbl_prompt.set_valign(Gtk.Align.START)
            prompt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self.prompt_view = Gtk.TextView()
            self.prompt_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self.prompt_view.set_accepts_tab(False)
            self.prompt_view.connect("key-press-event", self._on_prompt_key_press)
            prompt_scroll = Gtk.ScrolledWindow()
            prompt_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            prompt_scroll.set_shadow_type(Gtk.ShadowType.IN)
            prompt_scroll.set_min_content_height(72)
            prompt_scroll.set_hexpand(True)
            prompt_scroll.add(self.prompt_view)
            prompt_hint = Gtk.Label(
                label="Leave blank for interactive agy session (Ctrl+Enter to launch)"
            )
            prompt_hint.set_xalign(0)
            prompt_hint.get_style_context().add_class("dim-label")
            prompt_box.pack_start(prompt_scroll, True, True, 0)
            prompt_box.pack_start(prompt_hint, False, False, 0)
            grid.attach(lbl_prompt, 0, 2, 1, 1)
            grid.attach(prompt_box, 1, 2, 1, 1)

            lbl_pw = Gtk.Label(label="Password:")
            lbl_pw.set_xalign(1)
            lbl_pw.set_valign(Gtk.Align.START)
            pw_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self.pw_entry = Gtk.Entry()
            self.pw_entry.set_visibility(False)
            self.pw_entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
            self.pw_entry.set_placeholder_text(f"Linux password for {user}")
            self.pw_entry.set_hexpand(True)
            self.pw_entry.set_icon_from_icon_name(
                Gtk.EntryIconPosition.SECONDARY, "view-reveal-symbolic"
            )
            self.pw_entry.set_icon_activatable(Gtk.EntryIconPosition.SECONDARY, True)
            self.pw_entry.set_icon_tooltip_text(
                Gtk.EntryIconPosition.SECONDARY, "Show/hide password"
            )
            self.pw_entry.connect("icon-press", self._on_pw_icon_press)
            self.pw_entry.connect("activate", self.on_unlock_clicked)
            self.pw_entry.connect(
                "key-press-event", lambda _w, _e: self._update_caps_lock_indicator() and False
            )
            self.pw_entry.connect(
                "focus-in-event", lambda _w, _e: self._update_caps_lock_indicator() and False
            )

            self.caps_lbl = Gtk.Label()
            self.caps_lbl.set_markup('<span foreground="#c64600"><b>Caps Lock is ON</b></span>')
            self.caps_lbl.set_xalign(0)
            self.caps_lbl.set_no_show_all(True)

            pw_box.pack_start(self.pw_entry, False, False, 0)
            pw_box.pack_start(self.caps_lbl, False, False, 0)
            grid.attach(lbl_pw, 0, 3, 1, 1)
            grid.attach(pw_box, 1, 3, 1, 1)

        def _build_session_options(self, vbox: Gtk.Box) -> None:
            self.options_expander = Gtk.Expander(label="Session Options")
            self.options_expander.set_expanded(False)

            opt_grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin_top=8)

            lbl_session = Gtk.Label(label="Session:")
            lbl_session.set_xalign(1)
            self.session_mode_combo = Gtk.ComboBoxText()
            self.session_mode_combo.append("new", "New Session")
            self.session_mode_combo.append("continue", "Continue Last (--continue)")
            self.session_mode_combo.append("resume", "Resume Conversation ID (--resume)")
            self.session_mode_combo.set_active_id("new")
            self.session_mode_combo.set_hexpand(True)
            self.session_mode_combo.connect("changed", self._on_session_mode_changed)
            opt_grid.attach(lbl_session, 0, 0, 1, 1)
            opt_grid.attach(self.session_mode_combo, 1, 0, 1, 1)

            self.lbl_resume = Gtk.Label(label="Conversation ID:")
            self.lbl_resume.set_xalign(1)
            self.resume_entry = Gtk.Entry()
            self.resume_entry.set_placeholder_text("Conversation ID for --resume")
            self.resume_entry.set_hexpand(True)
            self.lbl_resume.set_no_show_all(True)
            self.resume_entry.set_no_show_all(True)
            opt_grid.attach(self.lbl_resume, 0, 1, 1, 1)
            opt_grid.attach(self.resume_entry, 1, 1, 1, 1)

            lbl_model = Gtk.Label(label="Model:")
            lbl_model.set_xalign(1)
            self.model_combo = Gtk.ComboBoxText.new_with_entry()
            self.model_combo.set_hexpand(True)
            model_entry = self.model_combo.get_child()
            if isinstance(model_entry, Gtk.Entry):
                model_entry.set_placeholder_text("Default (optional --model)")
            opt_grid.attach(lbl_model, 0, 2, 1, 1)
            opt_grid.attach(self.model_combo, 1, 2, 1, 1)

            lbl_effort = Gtk.Label(label="Effort:")
            lbl_effort.set_xalign(1)
            self.effort_combo = Gtk.ComboBoxText()
            for item in EFFORT_OPTIONS:
                self.effort_combo.append(item, item)
            self.effort_combo.set_active_id("Default")
            self.effort_combo.set_hexpand(True)
            opt_grid.attach(lbl_effort, 0, 3, 1, 1)
            opt_grid.attach(self.effort_combo, 1, 3, 1, 1)

            lbl_mode = Gtk.Label(label="Agent mode:")
            lbl_mode.set_xalign(1)
            self.mode_combo = Gtk.ComboBoxText()
            for item in AGENT_MODE_OPTIONS:
                self.mode_combo.append(item, item)
            self.mode_combo.set_active_id("Default")
            self.mode_combo.set_hexpand(True)
            opt_grid.attach(lbl_mode, 0, 4, 1, 1)
            opt_grid.attach(self.mode_combo, 1, 4, 1, 1)

            lbl_add_dir = Gtk.Label(label="Extra dir:")
            lbl_add_dir.set_xalign(1)
            add_dir_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            self.add_dir_entry = Gtk.Entry()
            self.add_dir_entry.set_placeholder_text("Optional folder for --add-dir")
            self.add_dir_entry.set_hexpand(True)
            self.add_dir_browse_btn = Gtk.Button(label="Browse...")
            self.add_dir_browse_btn.connect("clicked", self._on_browse_add_dir)
            add_dir_box.pack_start(self.add_dir_entry, True, True, 0)
            add_dir_box.pack_start(self.add_dir_browse_btn, False, False, 0)
            opt_grid.attach(lbl_add_dir, 0, 5, 1, 1)
            opt_grid.attach(add_dir_box, 1, 5, 1, 1)

            self.sandbox_check = Gtk.CheckButton(label="Run in sandbox (--sandbox)")
            opt_grid.attach(self.sandbox_check, 1, 6, 1, 1)

            self.options_expander.add(opt_grid)
            vbox.pack_start(self.options_expander, False, False, 0)

        def _build_status_and_actions(self, vbox: Gtk.Box) -> None:
            self.last_launch_lbl = Gtk.Label(label="")
            self.last_launch_lbl.set_xalign(0)
            self.last_launch_lbl.set_line_wrap(True)
            self.last_launch_lbl.get_style_context().add_class("dim-label")
            vbox.pack_start(self.last_launch_lbl, False, False, 0)

            self.status_lbl = Gtk.Label(label="")
            self.status_lbl.set_xalign(0)
            self.status_lbl.set_line_wrap(True)
            vbox.pack_start(self.status_lbl, False, False, 0)

            action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self.history_btn = Gtk.Button(label="Recent Launches")
            self.history_btn.connect("clicked", self.on_history_clicked)
            action_box.pack_start(self.history_btn, False, False, 0)

            self.spinner = Gtk.Spinner()
            action_box.pack_start(self.spinner, False, False, 0)

            spacer = Gtk.Box()
            action_box.pack_start(spacer, True, True, 0)

            self.cancel_btn = Gtk.Button(label="Cancel")
            self.cancel_btn.connect("clicked", lambda _w: _quit())
            action_box.pack_start(self.cancel_btn, False, False, 0)

            self.face_btn = Gtk.Button(label="Face ID")
            self.face_btn.set_tooltip_text("Unlock with Face ID (falls back to password if not detected)")
            self.face_btn.connect("clicked", self.on_face_id_clicked)
            self.face_btn.set_no_show_all(True)
            if self._face_available:
                self.face_btn.show()
            action_box.pack_start(self.face_btn, False, False, 0)

            self.unlock_btn = Gtk.Button(label="Unlock & Launch agy")
            self.unlock_btn.get_style_context().add_class("suggested-action")
            self.unlock_btn.connect("clicked", self.on_unlock_clicked)
            action_box.pack_start(self.unlock_btn, False, False, 0)

            vbox.pack_start(action_box, False, False, 4)

        def _populate_workspaces(self) -> None:
            presets = get_workspace_presets(state_path=state_path)
            self._syncing_workspace = True
            try:
                self.workspace_combo.remove_all()
                for path in presets:
                    self.workspace_combo.append(path, _shorten_home(path))
                initial = presets[0] if presets else default_workdir()
                self.workspace_combo.set_active_id(initial)
                self.dir_chooser.set_current_folder(initial)
            finally:
                self._syncing_workspace = False

        def _on_workspace_combo_changed(self, _widget) -> None:
            if self._syncing_workspace:
                return
            chosen = self.workspace_combo.get_active_id()
            if not chosen or not os.path.isdir(chosen):
                return
            self._syncing_workspace = True
            try:
                self.dir_chooser.set_current_folder(chosen)
            finally:
                self._syncing_workspace = False

        def _on_dir_chooser_set(self, _widget) -> None:
            if self._syncing_workspace:
                return
            folder = self.dir_chooser.get_filename()
            if not folder:
                return
            self._syncing_workspace = True
            try:
                if not self.workspace_combo.set_active_id(folder):
                    self.workspace_combo.append(folder, _shorten_home(folder))
                    self.workspace_combo.set_active_id(folder)
            finally:
                self._syncing_workspace = False

        def _on_session_mode_changed(self, _widget) -> None:
            is_resume = self.session_mode_combo.get_active_id() == "resume"
            self.lbl_resume.set_visible(is_resume)
            self.resume_entry.set_visible(is_resume)

        def _on_browse_add_dir(self, _widget) -> None:
            dialog = Gtk.FileChooserDialog(
                title="Select Additional Workspace Directory",
                transient_for=self,
                action=Gtk.FileChooserAction.SELECT_FOLDER,
            )
            dialog.add_buttons(
                Gtk.STOCK_CANCEL,
                Gtk.ResponseType.CANCEL,
                Gtk.STOCK_OPEN,
                Gtk.ResponseType.OK,
            )
            current = self.add_dir_entry.get_text().strip()
            if current and os.path.isdir(os.path.expanduser(current)):
                dialog.set_current_folder(os.path.expanduser(current))
            if dialog.run() == Gtk.ResponseType.OK:
                chosen = dialog.get_filename()
                if chosen:
                    self.add_dir_entry.set_text(chosen)
            dialog.destroy()

        def _on_pw_icon_press(self, _entry, icon_pos, _event) -> None:
            if icon_pos != Gtk.EntryIconPosition.SECONDARY:
                return
            self._pw_visible = not self._pw_visible
            self.pw_entry.set_visibility(self._pw_visible)
            icon_name = "view-conceal-symbolic" if self._pw_visible else "view-reveal-symbolic"
            self.pw_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, icon_name)

        def _on_prompt_key_press(self, _widget, event) -> bool:
            ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
            if ctrl and event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                self.on_unlock_clicked(None)
                return True
            return False

        def _update_caps_lock_indicator(self) -> None:
            caps_on = bool(self._keymap.get_caps_lock_state()) if self._keymap is not None else False
            self.caps_lbl.set_visible(caps_on)

        def _on_destroy(self, _widget) -> None:
            self._closed = True
            if self._keymap is not None and self._keymap_handler_id is not None:
                if self._keymap.handler_is_connected(self._keymap_handler_id):
                    self._keymap.disconnect(self._keymap_handler_id)
                self._keymap_handler_id = None
            _quit()

        def _refresh_last_launch_label(self) -> None:
            entries = read_launch_history(limit=1, history_path=history_path)
            if not entries:
                self.last_launch_lbl.set_text("Last launch: none recorded yet")
                return
            last = entries[0]
            ts = str(last.get("timestamp", ""))
            ws = _shorten_home(str(last.get("workspace", "")))
            mode = str(last.get("mode", ""))
            self.last_launch_lbl.set_text(f"Last launch: {ts} · {ws} ({mode})")

        def get_prompt_text(self) -> str:
            """Return trimmed text from the multiline prompt TextView."""
            buf = self.prompt_view.get_buffer()
            start, end = buf.get_bounds()
            return buf.get_text(start, end, False).strip()

        def collect_agy_args(self) -> list[str]:
            """Collect selected GUI options and extra CLI args into `agy` argv."""
            model_entry = self.model_combo.get_child()
            model_text = model_entry.get_text() if isinstance(model_entry, Gtk.Entry) else ""
            return build_agy_args(
                session_mode=self.session_mode_combo.get_active_id() or "new",
                resume_id=self.resume_entry.get_text(),
                model=model_text,
                effort=self.effort_combo.get_active_id() or "Default",
                agent_mode=self.mode_combo.get_active_id() or "Default",
                add_dir=self.add_dir_entry.get_text(),
                sandbox=self.sandbox_check.get_active(),
                initial_prompt=self.get_prompt_text(),
                extra_args=self.extra_args,
            )

        def build_history_dialog(self) -> Gtk.Dialog:
            """Create a dialog displaying recent autopilot launch audit records."""
            dialog = Gtk.Dialog(
                title="Recent Launches",
                transient_for=self,
                modal=True,
            )
            dialog.add_button(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
            dialog.set_default_size(640, 320)

            entries = read_launch_history(limit=DEFAULT_HISTORY_LIMIT, history_path=history_path)
            text_view = Gtk.TextView()
            text_view.set_editable(False)
            text_view.set_cursor_visible(False)
            text_view.set_monospace(True)
            body = (
                "\n".join(format_history_entry(entry) for entry in entries)
                if entries
                else "No autopilot launches recorded yet."
            )
            text_view.get_buffer().set_text(body)

            scrolled = Gtk.ScrolledWindow()
            scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            scrolled.set_border_width(8)
            scrolled.add(text_view)
            dialog.get_content_area().pack_start(scrolled, True, True, 0)
            dialog.show_all()
            return dialog

        def on_history_clicked(self, _widget) -> None:
            dialog = self.build_history_dialog()
            dialog.run()
            dialog.destroy()

        def _set_error(self, message: str) -> None:
            escaped = GLib.markup_escape_text(message)
            self.status_lbl.set_markup(f'<span foreground="#cc0000">{escaped}</span>')

        def _set_pam_info(self, message: str) -> bool:
            self.status_lbl.set_text(message)
            return False

        def _set_busy(self, busy: bool) -> None:
            sensitive = not busy
            for widget in (
                self.unlock_btn,
                self.face_btn,
                self.pw_entry,
                self.dir_chooser,
                self.workspace_combo,
                self.prompt_view,
                self.options_expander,
                self.history_btn,
            ):
                widget.set_sensitive(sensitive)
            if busy:
                self.spinner.start()
            else:
                self.spinner.stop()

        def _launch_and_quit(
            self,
            workdir: str,
            agy_args: list[str],
            auth_method: str,
        ) -> bool:
            try:
                launch_fn(agy_path, workdir, agy_args, env)
                record_recent_workspace(workdir, state_path=state_path)
                append_launch_history(
                    user,
                    workdir,
                    "gui",
                    agy_args,
                    history_path=history_path,
                    auth_method=auth_method,
                )
            except Exception as exc:
                self._set_error(f"Launch failed: {exc}")
                return False
            _quit()
            return False

        def _auto_start_face_id(self) -> bool:
            if not self._closed and agy_path and self._face_available:
                self.on_face_id_clicked(None)
            return False

        def on_face_id_clicked(self, _widget) -> None:
            if not agy_path or not self._face_available:
                return
            workdir = (
                self.dir_chooser.get_filename()
                or self.workspace_combo.get_active_id()
                or default_workdir()
            )
            agy_args = self.collect_agy_args()

            self._set_busy(True)
            self.status_lbl.set_text(f"Scanning Face ID for {user}...")

            def worker() -> None:
                ok, err = face_verify_fn(
                    user,
                    env,
                    status_callback=lambda msg: GLib.idle_add(self._set_pam_info, msg),
                )
                GLib.idle_add(self._on_face_auth_done, ok, err, workdir, agy_args)

            threading.Thread(target=worker, daemon=True).start()

        def _on_face_auth_done(
            self,
            ok: bool,
            err: str,
            workdir: str,
            agy_args: list[str],
        ) -> bool:
            if self._closed:
                return False
            self._set_busy(False)
            if ok:
                self.status_lbl.set_text("Face ID verified. Launching agy...")
                return self._launch_and_quit(workdir, agy_args, "face-id")

            detail = f" ({err})" if err else ""
            self.status_lbl.set_text(
                f"Face ID not detected{detail}. Enter your Linux password to continue."
            )
            self.pw_entry.grab_focus()
            return False

        def on_unlock_clicked(self, _widget) -> None:
            if not agy_path:
                return
            session_mode = self.session_mode_combo.get_active_id() or "new"
            if session_mode == "resume" and not self.resume_entry.get_text().strip():
                self._set_error("Please enter a Conversation ID to resume.")
                self.options_expander.set_expanded(True)
                self.resume_entry.grab_focus()
                return

            password = self.pw_entry.get_text()
            if not password:
                self._set_error("Please enter your Linux password.")
                self.pw_entry.grab_focus()
                return

            workdir = (
                self.dir_chooser.get_filename()
                or self.workspace_combo.get_active_id()
                or default_workdir()
            )
            agy_args = self.collect_agy_args()

            self._set_busy(True)
            self.status_lbl.set_text("Verifying password...")

            def worker() -> None:
                nonlocal password
                ok, err = verify_fn(
                    user,
                    password,
                    status_callback=lambda msg: GLib.idle_add(self._set_pam_info, msg),
                )
                password = ""
                GLib.idle_add(self._on_auth_done, ok, err, workdir, agy_args)

            threading.Thread(target=worker, daemon=True).start()

        def _on_auth_done(
            self,
            ok: bool,
            err: str,
            workdir: str,
            agy_args: list[str],
        ) -> bool:
            if self._closed:
                return False
            self.pw_entry.set_text("")
            self._set_busy(False)
            if ok:
                return self._launch_and_quit(workdir, agy_args, "password")

            self.attempts_left -= 1
            if self.attempts_left <= 0:
                dialog = Gtk.MessageDialog(
                    transient_for=self,
                    modal=True,
                    message_type=Gtk.MessageType.ERROR,
                    buttons=Gtk.ButtonsType.OK,
                    text="Authentication Failed",
                )
                dialog.format_secondary_text("Maximum password attempts exceeded.")
                dialog.run()
                dialog.destroy()
                _quit()
                return False

            self._set_error(
                f"Authentication failed ({err}). {self.attempts_left} attempt(s) remaining."
            )
            self.pw_entry.grab_focus()
            return False

    return AutopilotWindow()


def run_gui(extra_args: Sequence[str] = (), *, password_only: bool = False) -> int:
    """Launch the GTK 3 Face ID / password-gated launcher dialog."""
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    env = build_env()
    win = create_autopilot_window(
        agy_path=find_agy(env),
        env=env,
        user=current_username(),
        extra_args=extra_args,
        on_quit=lambda: Gtk.main_quit() if Gtk.main_level() > 0 else None,
        password_only=password_only,
        auto_face_id=not password_only,
    )
    win.show_all()
    Gtk.main()
    return 0


def _print_help() -> None:
    """Print CLI usage summary."""
    print(
        f"{APP_NAME} ({APP_VERSION})\n"
        "Usage:\n"
        "  agy-autopilot [--gui | --cli] [--password-only] [--history] [agy options...] [-- raw agy args...]\n\n"
        "Options:\n"
        "  --gui            Open the GTK 3 Face ID / password dialog\n"
        "  --cli            Force terminal CLI authentication\n"
        "  --password-only  Skip Face ID and prompt directly for Linux password\n"
        "  --history        Print recent autopilot launch audit records and exit\n"
        "  --version        Show version and exit\n"
        "  -h, --help       Show help and exit\n"
        "  --               Pass all following flags directly to agy\n\n"
        "Authenticates via Face ID by default (falling back to Linux password via PAM)\n"
        "and launches:\n"
        "  agy --dangerously-skip-permissions [agy options...]\n"
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI/GUI entry point."""
    known, extra_args = parse_cli_args(argv)
    if known.version:
        print(f"agy-autopilot {APP_VERSION}")
        return 0
    if known.help:
        _print_help()
        return 0
    if known.history:
        return print_launch_history()

    open_gui = should_open_gui(
        force_gui=known.gui,
        force_cli=known.cli,
        extra_args=extra_args,
        is_tty=sys.stdin.isatty(),
        env=os.environ,
    )
    if open_gui:
        return run_gui(extra_args, password_only=True) if known.password_only else run_gui(extra_args)
    return run_cli(extra_args, password_only=True) if known.password_only else run_cli(extra_args)


if __name__ == "__main__":
    sys.exit(main())
