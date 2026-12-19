"""Manage Script2Deb-installed .deb packages and guided one-off script execution."""

from __future__ import annotations

import codecs
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from .builder import MANIFEST_DIR
from .inspector import inspect_script


@dataclass
class ManagedPackage:
    """Represents a .deb package created and installed via Script2Deb."""

    package_name: str
    version: str
    command_name: str
    app_name: str
    detected_kind: str
    desktop_entry: bool
    autostart: bool
    created_at: str
    status: str
    run_in_terminal: bool = True
    install_systemd_user: bool = False
    source_path: str = ""


class RunnerProcess:
    """Thread-safe handle to interact with or stop a running installer subprocess."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._stopped = False

    def attach(self, proc: subprocess.Popen[bytes]) -> None:
        """Attach the spawned Popen object; terminate immediately if already stopped."""
        with self._lock:
            self._proc = proc
            should_stop = self._stopped
        if should_stop:
            self.terminate()

    def detach(self) -> None:
        """Clear the attached process once it exits."""
        with self._lock:
            self._proc = None

    def send_input(self, text: str) -> bool:
        """Write a line of input to the running process's stdin."""
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False
        payload = text if text.endswith("\n") else f"{text}\n"
        try:
            proc.stdin.write(payload.encode("utf-8"))
            proc.stdin.flush()
            return True
        except OSError:
            return False

    def terminate(self) -> bool:
        """Terminate the running subprocess group cleanly (SIGTERM, then SIGKILL fallback)."""
        with self._lock:
            self._stopped = True
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return False
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.terminate()
            except OSError:
                return False
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            try:
                pgid = os.getpgid(proc.pid)
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    proc.kill()
                except OSError:
                    pass
        return True


def _dpkg_status(package_name: str) -> Optional[str]:
    if not shutil.which("dpkg-query"):
        return None
    proc = subprocess.run(
        ["dpkg-query", "-W", "-f=${Status}", package_name],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def read_package_manifest(
    package_name: str,
    manifest_dir: Path = MANIFEST_DIR,
) -> Optional[dict]:
    """Load the raw JSON manifest for a Script2Deb-managed package."""
    manifest_file = manifest_dir / f"{package_name}.json"
    if not manifest_file.is_file():
        return None
    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def bump_patch_version(version: str) -> str:
    """Increment the patch component of a Debian version string for upgrades."""
    clean = version.strip()
    if not clean:
        return "1.0.1"
    # Match semver-like X.Y.Z or X.Y.Z.W (at least two dots)
    match = re.match(r"^([0-9]+(?:\.[0-9]+)+\.)([0-9]+)(.*)\Z", clean)
    if match:
        return f"{match.group(1)}{int(match.group(2)) + 1}{match.group(3)}"
    # Match X.Y -> X.Y.1
    if re.match(r"^[0-9]+\.[0-9]+\Z", clean):
        return f"{clean}.1"
    # Match trailing Debian revision -N
    rev_match = re.match(r"^(.+-)([0-9]+)\Z", clean)
    if rev_match:
        return f"{rev_match.group(1)}{int(rev_match.group(2)) + 1}"
    return f"{clean}.1"


def get_installed_files(package_name: str) -> List[str]:
    """Return the list of files installed by a Debian package via `dpkg -L`."""
    if not shutil.which("dpkg"):
        raise RuntimeError("dpkg was not found on this system.")
    proc = subprocess.run(
        ["dpkg", "-L", package_name],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"dpkg -L {package_name} failed")
    return [line for line in proc.stdout.splitlines() if line.strip()]


def build_launch_command(command_name: str, run_in_terminal: bool) -> List[str]:
    """Build the command argv to launch an installed package command cleanly."""
    resolved = shutil.which(command_name)
    if not resolved:
        candidate = Path("/usr/bin") / command_name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            resolved = str(candidate)
    if not resolved:
        raise FileNotFoundError(f"Command '{command_name}' was not found in PATH or /usr/bin.")

    if not run_in_terminal:
        return [resolved]

    inner = f"{shlex.quote(resolved)}; echo ''; echo 'Press Enter to close...'; read _dummy"
    for term_name, args in (
        ("x-terminal-emulator", ["-e", "sh", "-c", inner]),
        ("gnome-terminal", ["--", "sh", "-c", inner]),
        ("xfce4-terminal", ["-x", "sh", "-c", inner]),
        ("konsole", ["-e", "sh", "-c", inner]),
        ("xterm", ["-e", "sh", "-c", inner]),
    ):
        term_path = shutil.which(term_name)
        if term_path:
            return [term_path, *args]

    raise RuntimeError(
        "No supported terminal emulator found (tried x-terminal-emulator, gnome-terminal, xfce4-terminal, konsole, xterm)."
    )


def list_managed_packages(manifest_dir: Path = MANIFEST_DIR) -> List[ManagedPackage]:
    """Return all installed packages that contain a Script2Deb manifest."""
    if not manifest_dir.is_dir():
        return []
    packages: List[ManagedPackage] = []
    for manifest_file in sorted(manifest_dir.glob("*.json")):
        data = read_package_manifest(manifest_file.stem, manifest_dir=manifest_dir)
        if data is None:
            continue
        pkg_name = str(data.get("package_name") or manifest_file.stem)
        status = _dpkg_status(pkg_name) or "unknown"
        if "installed" not in status:
            continue
        packages.append(
            ManagedPackage(
                package_name=pkg_name,
                version=str(data.get("version", "?")),
                command_name=str(data.get("command_name", pkg_name)),
                app_name=str(data.get("app_name", pkg_name)),
                detected_kind=str(data.get("detected_kind", "Script")),
                desktop_entry=bool(data.get("desktop_entry", False)),
                autostart=bool(data.get("autostart", False)),
                created_at=str(data.get("created_at", "")),
                status=status,
                run_in_terminal=bool(data.get("run_in_terminal", True)),
                install_systemd_user=bool(data.get("install_systemd_user", False)),
                source_path=str(data.get("source_path", "")),
            )
        )
    return packages


def _build_privileged_cmd(cmd: List[str], use_pkexec: bool = True) -> List[str]:
    if os.geteuid() == 0:
        return cmd
    if use_pkexec and shutil.which("pkexec"):
        return ["pkexec", *cmd]
    if shutil.which("sudo"):
        return ["sudo", *cmd]
    raise RuntimeError("Administrator privileges required, but neither pkexec nor sudo is available.")


def _stream_command(
    cmd: List[str],
    on_output: Optional[Callable[[str], None]] = None,
    cwd: Optional[Path] = None,
    runner_process: Optional[RunnerProcess] = None,
    interactive: bool = False,
) -> int:
    stdin_mode = subprocess.PIPE if interactive else subprocess.DEVNULL
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdin=stdin_mode,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    if runner_process is not None:
        runner_process.attach(proc)
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    try:
        if proc.stdout is not None:
            fd = proc.stdout.fileno()
            while True:
                chunk = os.read(fd, 1024)
                if not chunk:
                    break
                text = decoder.decode(chunk, final=False)
                if text and on_output:
                    on_output(text)
            tail = decoder.decode(b"", final=True)
            if tail and on_output:
                on_output(tail)
        return proc.wait()
    finally:
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        if runner_process is not None:
            runner_process.detach()


def install_deb(
    deb_path: str | Path,
    on_output: Optional[Callable[[str], None]] = None,
    use_pkexec: bool = True,
) -> None:
    """Install a .deb package cleanly using apt-get (falls back to dpkg -i)."""
    abs_deb = Path(deb_path).expanduser().resolve()
    if not abs_deb.is_file():
        raise FileNotFoundError(f".deb file not found: {abs_deb}")

    # Ensure _apt user can read the package file when invoked via apt-get
    os.chmod(abs_deb, 0o644)
    if abs_deb.parent.name.startswith("script2deb-"):
        os.chmod(abs_deb.parent, 0o755)

    if shutil.which("apt-get"):
        cmd = _build_privileged_cmd(
            ["apt-get", "install", "-y", "--reinstall", str(abs_deb)],
            use_pkexec=use_pkexec,
        )
    else:
        cmd = _build_privileged_cmd(["dpkg", "-i", str(abs_deb)], use_pkexec=use_pkexec)

    if on_output:
        on_output(f"$ {' '.join(shlex.quote(c) for c in cmd)}\n")
    rc = _stream_command(cmd, on_output=on_output)
    if rc != 0:
        raise RuntimeError(f"Package installation exited with code {rc}")


def uninstall_package(
    package_name: str,
    manifest_dir: Path = MANIFEST_DIR,
    on_output: Optional[Callable[[str], None]] = None,
    use_pkexec: bool = True,
) -> None:
    """Uninstall a Script2Deb-managed package safely via apt-get remove."""
    manifest = manifest_dir / f"{package_name}.json"
    if not manifest.is_file():
        raise ValueError(f"'{package_name}' is not a Script2Deb-managed package.")

    if shutil.which("apt-get"):
        cmd = _build_privileged_cmd(["apt-get", "remove", "-y", package_name], use_pkexec=use_pkexec)
    else:
        cmd = _build_privileged_cmd(["dpkg", "-r", package_name], use_pkexec=use_pkexec)

    if on_output:
        on_output(f"$ {' '.join(shlex.quote(c) for c in cmd)}\n")
    rc = _stream_command(cmd, on_output=on_output)
    if rc != 0:
        raise RuntimeError(f"Package removal exited with code {rc}")


def run_installer_once(
    script_path: str | Path,
    extra_args: Optional[List[str]] = None,
    as_root: bool = False,
    on_output: Optional[Callable[[str], None]] = None,
    use_pkexec: bool = True,
    runner_process: Optional[RunnerProcess] = None,
) -> int:
    """Execute a .run or setup script safely once with live output streaming."""
    src = Path(script_path).expanduser().resolve()
    analysis = inspect_script(src)
    args = extra_args or []

    with tempfile.TemporaryDirectory(prefix="script2deb-run-") as tmp:
        os.chmod(tmp, 0o755)
        run_target = src
        use_interp_directly = (
            not analysis.is_executable
            and not analysis.is_binary
            and not analysis.has_crlf
            and analysis.interpreter is not None
        )
        # Copy to a runnable file only when binary lacks +x or CRLF must be normalized
        if not use_interp_directly and (
            not analysis.is_executable
            or (analysis.has_crlf and not analysis.is_binary and not analysis.is_hybrid_installer)
        ):
            staged = Path(tmp) / src.name
            if analysis.has_crlf and not analysis.is_binary and not analysis.is_hybrid_installer:
                staged.write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
            else:
                shutil.copy2(src, staged)
            os.chmod(staged, 0o755)
            run_target = staged

        if not analysis.is_binary and (not analysis.shebang or use_interp_directly):
            interp = analysis.interpreter or "bash"
            interp_cmd = "python3" if interp in ("python", "python3") else interp
            base_cmd = ["/usr/bin/env", interp_cmd, str(run_target), *args]
        else:
            base_cmd = [str(run_target), *args]

        cmd = _build_privileged_cmd(base_cmd, use_pkexec=use_pkexec) if as_root else base_cmd
        if on_output:
            on_output(f"$ {' '.join(shlex.quote(c) for c in cmd)}\n")
        return _stream_command(
            cmd,
            on_output=on_output,
            cwd=src.parent,
            runner_process=runner_process,
            interactive=runner_process is not None,
        )
