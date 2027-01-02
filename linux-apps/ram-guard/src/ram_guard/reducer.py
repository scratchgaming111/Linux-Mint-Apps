"""Safe RAM reduction helpers that invoke the privileged helper or send signals."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List

from .metrics import format_kb

HELPER_PATH = Path("/usr/lib/ram-guard/ram-guard-helper")


@dataclass
class ActionResult:
    ok: bool
    action: str
    message: str
    freed_kb: int = 0

    @property
    def summary(self) -> str:
        if self.ok and self.freed_kb > 0:
            return f"{self.message} Reclaimed ~{format_kb(self.freed_kb)}."
        return self.message


def _build_helper_cmd(action: str) -> List[str]:
    if HELPER_PATH.exists():
        base = [str(HELPER_PATH), action]
    else:
        # Development fallback when running directly from source tree.
        base = ["python3", "-m", "ram_guard.helper", action]

    if os.geteuid() == 0:
        return base

    # Prefer passwordless sudo if already configured, otherwise pkexec.
    if shutil.which("sudo"):
        try:
            chk = subprocess.run(
                ["sudo", "-n", "true"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            if chk.returncode == 0:
                return ["sudo", "-n"] + base
        except (OSError, subprocess.SubprocessError):
            pass

    if shutil.which("pkexec"):
        return ["pkexec"] + base

    return base


def run_privileged_action(action: str, timeout: int = 60) -> ActionResult:
    valid = {"drain-ttm", "drop-caches", "compact-memory", "full-boost", "ttm-status"}
    if action not in valid:
        return ActionResult(False, action, f"Unsupported action: {action}")

    cmd = _build_helper_cmd(action)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return ActionResult(False, action, f"Action '{action}' timed out after {timeout}s.")
    except OSError as exc:
        return ActionResult(False, action, f"Could not run helper: {exc}")

    stdout = (proc.stdout or "").strip()
    if stdout:
        last_line = stdout.splitlines()[-1]
        try:
            data = json.loads(last_line)
            return ActionResult(
                ok=bool(data.get("ok", proc.returncode == 0)),
                action=str(data.get("action", action)),
                message=str(data.get("message", "Done.")),
                freed_kb=int(data.get("freed_kb", 0)),
            )
        except json.JSONDecodeError:
            pass

    stderr = (proc.stderr or "").strip()
    if proc.returncode in (126, 127) or "dismissed" in stderr.lower():
        return ActionResult(False, action, "Authentication canceled or unavailable.")
    return ActionResult(
        ok=proc.returncode == 0,
        action=action,
        message=stderr or stdout or f"Exited with code {proc.returncode}.",
    )


def terminate_pids(pids: Iterable[int], force: bool = False) -> ActionResult:
    sig = signal.SIGKILL if force else signal.SIGTERM
    sig_name = "SIGKILL" if force else "SIGTERM"
    sent = 0
    errors: List[str] = []
    my_pid = os.getpid()

    for pid in pids:
        if pid <= 1 or pid == my_pid:
            continue
        try:
            os.kill(pid, sig)
            sent += 1
        except ProcessLookupError:
            continue
        except PermissionError:
            errors.append(f"PID {pid}: permission denied")
        except OSError as exc:
            errors.append(f"PID {pid}: {exc}")

    if sent and not errors:
        return ActionResult(True, sig_name, f"Sent {sig_name} to {sent} process(es).")
    if sent and errors:
        return ActionResult(True, sig_name, f"Sent {sig_name} to {sent} process(es); {len(errors)} failed.")
    return ActionResult(False, sig_name, "; ".join(errors) or "No matching processes could be signaled.")
