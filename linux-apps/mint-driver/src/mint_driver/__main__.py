"""CLI and GUI entrypoint for Mint Driver."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

from . import HELPER_PATH, __version__
from .probe import collect_report, format_report_text
from .tasks import TASKS, recommended_task_ids, resolve_task_order


def _invoke_helper(args: list[str]) -> int:
    if os.geteuid() == 0:
        cmd = [HELPER_PATH, *args]
    elif shutil.which("sudo"):
        cmd = ["sudo", HELPER_PATH, *args]
    elif shutil.which("pkexec"):
        cmd = ["pkexec", HELPER_PATH, *args]
    else:
        print("Error: need root, sudo, or pkexec to apply driver changes.", file=sys.stderr)
        return 1
    return subprocess.call(cmd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mint-driver",
        description="Mint Driver — setup Intel graphics, firmware, and gaming drivers (audio ignored).",
    )
    parser.add_argument("--version", action="version", version=f"mint-driver {__version__}")
    parser.add_argument("--status", action="store_true", help="Print hardware & driver diagnostic report")
    parser.add_argument("--list", action="store_true", help="List available driver/gaming tasks")
    parser.add_argument(
        "--apply-recommended",
        action="store_true",
        help="Install all missing recommended driver & gaming tasks (ignores audio)",
    )
    parser.add_argument(
        "--apply",
        metavar="TASKS",
        help="Comma-separated task IDs to apply (e.g. intel-vaapi,gaming-core,kisak-mesa)",
    )
    parser.add_argument(
        "--restore-guc",
        action="store_true",
        help="Restore backed-up Intel Lunar Lake GuC firmware",
    )
    args = parser.parse_args(argv)

    if args.status:
        print(format_report_text(collect_report()))
        return 0

    if args.list:
        for task in TASKS:
            rec = "recommended" if task.recommended else "optional"
            print(f"{task.id:20} [{task.category:8}] ({rec:11}) {task.title}")
        return 0

    user = os.environ.get("SUDO_USER") or os.environ.get("USER") or ""
    if args.apply_recommended:
        report = collect_report(user)
        needed = [
            tid
            for tid in recommended_task_ids()
            if report.task_statuses.get(tid) and report.task_statuses[tid].status != "installed"
        ]
        if not needed:
            print("All recommended driver and gaming tasks are already installed. Audio was ignored.")
            return 0
        ordered = resolve_task_order(needed)
        print("Applying recommended tasks (audio drivers ignored):")
        for t in ordered:
            print(f"  - {t.id}: {t.title}")
        return _invoke_helper(["run", "--tasks", ",".join(t.id for t in ordered), "--user", user])

    if args.apply:
        ids = [t.strip() for t in args.apply.split(",") if t.strip()]
        ordered = resolve_task_order(ids)
        return _invoke_helper(["run", "--tasks", ",".join(t.id for t in ordered), "--user", user])

    if args.restore_guc:
        return _invoke_helper(["restore-guc"])

    from .gui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
