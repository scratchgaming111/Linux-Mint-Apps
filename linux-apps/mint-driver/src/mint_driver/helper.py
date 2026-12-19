"""Privileged root helper executed via pkexec or sudo."""

from __future__ import annotations

import argparse
import os
import pwd
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import GRAPHICS_ENV_FILE, GUC_BACKUP_DIR
from .guard import AudioGuardError, assert_not_audio_packages, check_apt_simulation_for_audio
from .tasks import DriverTask, resolve_task_order

GUC_URL = (
    "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/"
    "linux-firmware.git/plain/xe/lnl_guc_70.bin"
)
GUC_FW_DIR = Path("/usr/lib/firmware/xe")
MIN_GUC_BYTES = 100_000


def _log(msg: str) -> None:
    print(msg, flush=True)


def _stream_cmd(cmd: list[str], env: dict[str, str] | None = None) -> int:
    _log(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line.rstrip("\n"), flush=True)
    return proc.wait()


def _apt_env() -> dict[str, str]:
    env = os.environ.copy()
    env["DEBIAN_FRONTEND"] = "noninteractive"
    env["APT_LISTCHANGES_FRONTEND"] = "none"
    return env


def _enable_i386() -> None:
    out = subprocess.check_output(["dpkg", "--print-foreign-architectures"], text=True)
    if "i386" in out.split():
        _log("[OK] i386 multiarch is already enabled.")
        return
    if _stream_cmd(["dpkg", "--add-architecture", "i386"]) != 0:
        raise RuntimeError("Failed to enable i386 architecture.")
    if _stream_cmd(["apt-get", "update"], env=_apt_env()) != 0:
        raise RuntimeError("apt-get update failed after enabling i386.")


def _add_ppa(ppa: str) -> bool:
    if ppa not in {"ppa:kobuk-team/intel-graphics", "ppa:kisak/kisak-mesa"}:
        raise ValueError(f"Refusing non-allowlisted PPA: {ppa}")
    slug = ppa.split(":", 1)[1]
    sources_dir = Path("/etc/apt/sources.list.d")
    if sources_dir.is_dir():
        for entry in sources_dir.iterdir():
            if entry.is_file() and entry.suffix in (".list", ".sources"):
                try:
                    if slug in entry.read_text(encoding="utf-8", errors="ignore"):
                        _log(f"[OK] {ppa} is already configured in {entry.name}.")
                        return False
                except OSError:
                    continue
    if not shutil.which("add-apt-repository"):
        _log("[INFO] Installing software-properties-common for PPA support...")
        if _stream_cmd(
            ["apt-get", "install", "-y", "software-properties-common"],
            env=_apt_env(),
        ) != 0:
            raise RuntimeError("Failed to install software-properties-common.")
    if _stream_cmd(["add-apt-repository", "-y", ppa], env=_apt_env()) != 0:
        raise RuntimeError(f"Failed to add {ppa}.")
    return True


def _install_packages(packages: tuple[str, ...], no_recommends: bool = True) -> None:
    if not packages:
        return
    assert_not_audio_packages(packages)

    sim_cmd = ["apt-get", "-s", "install"]
    if no_recommends:
        sim_cmd.append("--no-install-recommends")
    sim_cmd.extend(packages)

    sim = subprocess.run(
        sim_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=_apt_env(),
        check=False,
    )
    if sim.returncode != 0:
        _log(sim.stdout)
        raise RuntimeError(f"apt-get simulation failed for: {', '.join(packages)}")

    flagged = check_apt_simulation_for_audio(sim.stdout)
    if flagged:
        raise AudioGuardError(
            "Aborted because apt would touch protected audio package(s): "
            + ", ".join(flagged)
        )

    cmd = ["apt-get", "install", "-y"]
    if no_recommends:
        cmd.append("--no-install-recommends")
    cmd.extend(packages)
    if _stream_cmd(cmd, env=_apt_env()) != 0:
        raise RuntimeError(f"apt-get install failed for: {', '.join(packages)}")


def _write_vaapi_env() -> None:
    content = (
        "# Managed by Mint Driver — select Intel iHD VA-API driver for xe GPU\n"
        'if [ -e /usr/lib/x86_64-linux-gnu/dri/iHD_drv_video.so ] && [ -z "${LIBVA_DRIVER_NAME:-}" ]; then\n'
        "    export LIBVA_DRIVER_NAME=iHD\n"
        "fi\n"
    )
    target = Path(GRAPHICS_ENV_FILE)
    target.write_text(content, encoding="utf-8")
    os.chmod(target, 0o644)
    _log(f"[OK] Wrote {target}")


def _validate_username(user_name: str) -> str:
    cleaned = user_name.strip()
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", cleaned):
        raise ValueError(f"Invalid username: {user_name!r}")
    pwd.getpwnam(cleaned)
    return cleaned


def _add_user_groups(user_name: str) -> None:
    valid_user = _validate_username(user_name)
    for group in ("render", "video"):
        if _stream_cmd(["usermod", "-aG", group, valid_user]) != 0:
            raise RuntimeError(f"Failed to add {valid_user} to group {group}.")
    _log(f"[OK] Added {valid_user} to render and video groups (re-login to apply).")


def _update_initramfs() -> None:
    kernel = subprocess.check_output(["uname", "-r"], text=True).strip()
    _log(f"[INFO] Rebuilding initramfs for kernel {kernel}...")
    if _stream_cmd(["update-initramfs", "-u", "-k", kernel]) != 0:
        raise RuntimeError("update-initramfs failed.")


def _update_guc_firmware() -> None:
    if not GUC_FW_DIR.is_dir():
        GUC_FW_DIR.mkdir(parents=True, exist_ok=True)

    backup_dir = Path(GUC_BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)

    zst_path = GUC_FW_DIR / "lnl_guc_70.bin.zst"
    raw_path = GUC_FW_DIR / "lnl_guc_70.bin"
    use_zst = zst_path.exists() and shutil.which("zstd") is not None

    if zst_path.exists() and not (backup_dir / "lnl_guc_70.bin.zst.bak").exists():
        shutil.copy2(zst_path, backup_dir / "lnl_guc_70.bin.zst.bak")
        _log(f"[OK] Backed up {zst_path} -> {backup_dir / 'lnl_guc_70.bin.zst.bak'}")
    elif raw_path.exists() and not (backup_dir / "lnl_guc_70.bin.bak").exists():
        shutil.copy2(raw_path, backup_dir / "lnl_guc_70.bin.bak")
        _log(f"[OK] Backed up {raw_path} -> {backup_dir / 'lnl_guc_70.bin.bak'}")

    _log(f"[INFO] Downloading {GUC_URL}...")
    tmp_raw = backup_dir / "lnl_guc_70.bin.download"
    try:
        req = urllib.request.Request(GUC_URL, headers={"User-Agent": "mint-driver/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Failed to download lnl_guc_70.bin: {exc}") from exc

    if len(data) < MIN_GUC_BYTES:
        raise RuntimeError(
            f"Downloaded firmware looks too small ({len(data)} bytes); aborting."
        )
    tmp_raw.write_bytes(data)
    _log(f"[OK] Downloaded {len(data)} bytes.")

    try:
        if use_zst:
            tmp_zst = backup_dir / "lnl_guc_70.bin.zst.new"
            if _stream_cmd(["zstd", "-q", "-f", str(tmp_raw), "-o", str(tmp_zst)]) != 0:
                raise RuntimeError("zstd compression failed.")
            os.chmod(tmp_zst, 0o644)
            shutil.move(str(tmp_zst), str(zst_path))
            _log(f"[OK] Installed compressed firmware to {zst_path}")
        else:
            os.chmod(tmp_raw, 0o644)
            shutil.move(str(tmp_raw), str(raw_path))
            _log(f"[OK] Installed firmware to {raw_path}")
    finally:
        if tmp_raw.exists():
            tmp_raw.unlink(missing_ok=True)

    _update_initramfs()
    _log("[OK] GuC firmware updated. Reboot to load the new firmware.")


def _restore_guc_firmware() -> None:
    backup_dir = Path(GUC_BACKUP_DIR)
    zst_bak = backup_dir / "lnl_guc_70.bin.zst.bak"
    raw_bak = backup_dir / "lnl_guc_70.bin.bak"
    if zst_bak.exists():
        shutil.copy2(zst_bak, GUC_FW_DIR / "lnl_guc_70.bin.zst")
        os.chmod(GUC_FW_DIR / "lnl_guc_70.bin.zst", 0o644)
        _log("[OK] Restored lnl_guc_70.bin.zst from backup.")
    elif raw_bak.exists():
        shutil.copy2(raw_bak, GUC_FW_DIR / "lnl_guc_70.bin")
        os.chmod(GUC_FW_DIR / "lnl_guc_70.bin", 0o644)
        _log("[OK] Restored lnl_guc_70.bin from backup.")
    else:
        raise RuntimeError("No GuC firmware backup found in /var/backups/mint-driver.")
    _update_initramfs()
    _log("[OK] Firmware backup restored. Reboot to apply.")


def _run_tasks(task_ids: list[str], user_name: str) -> int:
    if os.geteuid() != 0:
        _log("[ERROR] Helper must be run as root (via pkexec or sudo).")
        return 1

    ordered: list[DriverTask] = resolve_task_order(task_ids)
    if not ordered:
        _log("[INFO] No tasks selected.")
        return 0

    _log(f"[INFO] Running {len(ordered)} task(s); audio drivers are strictly PROTECTED.")

    # Phase 1: enable multiarch / add PPAs first, then apt-get update once if needed
    need_apt_update = False
    for task in ordered:
        if task.action == "i386-arch":
            _log(f"\n=== [{task.id}] {task.title} ===")
            _enable_i386()
        elif task.action == "ppa" and task.ppa:
            _log(f"\n=== [{task.id}] {task.title} ===")
            if _add_ppa(task.ppa):
                need_apt_update = True

    if need_apt_update or any(t.packages for t in ordered):
        _log("\n=== Refreshing APT package lists ===")
        if _stream_cmd(["apt-get", "update"], env=_apt_env()) != 0:
            raise RuntimeError("apt-get update failed.")

    # Phase 2: package installations, config, groups, and firmware
    reboot_needed = False
    for task in ordered:
        if task.action == "i386-arch":
            continue
        _log(f"\n=== [{task.id}] {task.title} ===")
        if task.action == "ppa":
            if task.packages:
                _install_packages(task.packages, no_recommends=True)
        elif task.action == "apt":
            _install_packages(task.packages, no_recommends=True)
        elif task.action == "vaapi-env":
            _write_vaapi_env()
        elif task.action == "user-groups":
            _add_user_groups(user_name)
        elif task.action == "guc-firmware":
            _update_guc_firmware()
        if task.requires_reboot:
            reboot_needed = True

    _log("\n=== DONE ===")
    if reboot_needed:
        _log("[NOTICE] Log out/in or reboot to activate new firmware, Mesa, and group permissions.")
    _log("[OK] Audio drivers and packages were NOT modified.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mint-driver-helper")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run allowlisted driver/gaming tasks")
    run_p.add_argument("--tasks", required=True, help="Comma-separated task IDs")
    run_p.add_argument("--user", default="", help="Target non-root username for group setup")

    sub.add_parser("restore-guc", help="Restore backed-up Intel Lunar Lake GuC firmware")

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
            return _run_tasks(ids, args.user)
        if args.command == "restore-guc":
            if os.geteuid() != 0:
                _log("[ERROR] Helper must be run as root.")
                return 1
            _restore_guc_firmware()
            return 0
    except Exception as exc:
        _log(f"\n[ERROR] {exc}")
        return 1
    return 0
