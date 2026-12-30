"""CLI and GUI entrypoint for Face ID Login."""

from __future__ import annotations

import argparse
import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="face-id-login", description="Local Face ID Login manager")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pam-auth", action="store_true", help="Run PAM authentication helper (for pam_exec)")
    mode.add_argument("--doctor", action="store_true", help="Diagnose OpenCV, models, cameras, PAM, and profiles")
    mode.add_argument("--list", action="store_true", help="List enrolled Face ID profiles and settings")
    mode.add_argument("--enroll", action="store_true", help="Enroll a new Face ID profile from the terminal")
    mode.add_argument("--test", action="store_true", help="Run a live Face ID match test in the terminal")
    mode.add_argument("--delete", metavar="ID", help="Delete an enrolled Face ID profile by ID")
    mode.add_argument("--set-threshold", type=float, metavar="VALUE", help="Set match threshold (0.20-0.80)")
    mode.add_argument("--set-camera", metavar="DEV", help="Set camera device ('auto' or /dev/videoN)")
    mode.add_argument("--enable-pam", action="store_true", help="Enable Face ID in system PAM")
    mode.add_argument("--disable-pam", action="store_true", help="Disable Face ID in system PAM")
    parser.add_argument("--name", help="Profile name for --enroll")
    parser.add_argument("--samples", type=int, default=6, help="Number of face samples for --enroll (3-15)")
    parser.add_argument("--camera", help="Camera device path (e.g. /dev/video0) for --enroll")
    parser.add_argument("--timeout", type=float, help="Timeout in seconds for --enroll or --test")
    args = parser.parse_args(argv)

    if args.pam_auth:
        from .pam_auth import authenticate_pam_env

        return authenticate_pam_env()
    if args.doctor:
        from .cli import run_doctor

        return run_doctor()
    if args.list:
        from .cli import run_list

        return run_list()
    if args.enroll:
        from .cli import run_enroll

        return run_enroll(
            name=args.name,
            samples=args.samples,
            camera=args.camera,
            timeout_sec=args.timeout if args.timeout is not None else 15.0,
        )
    if args.test:
        from .cli import run_test

        return run_test(timeout_sec=args.timeout)
    if args.delete:
        from .cli import run_delete

        return run_delete(args.delete)
    if args.set_threshold is not None:
        from .cli import run_set_threshold

        return run_set_threshold(args.set_threshold)
    if args.set_camera is not None:
        from .cli import run_set_camera

        return run_set_camera(args.set_camera)
    if args.enable_pam:
        from .cli import run_enable_pam

        return run_enable_pam()
    if args.disable_pam:
        from .cli import run_disable_pam

        return run_disable_pam()

    from .gui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
